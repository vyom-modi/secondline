"""The QA run as a LangGraph workflow: sample -> review (fan-out, one node per alert) -> aggregate -> QA gate -> publish.

The QA gate is a checkpointed `interrupt()`: the run stops with status `awaiting_qa` until a person submits
decisions, then resumes with `Command(resume=...)`. Nodes write progress to the store as they go, so the UI can
show the run while it is happening.
"""

from __future__ import annotations

import operator
import random
import threading
from collections import Counter
from datetime import datetime, timezone
from typing import Annotated, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

from .agent import review_alert
from .config import settings
from .models import Aggregate, QADecision, Review, Run, SampleEntry
from .store import Store, get_store
from .telemetry import span
from .tools import ToolContext, default_context


def _merge(a: dict, b: dict) -> dict:
    return {**a, **b}


class RunState(TypedDict, total=False):
    run_id: str
    mode: str
    picks: list[str] | None
    sample: list[dict]
    reviews: Annotated[dict[str, dict], _merge]
    aggregate: dict | None
    decisions: list[dict] | None
    qa_lead: str | None
    report_md: str | None


class ReviewState(TypedDict):
    run_id: str
    alert_id: str


_ctx: ToolContext | None = None
_ctx_lock = threading.Lock()
_sem: threading.Semaphore | None = None
_mcp_client = None


def ctx() -> ToolContext:
    global _ctx, _sem
    with _ctx_lock:
        if _ctx is None:
            _ctx = default_context()
            _sem = threading.Semaphore(max(1, settings.concurrency))
        return _ctx


def _tool_call_fn():
    """In-process tools by default; through the MCP server when SECONDLINE_TOOLS_VIA=mcp."""
    global _mcp_client
    if settings.tools_via != "mcp":
        return None
    with _ctx_lock:
        if _mcp_client is None:
            from .mcp_client import MCPToolClient

            _mcp_client = MCPToolClient()
    return _mcp_client.call


# ----------------------------------------------------------------------------------------------- sampling (QA-1.1)


def policy_sample(c: ToolContext, mode: str = "policy", picks: list[str] | None = None, seed: int | str = 0) -> list[SampleEntry]:
    alerts = c.data.casebook.alerts
    if mode == "all":
        return [SampleEntry(alert_id=a.id, reason="full population (mode: all)") for a in alerts]
    if mode == "pick":
        wanted = set(picks or [])
        return [SampleEntry(alert_id=a.id, reason="picked by the QA lead") for a in alerts if a.id in wanted]
    out: list[SampleEntry] = []
    rest: dict[str, list] = {}
    for a in alerts:
        cust = c.data.customers[a.customer_id]
        if a.match_score is not None and a.match_score >= 90:
            out.append(SampleEntry(alert_id=a.id, reason=f"match score {a.match_score} (QA-1.1: every closed alert scored 90 or more)"))
        elif cust.risk_rating == "High":
            out.append(SampleEntry(alert_id=a.id, reason="customer rated high risk (QA-1.1)"))
        elif cust.pep:
            out.append(SampleEntry(alert_id=a.id, reason="customer is a politically exposed person (QA-1.1)"))
        else:
            rest.setdefault(a.analyst_id, []).append(a)
    rng = random.Random(str(seed))
    remaining_total = sum(len(v) for v in rest.values())
    quota = max(1, round(0.10 * remaining_total))
    picked: list = []
    for analyst_id in sorted(rest):  # every analyst is sampled (stratified)
        picked.append(rng.choice(rest[analyst_id]))
    pool = [a for v in rest.values() for a in v if a not in picked]
    rng.shuffle(pool)
    while len(picked) < quota and pool:
        picked.append(pool.pop())
    for a in sorted(picked, key=lambda x: x.id):
        out.append(SampleEntry(alert_id=a.id, reason=f"random 10 percent sample, stratum {a.analyst_id} (QA-1.1)"))
    return out


# ----------------------------------------------------------------------------------------------- nodes


