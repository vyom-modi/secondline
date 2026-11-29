"""One second-line review: the reviewer prompt, the tool loop, the binding check, the cost line."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Callable

from .bind import bind_verdict
from .config import settings
from .llm import LoopResult, price_for, run_anthropic, run_openai_compat
from .models import Review, ToolCall, VerdictDraft
from .rules import review_with_rules
from .telemetry import span
from .tools import ToolContext, call_tool

SYSTEM_PROMPT = """You are the second line of defence at Northgate Bank: a Compliance Quality Assurance reviewer. The first
line has closed an alert. You re-perform the decision against the bank's written Financial Crime Compliance policy and
challenge the disposition where it does not comply.

How you work:
1. Start with get_alert. Then read what the decision rested on: get_customer (pass as_of = the alert's raised date),
   get_watchlist_entry and compare_identity for sanctions alerts, get_jurisdiction for payments, get_analyst when a
   second reviewer's independence matters.
2. Find the clauses that govern this kind of alert with search_policy, then read each one you intend to rely on in
   full with get_clause. Read the neighbouring clauses too: policies have exceptions and thresholds (weak matches,
   correspondent accounts, former PEPs, recorded extensions, value limits), and an exception that applies means there
   is no breach. Check numbers against the clause, not against memory.
3. Judge the record, not the outcome. A disposition that is correct in result but skipped a required step is still a
   breach (GOV-1.2). A disposition that followed every applicable clause is compliant even if you would have been more
   cautious; then agree with it.
4. Every challenge names one clause id exactly as written (for example SAN-4.1) and quotes 8 to 40 words copied
   verbatim from that clause's text. Quotes are checked mechanically against the policy; a paraphrase or a quote from
   a different clause makes the challenge unbound and it will not count. Put what the analyst did or omitted in
   `finding`, and name where the facts came from in `evidence`.
5. Severity: high = the alert should not have been closed as it was (a potential true match closed, a required
   escalation or EDD missing, a structuring pattern dismissed); medium = a required step or record missing although
   the outcome may stand (second reviewer, timeliness, evidence not on file); low = documentation quality.
6. One challenge per distinct breach. Do not raise the same omission under several clauses; pick the most specific
   clause. Do not challenge what the record does not show. Observations are for remarks you cannot tie to a clause.
7. The challenge is against the disposition, not the analyst (QA-1.4). Write plainly; the QA lead reads the summary
   in a queue.
8. Finish by calling submit_review exactly once. Set agrees_with_disposition to false only when a high-severity
   challenge stands, and then give recommended_disposition: the disposition the record supports. If the outcome can
   stand once the missing step is performed (an independent second review, an EDD record, a recorded extension),
   recommend the same disposition and say in the finding what must be redone.

Facts you are given are the bank's records; business days to close are already counted for you and exclude weekends
and bank holidays. You have a budget of about {budget} tool calls; plan the reads, do not repeat them."""

USER_PROMPT = "Review alert {alert_id} against policy version {version}. Start with get_alert.{oracle}"


def _oracle_block(policy, clause_ids: list[str]) -> str:
    parts = []
    for cid in clause_ids:
        c = policy.by_id.get(cid)
        if c:
            parts.append(f"{c.id} {c.title}\n{c.text}")
    if not parts:
        return ""
    return "\n\nFor this review the following clauses are known to be relevant (you may still read others):\n\n" + "\n\n".join(parts)


def review_alert(ctx: ToolContext, alert_id: str, *, on_tool_result: Callable[[ToolCall], None] | None = None,
                 on_usage: Callable[[int, int, int], None] | None = None, provider: str | None = None, model: str | None = None,
                 oracle_clauses: list[str] | None = None, max_calls: int | None = None, call=None) -> Review:
    """Run one review. `call` lets the caller route tool calls elsewhere (the MCP client); default is in-process."""
    provider = (provider or settings.llm_provider).lower()
    model = model or settings.model
    max_calls = max_calls or settings.max_tool_calls
    review = Review(alert_id=alert_id, provider=provider, model=model if provider != "mock" else "rules-baseline", oracle=bool(oracle_clauses))
    trace: list[ToolCall] = []
    t_start = time.time()
    exec_call = call or (lambda name, args: call_tool(ctx, name, args))

    def on_tool(name: str, args: dict) -> dict:
        t0 = time.time()
        out = exec_call(name, args)
        tc = ToolCall(seq=len(trace) + 1, name=name, args=args, ok="error" not in out, result_preview=json.dumps(out, default=str)[:400], ms=int((time.time() - t0) * 1000))
        trace.append(tc)
        if on_tool_result:
            on_tool_result(tc)
        return out

    def usage(i: int, o: int, ms: int) -> None:
        if on_usage:
            on_usage(i, o, ms)

    with span("secondline.review", **{"secondline.alert_id": alert_id, "secondline.provider": provider}):
        if provider == "mock":
            draft = review_with_rules(ctx, alert_id, call=on_tool)
            result = LoopResult(verdict=draft, rounds=0, protocol="none")
        else:
            system = SYSTEM_PROMPT.format(budget=max_calls)
            user = USER_PROMPT.format(alert_id=alert_id, version=ctx.policy.version, oracle=_oracle_block(ctx.policy, oracle_clauses or []))
            if provider == "anthropic":
                result = run_anthropic(system, user, on_tool, usage, max_calls, model=model)
            elif provider == "openai_compat":
                result = run_openai_compat(system, user, on_tool, usage, max_calls, model=model)
            else:
                result = LoopResult(verdict=None, error=f"unknown provider {provider}")

    review.trace = trace
    review.rounds = result.rounds
    review.input_tokens, review.output_tokens = result.input_tokens, result.output_tokens
    pin, pout = price_for(model) if provider == "anthropic" else (settings.price_in_per_mtok, settings.price_out_per_mtok)
    review.cost_usd = round(result.input_tokens / 1e6 * pin + result.output_tokens / 1e6 * pout, 6)
    review.forced_submit = result.forced_submit
    review.tool_protocol = result.protocol  # type: ignore[assignment]
    review.latency_ms = int((time.time() - t_start) * 1000)
    review.finished_at = datetime.now(timezone.utc).replace(microsecond=0)
    if result.verdict is None:
        review.error = result.error or "no verdict"
        return review
    review.verdict = bind_verdict(ctx.policy, result.verdict)
    if result.notes:
        review.verdict.observations.extend(f"(system) {n}" for n in result.notes)
    return review
