"""The LangGraph run end to end on the rules reviewer: sample, fan-out, aggregate, interrupt, resume, sign."""

import os
import time

os.environ.setdefault("SECONDLINE_EMBEDDER", "hash")
os.environ.setdefault("LLM_PROVIDER", "mock")

from secondline import jobs  # noqa: E402
from secondline.graph import policy_sample  # noqa: E402
from secondline.models import QADecision  # noqa: E402
from secondline.store import get_store  # noqa: E402


def _wait(run_id: str, timeout: float = 90) -> object:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = get_store().get_run(run_id)
        if r and r.status in ("awaiting_qa", "error", "signed"):
            return r
        time.sleep(0.2)
    raise AssertionError("run did not reach the QA gate in time")


def test_policy_sample_follows_qa_1_1(ctx):
    sample = policy_sample(ctx, "policy", seed="t")
    ids = {s.alert_id for s in sample}
    # every score >= 90, every high-risk customer, every PEP is in
    for a in ctx.data.casebook.alerts:
        c = ctx.data.customers[a.customer_id]
        if (a.match_score or 0) >= 90 or c.risk_rating == "High" or c.pep:
            assert a.id in ids, a.id
    # every analyst with remaining alerts is sampled at least once
    rest_analysts = {a.analyst_id for a in ctx.data.casebook.alerts if a.id not in ids}
    sampled_analysts = {ctx.data.alerts[i].analyst_id for i in ids}
    assert not (rest_analysts - sampled_analysts)
    assert policy_sample(ctx, "policy", seed="t") == sample  # deterministic per seed
    assert len(policy_sample(ctx, "all")) == 41
    assert [s.alert_id for s in policy_sample(ctx, "pick", ["ALT-2026-0102"])] == ["ALT-2026-0102"]


def test_full_run_to_signed():
    run = jobs.start_run("pick", picks=["ALT-2026-0102", "ALT-2026-0105", "ALT-2026-0114"])
    r = _wait(run.id)
    assert r.status == "awaiting_qa", r.error
    assert set(r.reviews) == {"ALT-2026-0102", "ALT-2026-0105", "ALT-2026-0114"}
    assert r.aggregate and r.aggregate.reviewed == 3
    assert r.aggregate.challenges_unbound == 0
    assert "SAN-4.1" in r.aggregate.clause_citations
    assert r.reviews["ALT-2026-0105"].verdict.agrees_with_disposition  # the SAN-3.3 trap stays clean
    # the gate is a real stop: submitting on a run that is not waiting is refused
    decisions = []
    for aid, rv in r.reviews.items():
        for ch in rv.verdict.challenges:
            decisions.append(QADecision(alert_id=aid, challenge_id=ch.id, decision="upheld" if ch.clause_id == "SAN-4.1" else "dismissed", reason="checked"))
    try:
        jobs.submit_qa(run.id, decisions, "")
        raise AssertionError("an unnamed QA lead must be refused (GOV-1.3)")
    except ValueError:
        pass
    signed = jobs.submit_qa(run.id, decisions, "Ines Varga")
    assert signed.status == "signed" and signed.qa_lead == "Ines Varga" and signed.signed_at
    assert "Upheld findings" in (signed.report_md or "") and "SAN-4.1" in signed.report_md
    ch = next(c for c in signed.reviews["ALT-2026-0114"].verdict.challenges if c.clause_id == "SAN-4.1")
    assert ch.qa_decision == "upheld"
    try:
        jobs.submit_qa(run.id, decisions, "Ines Varga")
        raise AssertionError("a signed run cannot be signed again")
    except ValueError:
        pass


def test_recover_interrupted_marks_stale_runs():
    from datetime import datetime, timezone

    from secondline.models import Run

    store = get_store()
    run = Run(id="stale000test", created_at=datetime.now(timezone.utc), status="reviewing", provider="mock", model="rules-baseline")
    store.save_run(run)
    assert "stale000test" in jobs.recover_interrupted()
    assert store.get_run("stale000test").status == "error"
    store.delete_run("stale000test")