def node_sample(state: RunState) -> dict:
    store = get_store()
    run = store.get_run(state["run_id"])
    assert run
    sample = policy_sample(ctx(), state.get("mode", "policy"), state.get("picks"), seed=run.id)
    run.sample = sample
    run.status = "reviewing"
    store.save_run(run)
    store.add_event(run.id, f"Sampled {len(sample)} of {len(ctx().data.casebook.alerts)} closed alerts under QA-1.1 (mode: {run.mode})")
    return {"sample": [s.model_dump() for s in sample], "reviews": {}}


def fan_out(state: RunState):
    if not state.get("sample"):
        return "aggregate"
    return [Send("review", {"run_id": state["run_id"], "alert_id": s["alert_id"]}) for s in state["sample"]]


def node_review(state: ReviewState) -> dict:
    store = get_store()
    run_id, alert_id = state["run_id"], state["alert_id"]
    c = ctx()
    run = store.get_run(run_id)
    assert run
    assert _sem is not None
    with _sem:
        store.add_event(run_id, f"{alert_id}: review started")
        with span("secondline.review_node", **{"secondline.run_id": run_id, "secondline.alert_id": alert_id}):
            try:
                review = review_alert(
                    c, alert_id, provider=run.provider, model=run.model, call=_tool_call_fn(),
                    on_usage=lambda i, o, ms: store.record_call(run_id, alert_id, run.provider, run.model, i, o, ms, "review_turn"),
                )
            except Exception as e:  # a crashed review is a recorded error, never a lost alert
                review = Review(alert_id=alert_id, provider=run.provider, model=run.model, error=f"{e.__class__.__name__}: {str(e)[:300]}")
    store.save_review(run_id, review)
    if review.error:
        store.add_event(run_id, f"{alert_id}: error, {review.error}")
    else:
        v = review.verdict
        bound = sum(1 for ch in v.challenges if ch.status == "bound")
        store.add_event(run_id, f"{alert_id}: {'agrees' if v.agrees_with_disposition else 'disagrees'}, {bound} challenge(s), {len(review.trace)} tool calls, {review.latency_ms / 1000:.0f}s")
    return {"reviews": {alert_id: review.model_dump(mode="json")}}


def aggregate_reviews(c: ToolContext, run: Run) -> Aggregate:
    agg = Aggregate()
    sev: Counter = Counter()
    cites: Counter = Counter()
    by_analyst: dict[str, dict] = {}
    for alert_id, r in run.reviews.items():
        agg.reviewed += 1
        agg.input_tokens += r.input_tokens
        agg.output_tokens += r.output_tokens
        agg.cost_usd += r.cost_usd
        agg.latency_ms_total += r.latency_ms
        agg.tool_calls += len(r.trace)
        agg.forced_submits += int(r.forced_submit)
        a = c.data.alerts.get(alert_id)
        ba = by_analyst.setdefault(a.analyst_id if a else "?", {"reviewed": 0, "challenged": 0, "disagreed": 0})
        ba["reviewed"] += 1
        if r.error or not r.verdict:
            agg.errors += 1
            continue
        v = r.verdict
        if not v.agrees_with_disposition:
            agg.disagreed += 1
            ba["disagreed"] += 1
        bound = [ch for ch in v.challenges if ch.status == "bound"]
        agg.challenges_bound += len(bound)
        agg.challenges_unbound += len(v.challenges) - len(bound)
        if bound:
            ba["challenged"] += 1
        for ch in bound:
            sev[ch.severity] += 1
            cites[ch.clause_id] += 1
    for ba in by_analyst.values():
        ba["rate"] = round(ba["challenged"] / ba["reviewed"], 2) if ba["reviewed"] else 0.0
        ba["name"] = ""
    for aid, ba in by_analyst.items():
        an = c.data.analysts.get(aid)
        ba["name"] = an.name if an else aid
    agg.severity_counts = dict(sev)
    agg.clause_citations = dict(cites)
    agg.uncited_clauses = [cl.id for cl in c.policy.clauses if cl.id not in cites and not cl.id.startswith(("GOV", "QA", "APP"))]
    agg.by_analyst = dict(sorted(by_analyst.items()))
    agg.cost_usd = round(agg.cost_usd, 4)
    return agg


