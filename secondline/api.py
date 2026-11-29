"""HTTP surface: server-rendered pages (Jinja2 + htmx for the live run page) and a JSON API next to them."""

from __future__ import annotations

import html
import importlib
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from pydantic import BaseModel

from . import __version__
from .config import ROOT, settings
from .models import QADecision, Run
from .seed import seed_data_dir
from .store import get_store
from .tools import default_context


@asynccontextmanager
async def _lifespan(_: FastAPI):
    for name in seed_data_dir(settings.data_dir):  # empty data dir (free host after a restart): start from the demo snapshot
        print(f"[seed] copied demo {name} into {settings.data_dir}")
    yield


app = FastAPI(title="Second Line", version=__version__, lifespan=_lifespan)
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
templates = Jinja2Templates(directory=str(ROOT / "templates"))

STAGES = [
    ("sampling", "Sample", "QA-1.1 picks the alerts: every strong match, high-risk or PEP closure, plus a stratified ten percent of the rest."),
    ("reviewing", "Review", "Each sampled disposition is re-performed against the policy; every challenge must quote the clause it rests on."),
    ("aggregating", "Aggregate", "Challenges are tallied by clause and by analyst; clauses the sample never exercised are listed."),
    ("awaiting_qa", "QA sign-off", "The QA Lead upholds, amends or dismisses each challenge. Nothing leaves the second line until a person signs."),
    ("signed", "Signed", "The report is final and goes back to the first line for remediation within five business days."),
]
KIND_LABEL = {"sanctions": "Sanctions", "tm_structuring": "TM structuring", "tm_jurisdiction": "TM jurisdiction", "tm_passthrough": "TM pass-through", "pep": "PEP", "adverse_media": "Adverse media"}
DISPO_LABEL = {"false_positive": "False positive", "potential_true_match": "Potential true match", "true_match": "True match", "closed_no_action": "Closed, no action", "escalated_edd": "Escalated to EDD", "referred_sar": "Referred for SAR"}


def _jobs():
    return importlib.import_module(os.environ.get("SECONDLINE_JOBS_MODULE", "secondline.jobs"))


# ----------------------------------------------------------------------------------------------- helpers


def fmt_dt(v) -> str:
    if not v:
        return ""
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v)
        except ValueError:
            return v
    return v.strftime("%d %b %Y, %H:%M")


def fmt_date(v) -> str:
    if not v:
        return ""
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v)
        except ValueError:
            return v
    return v.strftime("%d %b %Y")


def fmt_num(v) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return str(v)


