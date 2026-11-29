"""Background execution of QA runs, and recovery after a restart. The API calls these; the graph does the work."""

from __future__ import annotations

import secrets
import threading
from datetime import datetime, timezone

from .config import settings
from .graph import ctx, policy_sample, resume_with_decisions, run_until_gate
from .models import QADecision, Run, SampleEntry
from .store import get_store


def preview_sample(mode: str = "policy", picks: list[str] | None = None) -> list[SampleEntry]:
    return policy_sample(ctx(), mode, picks, seed="preview")


def start_run(mode: str = "policy", picks: list[str] | None = None, provider: str | None = None, model: str | None = None) -> Run:
    store = get_store()
    provider = (provider or settings.llm_provider).lower()
    model = model or (settings.model if provider != "mock" else "rules-baseline")
    if mode not in ("policy", "all", "pick"):
        raise ValueError(f"unknown sample mode {mode!r}")
    if mode == "pick":
        known = ctx().data.alerts
        picks = [p for p in dict.fromkeys(picks or []) if p in known]
        if not picks:
            raise ValueError("pick mode needs at least one known alert id")
    run = Run(id=secrets.token_hex(6), created_at=datetime.now(timezone.utc).replace(microsecond=0), status="sampling",
              provider=provider, model=model, mode=mode)  # type: ignore[arg-type]
    if mode == "pick":
        run.sample = [SampleEntry(alert_id=p, reason="picked by the QA lead") for p in (picks or [])]
    store.save_run(run)
    store.add_event(run.id, f"Run created: reviewer {provider} / {model}, tools via {settings.tools_via}, concurrency {settings.concurrency}")
    threading.Thread(target=run_until_gate, args=(run,), daemon=True, name=f"run-{run.id}").start()
    return run


def submit_qa(run_id: str, decisions: list[QADecision], qa_lead: str) -> Run:
    store = get_store()
    run = store.get_run(run_id)
    if not run:
        raise KeyError(run_id)
    if run.status != "awaiting_qa":
        raise ValueError(f"run {run_id} is {run.status}, not awaiting_qa")
    qa_lead = (qa_lead or "").strip()
    if not qa_lead:
        raise ValueError("the QA lead must be named (GOV-1.3)")
    return resume_with_decisions(run_id, decisions, qa_lead)


def recover_interrupted() -> list[str]:
    """Runs that were mid-flight when the process died cannot continue (their threads are gone). Mark them."""
    store = get_store()
    touched = []
    for run in store.list_runs():
        if run.status in ("sampling", "reviewing", "aggregating"):
            run.status = "error"
            run.error = "the server restarted while this run was in progress; start a new run"
            store.save_run(run)
            store.add_event(run.id, run.error)
            touched.append(run.id)
    return touched