def node_aggregate(state: RunState) -> dict:
    store = get_store()
    run = store.get_run(state["run_id"])
    assert run
    run.status = "aggregating"
    store.save_run(run)
    agg = aggregate_reviews(ctx(), run)
    run.aggregate = agg
    run.status = "awaiting_qa"
    store.save_run(run)
    store.add_event(run.id, f"Aggregated: {agg.reviewed} reviewed, {agg.disagreed} disagreed, {agg.challenges_bound} bound challenges "
                           f"({agg.challenges_unbound} unbound), {len(agg.uncited_clauses)} clauses never exercised. Waiting for the QA lead.")
    return {"aggregate": agg.model_dump()}


def node_qa_gate(state: RunState) -> dict:
    """Stops the graph until the QA lead decides on every bound challenge (QA-1.3, GOV-1.3)."""
    payload = {"run_id": state["run_id"], "awaiting": "qa_decisions"}
    resume = interrupt(payload)  # first pass raises; on resume returns what submit_qa passed
    return {"decisions": resume.get("decisions", []), "qa_lead": resume.get("qa_lead")}


def node_publish(state: RunState) -> dict:
    store = get_store()
    run = store.get_run(state["run_id"])
    assert run
    c = ctx()
    decisions = [QADecision.model_validate(d) for d in (state.get("decisions") or [])]
    by_key = {(d.alert_id, d.challenge_id): d for d in decisions}
    for alert_id, r in run.reviews.items():
        if not r.verdict:
            continue
        changed = False
        for ch in r.verdict.challenges:
            d = by_key.get((alert_id, ch.id))
            if d:
                ch.qa_decision, ch.qa_reason = d.decision, d.reason or None
                if d.decision == "amended" and d.amended_finding:
                    ch.qa_reason = (ch.qa_reason + " " if ch.qa_reason else "") + f"Amended from: {ch.finding}"
                    ch.finding = d.amended_finding
                changed = True
        if changed:
            store.save_review(run.id, r)
    run.qa_lead = state.get("qa_lead")
    run.signed_at = datetime.now(timezone.utc).replace(microsecond=0)
    run.status = "signed"
    run.aggregate = aggregate_reviews(c, run)
    run.report_md = render_report(c, run)
    store.save_run(run)
    store.add_event(run.id, f"Signed by {run.qa_lead}: {sum(1 for d in decisions if d.decision == 'upheld')} upheld, "
                           f"{sum(1 for d in decisions if d.decision == 'amended')} amended, {sum(1 for d in decisions if d.decision == 'dismissed')} dismissed")
    return {"report_md": run.report_md}


# ----------------------------------------------------------------------------------------------- report