def fmt_money(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def fmt_cost(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    if v == 0:
        return "free tier"
    return f"${v:.4f}" if v < 0.01 else f"${v:.2f}"


def fmt_ms(ms) -> str:
    try:
        ms = int(ms)
    except (TypeError, ValueError):
        return ""
    return f"{ms} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def mark_quote(text: str, quote: str) -> Markup:
    """Clause text with the verbatim quote marked. Whitespace-tolerant, case-insensitive; falls back to the plain text."""
    safe = html.escape(text)
    words = [re.escape(html.escape(w)) for w in quote.split() if w.strip()]
    if not words:
        return Markup(safe)
    pat = re.compile(r"\s+".join(words), re.IGNORECASE)
    m = pat.search(safe)
    if not m:
        return Markup(safe)
    return Markup(safe[: m.start()] + "<mark>" + safe[m.start() : m.end()] + "</mark>" + safe[m.end() :])


def md_lite(md: str) -> Markup:
    """Headings, paragraphs, lists and pipe tables. Enough for the signed report; everything is escaped."""
    out, para, lst, table = [], [], [], []

    def flush_para():
        if para:
            out.append("<p>" + " ".join(html.escape(x) for x in para) + "</p>")
            para.clear()

    def flush_list():
        if lst:
            out.append("<ul>" + "".join(f"<li>{html.escape(x)}</li>" for x in lst) + "</ul>")
            lst.clear()

    def flush_table():
        if table:
            rows = [r for r in table if not re.match(r"^\s*\|?\s*:?-{2,}", r)]
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            if cells:
                head = "".join(f"<th>{html.escape(c)}</th>" for c in cells[0])
                body = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in cells[1:])
                out.append(f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
            table.clear()

    for line in (md or "").splitlines():
        s = line.rstrip()
        if s.startswith("|"):
            flush_para(); flush_list(); table.append(s); continue
        flush_table()
        if not s.strip():
            flush_para(); flush_list(); continue
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush_para(); flush_list()
            n = min(len(m.group(1)) + 1, 5)
            out.append(f"<h{n}>{html.escape(m.group(2))}</h{n}>"); continue
        if re.match(r"^\s*[-*]\s+", s):
            flush_para(); lst.append(re.sub(r"^\s*[-*]\s+", "", s)); continue
        flush_list(); para.append(s.strip())
    flush_para(); flush_list(); flush_table()
    return Markup("\n".join(out))


def stage_index(status: str) -> int:
    for i, (key, _, _) in enumerate(STAGES):
        if key == status:
            return i
    return -1


def run_summary(run: Run) -> dict:
    bound = unbound = disagreed = 0
    cost = 0.0
    for r in run.reviews.values():
        cost += r.cost_usd
        if r.verdict:
            if not r.verdict.agrees_with_disposition:
                disagreed += 1
            for c in r.verdict.challenges:
                if c.status == "bound":
                    bound += 1
                else:
                    unbound += 1
    return {"bound": bound, "unbound": unbound, "disagreed": disagreed, "cost": cost, "reviewed": len(run.reviews), "sample": len(run.sample)}


def top_severity(review) -> str | None:
    if not review or not review.verdict:
        return None
    order = {"high": 3, "medium": 2, "low": 1}
    sev = [c.severity for c in review.verdict.challenges if c.status == "bound"]
    return max(sev, key=lambda s: order[s]) if sev else None


def citation_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for run in get_store().list_runs():
        for r in run.reviews.values():
            if r.verdict:
                for c in r.verdict.challenges:
                    if c.status == "bound":
                        counts[c.clause_id] = counts.get(c.clause_id, 0) + 1
    return counts


def alert_view(ctx, alert) -> dict:
    """The record as the pages show it: alert plus the people and files around it."""
    d = ctx.data
    analyst = d.analysts.get(alert.analyst_id)
    reviewer = d.analysts.get(alert.second_reviewer_id) if alert.second_reviewer_id else None
    customer = d.customers.get(alert.customer_id)
    entry = d.watchlist.get(alert.watchlist_entry_id) if alert.watchlist_entry_id else None
    bd = d.business_days_between(alert.raised_at.date(), alert.closed_at.date())
    return {"alert": alert, "analyst": analyst, "reviewer": reviewer, "customer": customer, "entry": entry, "business_days": bd,
            "kind_label": KIND_LABEL.get(alert.kind, alert.kind), "dispo_label": DISPO_LABEL.get(alert.disposition, alert.disposition)}


templates.env.filters.update(dt=fmt_dt, date=fmt_date, num=fmt_num, money=fmt_money, cost=fmt_cost, ms=fmt_ms, mdlite=md_lite)
templates.env.globals.update(STAGES=STAGES, KIND_LABEL=KIND_LABEL, DISPO_LABEL=DISPO_LABEL, stage_index=stage_index, run_summary=run_summary,
                             top_severity=top_severity, mark_quote=mark_quote, settings=settings, version=__version__, tojson_compact=lambda v: json.dumps(v, default=str, separators=(",", ":")))


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx)


def _run_or_404(run_id: str) -> Run:
    run = get_store().get_run(run_id)
    if not run:
        raise HTTPException(404, f"no run {run_id}")
    return run


# ----------------------------------------------------------------------------------------------- pages


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def home(request: Request):
    ctx = default_context()
    runs = get_store().list_runs()
    try:
        preview = _jobs().preview_sample("policy")
    except Exception:
        preview = []
    return render(request, "home.html", runs=runs, preview_count=len(preview), total_alerts=len(ctx.data.alerts), policy=ctx.policy,
                  stats=get_store().call_stats(), embedder=ctx.index.embedder.name)


@app.post("/runs")
def create_run_form(mode: str = Form("policy"), picks: str = Form("")):
    pick_ids = [p.strip() for p in re.split(r"[\s,]+", picks) if p.strip()] if mode == "pick" else None
    try:
        run = _jobs().start_run(mode=mode, picks=pick_ids)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RedirectResponse(f"/runs/{run.id}", status_code=303)


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(request: Request, run_id: str):
    run = _run_or_404(run_id)
    ctx = default_context()
    return render(request, "run.html", run=run, ctx=ctx, data=ctx.data, policy=ctx.policy, fragment=False)


@app.get("/runs/{run_id}/fragment", response_class=HTMLResponse)
def run_fragment(request: Request, run_id: str):
    run = _run_or_404(run_id)
    ctx = default_context()
    return render(request, "_run_body.html", run=run, ctx=ctx, data=ctx.data, policy=ctx.policy, fragment=True)


@app.post("/runs/{run_id}/qa")
async def qa_form(request: Request, run_id: str):
    form = await request.form()
    qa_lead = (form.get("qa_lead") or "").strip()
    if not qa_lead:
        raise HTTPException(400, "QA lead name is required to sign")
    decisions: list[QADecision] = []
    for key, value in form.multi_items():
        m = re.match(r"^decision\[(.+?)\]\[(.+?)\]$", key)
        if not m or not value:
            continue
        alert_id, ch_id = m.group(1), m.group(2)
        decisions.append(QADecision(alert_id=alert_id, challenge_id=ch_id, decision=value,
                                    reason=(form.get(f"reason[{alert_id}][{ch_id}]") or "").strip(),
                                    amended_finding=(form.get(f"amended[{alert_id}][{ch_id}]") or "").strip() or None))
    try:
        _jobs().submit_qa(run_id, decisions, qa_lead)
    except KeyError:
        raise HTTPException(404, f"no run {run_id}")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@app.get("/runs/{run_id}/cases/{alert_id}", response_class=HTMLResponse)
def case_page(request: Request, run_id: str, alert_id: str):
    run = _run_or_404(run_id)
    ctx = default_context()
    alert = ctx.data.alerts.get(alert_id)
    if not alert:
        raise HTTPException(404, f"no alert {alert_id}")
    review = run.reviews.get(alert_id)
    return render(request, "case.html", run=run, review=review, rec=alert_view(ctx, alert), policy=ctx.policy, data=ctx.data)


@app.get("/policy", response_class=HTMLResponse)
def policy_page(request: Request, q: str = ""):
    ctx = default_context()
    hits = ctx.index.search(q, k=6) if q.strip() else []
    return render(request, "policy.html", policy=ctx.policy, counts=citation_counts(), q=q, hits=hits)


@app.get("/cases", response_class=HTMLResponse)
def cases_page(request: Request):
    ctx = default_context()
    rows = [alert_view(ctx, a) for a in ctx.data.casebook.alerts]
    return render(request, "cases.html", rows=rows, data=ctx.data)


@app.get("/cases/{alert_id}", response_class=HTMLResponse)
def case_record_page(request: Request, alert_id: str):
    ctx = default_context()
    alert = ctx.data.alerts.get(alert_id)
    if not alert:
        raise HTTPException(404, f"no alert {alert_id}")
    return render(request, "case_record.html", rec=alert_view(ctx, alert), data=ctx.data, policy=ctx.policy)


# ----------------------------------------------------------------------------------------------- JSON API


class CreateRun(BaseModel):
    mode: str = "policy"
    picks: list[str] | None = None
    provider: str | None = None
    model: str | None = None


class QABody(BaseModel):
    qa_lead: str
    decisions: list[QADecision]


@app.get("/api/health")
def health():
    ctx = default_context()
    return {"ok": True, "version": __version__, "provider": settings.llm_provider, "model": settings.model, "embedder": ctx.index.embedder.name,
            "tools_via": settings.tools_via, "policy_version": ctx.policy.version, "alerts": len(ctx.data.alerts)}


@app.get("/api/runs")
def api_runs():
    return [{"id": r.id, "created_at": r.created_at, "status": r.status, "provider": r.provider, "model": r.model, "mode": r.mode, **run_summary(r)} for r in get_store().list_runs()]


@app.post("/api/runs", response_model=Run)
def api_create_run(body: CreateRun):
    try:
        return _jobs().start_run(mode=body.mode, picks=body.picks, provider=body.provider, model=body.model)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/runs/{run_id}", response_model=Run)
def api_run(run_id: str):
    return _run_or_404(run_id)


@app.post("/api/runs/{run_id}/qa", response_model=Run)
def api_qa(run_id: str, body: QABody):
    _run_or_404(run_id)
    try:
        return _jobs().submit_qa(run_id, body.decisions, body.qa_lead)
    except KeyError:
        raise HTTPException(404, f"no run {run_id}")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/runs/{run_id}/report.md")
def api_report(run_id: str):
    run = _run_or_404(run_id)
    if not run.report_md:
        raise HTTPException(404, "the run has no report yet")
    return PlainTextResponse(run.report_md, media_type="text/markdown")


@app.get("/api/runs/{run_id}/sample")
def api_sample(run_id: str):
    return _run_or_404(run_id).sample


@app.get("/api/sample/preview")
def api_sample_preview(mode: str = "policy", picks: str = ""):
    pick_ids = [p for p in re.split(r"[\s,]+", picks) if p] or None
    return _jobs().preview_sample(mode, pick_ids)


@app.get("/api/policy/clauses")
def api_clauses():
    ctx = default_context()
    counts = citation_counts()
    return [{**c.model_dump(), "citations": counts.get(c.id, 0)} for c in ctx.policy.clauses]


@app.get("/api/policy/search")
def api_policy_search(q: str, k: int = 5, mode: str = "hybrid"):
    ctx = default_context()
    return [h.__dict__ for h in ctx.index.search(q, k=max(1, min(k, 10)), mode=mode)]


@app.get("/api/alerts")
def api_alerts():
    ctx = default_context()
    return [{"id": a.id, "kind": a.kind, "customer_id": a.customer_id, "analyst_id": a.analyst_id, "disposition": a.disposition, "match_score": a.match_score,
             "raised_at": a.raised_at, "closed_at": a.closed_at} for a in ctx.data.casebook.alerts]


@app.get("/api/alerts/{alert_id}")
def api_alert(alert_id: str):
    ctx = default_context()
    a = ctx.data.alerts.get(alert_id)
    if not a:
        raise HTTPException(404, f"no alert {alert_id}")
    return a


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
    return templates.TemplateResponse(request, "error.html", {"status": exc.status_code, "detail": exc.detail}, status_code=exc.status_code)


_FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="4" fill="#1f2a2e"/>'
            '<path d="M8 11h16M8 16h16M8 21h10" stroke="#f4f1ea" stroke-width="2.5" stroke-linecap="round"/></svg>')


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    from fastapi.responses import Response

    return Response(_FAVICON, media_type="image/svg+xml")