def render_report(c: ToolContext, run: Run) -> str:
    agg = run.aggregate or Aggregate()
    lines = [f"# Second-line QA report, run {run.id}", "",
             f"Policy version {c.policy.version}. Reviewer: {run.provider} / {run.model}. Sample: {len(run.sample)} alerts "
             f"({run.mode}; QA-1.1). Signed by {run.qa_lead or '-'} on {run.signed_at.date().isoformat() if run.signed_at else '-'}.", "",
             "## Summary", "",
             f"- Reviewed {agg.reviewed}; disagreed with the first-line disposition on {agg.disagreed}.",
             f"- Challenges: {agg.challenges_bound} bound to a clause, {agg.challenges_unbound} unbound (recorded as observations, QA-1.2).",
             f"- Severity of bound challenges: " + ", ".join(f"{k} {v}" for k, v in sorted(agg.severity_counts.items())) + ".",
             f"- Clauses never exercised by this sample: {', '.join(agg.uncited_clauses) or 'none'}.",
             f"- Cost: {agg.input_tokens + agg.output_tokens:,} tokens, ${agg.cost_usd:.4f}, {agg.tool_calls} tool calls, "
             f"{agg.latency_ms_total / 1000:.0f} s of model time, {agg.errors} errors.", "",
             "## Dispositions", "", "| Alert | Analyst | First line | Second line | Challenges (QA decision) |", "|---|---|---|---|---|"]
    for s in run.sample:
        r = run.reviews.get(s.alert_id)
        a = c.data.alerts[s.alert_id]
        an = c.data.analysts.get(a.analyst_id)
        if not r or not r.verdict:
            lines.append(f"| {s.alert_id} | {an.name if an else a.analyst_id} | {a.disposition} | error | {r.error if r else '-'} |")
            continue
        v = r.verdict
        chs = "; ".join(f"{ch.clause_id} {ch.severity}" + (f" ({ch.qa_decision})" if ch.qa_decision else "") for ch in v.challenges if ch.status == "bound") or "-"
        verdict = "agrees" if v.agrees_with_disposition else f"disagrees, recommends {v.recommended_disposition}"
        lines.append(f"| {s.alert_id} | {an.name if an else a.analyst_id} | {a.disposition} | {verdict} | {chs} |")
    lines += ["", "## Upheld findings", ""]
    any_upheld = False
    for s in run.sample:
        r = run.reviews.get(s.alert_id)
        if not r or not r.verdict:
            continue
        for ch in r.verdict.challenges:
            if ch.status == "bound" and ch.qa_decision in ("upheld", "amended"):
                any_upheld = True
                lines.append(f"- **{s.alert_id}, {ch.clause_id} {ch.clause_title or ''}** ({ch.severity}, {ch.qa_decision}): {ch.finding}  \n  Clause: \"{ch.clause_quote}\"" + (f"  \n  QA lead: {ch.qa_reason}" if ch.qa_reason else ""))
    if not any_upheld:
        lines.append("None.")
    lines += ["", "## By analyst (QA-1.4: these rates direct training; they are not used alone for performance decisions)", "",
              "| Analyst | Reviewed | With a challenge | Rate |", "|---|---|---|---|"]
    for aid, ba in agg.by_analyst.items():
        lines.append(f"| {ba.get('name', aid)} ({aid}) | {ba['reviewed']} | {ba['challenged']} | {ba['rate']:.0%} |")
    lines += ["", "## Clause coverage", "", "| Clause | Cited |", "|---|---|"]
    for cid, n in sorted(agg.clause_citations.items(), key=lambda x: -x[1]):
        lines.append(f"| {cid} {c.policy.by_id[cid].title if cid in c.policy.by_id else ''} | {n} |")
    lines += ["", "_Every challenge above quotes the clause it relies on; quotes were checked against the policy text mechanically. "
              "The reviewer drafted; a person decided (GOV-1.3)._"]
    return "\n".join(lines)


# ----------------------------------------------------------------------------------------------- graph

_graph = None
_graph_lock = threading.Lock()


def build_graph(checkpointer):
    g = StateGraph(RunState)
    g.add_node("sample", node_sample)
    g.add_node("review", node_review)
    g.add_node("aggregate", node_aggregate)
    g.add_node("qa_gate", node_qa_gate)
    g.add_node("publish", node_publish)
    g.add_edge(START, "sample")
    g.add_conditional_edges("sample", fan_out, ["review", "aggregate"])
    g.add_edge("review", "aggregate")
    g.add_edge("aggregate", "qa_gate")
    g.add_edge("qa_gate", "publish")
    g.add_edge("publish", END)
    return g.compile(checkpointer=checkpointer)


def get_graph():
    global _graph
    with _graph_lock:
        if _graph is None:
            import sqlite3

            conn = sqlite3.connect(str(settings.checkpoint_db), check_same_thread=False)
            _graph = build_graph(SqliteSaver(conn))
        return _graph


def run_until_gate(run: Run) -> None:
    """Sample, review, aggregate; stops at the QA interrupt. Called in a background thread by jobs.py."""
    store = get_store()
    config = {"configurable": {"thread_id": run.id}}
    try:
        get_graph().invoke({"run_id": run.id, "mode": run.mode, "picks": [s.alert_id for s in run.sample] if run.mode == "pick" else None, "reviews": {}}, config)
    except Exception as e:
        fresh = store.get_run(run.id) or run
        fresh.status = "error"
        fresh.error = f"{e.__class__.__name__}: {str(e)[:300]}"
        store.save_run(fresh)
        store.add_event(run.id, f"Run failed: {fresh.error}")


def resume_with_decisions(run_id: str, decisions: list[QADecision], qa_lead: str) -> Run:
    config = {"configurable": {"thread_id": run_id}}
    get_graph().invoke(Command(resume={"decisions": [d.model_dump() for d in decisions], "qa_lead": qa_lead}), config)
    run = get_store().get_run(run_id)
    assert run
    return run
