"""The tools a reviewer can call. One registry serves the in-process agent loop, the MCP server and the tests.

Tools return facts, never policy judgements: `compare_identity` says the dates of birth are eleven years apart, it
does not say that is a discriminator. The policy is reached through `search_policy` / `get_clause` only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

from pydantic import BaseModel, Field

from .data import Data, load_data
from .models import VerdictDraft
from .policy import Policy, load_policy
from .retrieval import PolicyIndex, get_index


@dataclass
class ToolContext:
    data: Data
    policy: Policy
    index: PolicyIndex


def default_context(in_memory_index: bool = False) -> ToolContext:
    return ToolContext(data=load_data(), policy=load_policy(), index=get_index(in_memory_index))


# ----------------------------------------------------------------------------------------------- argument schemas


class AlertArgs(BaseModel):
    alert_id: str = Field(description="Alert identifier, e.g. ALT-2026-0101")


class CustomerArgs(BaseModel):
    customer_id: str = Field(description="Customer identifier, e.g. C004")
    as_of: date | None = Field(default=None, description="Date to compute ages against (normally the alert's raised date)")


class EntryArgs(BaseModel):
    entry_id: str = Field(description="Watchlist entry identifier, e.g. W003")


class AnalystArgs(BaseModel):
    analyst_id: str = Field(description="Analyst or reviewer identifier, e.g. A05, M01, C01")


class JurisdictionArgs(BaseModel):
    code: str = Field(description="Two-letter jurisdiction code from Appendix A, e.g. GA")


class SearchArgs(BaseModel):
    query: str = Field(description="What you need the policy to say, in plain words or with a clause id")
    k: int = Field(default=5, ge=1, le=10)


class ClauseArgs(BaseModel):
    clause_id: str = Field(description="Clause identifier exactly as written, e.g. SAN-3.1, APP-A")


class NoArgs(BaseModel):
    pass


# ----------------------------------------------------------------------------------------------- implementations


def _alert(ctx: ToolContext, alert_id: str) -> dict:
    a = ctx.data.alerts.get(alert_id)
    if not a:
        return {"error": f"no alert {alert_id}"}
    d = a.model_dump(mode="json")
    analyst = ctx.data.analysts.get(a.analyst_id)
    reviewer = ctx.data.analysts.get(a.second_reviewer_id) if a.second_reviewer_id else None
    d["analyst_name"] = analyst.name if analyst else None
    d["second_reviewer_name"] = reviewer.name if reviewer else None
    d["business_days_to_close"] = ctx.data.business_days_between(a.raised_at.date(), a.closed_at.date())
    d["business_days_note"] = "counted from the raised date to the closed date, excluding weekends and Northgate Bank holidays"
    for m in d.get("media", []):
        pub = date.fromisoformat(m["published"])
        m["age_years_at_alert"] = round((a.raised_at.date() - pub).days / 365.25, 1)
    if a.transactions:
        cash_in = [t for t in a.transactions if t.channel == "cash" and t.direction == "in"]
        d["transaction_summary"] = {
            "count": len(a.transactions),
            "cash_deposits": len(cash_in),
            "cash_deposit_total": sum(t.amount for t in cash_in),
            "span_days": (max(t.date for t in a.transactions) - min(t.date for t in a.transactions)).days,
            "counterparty_countries": sorted({t.counterparty_country for t in a.transactions if t.counterparty_country}),
            "correspondent_codes": sorted({t.correspondent_code for t in a.transactions if t.correspondent_code}),
        }
    return d


def _customer(ctx: ToolContext, customer_id: str, as_of: date | None = None) -> dict:
    c = ctx.data.customers.get(customer_id)
    if not c:
        return {"error": f"no customer {customer_id}"}
    d = c.model_dump(mode="json")
    d["identity_document_on_file"] = c.id_type is not None
    if c.pep and c.pep_left_office and as_of:
        d["pep_years_since_left_office_at"] = {"as_of": as_of.isoformat(), "years": round((as_of - c.pep_left_office).days / 365.25, 1)}
    elif c.pep and not c.pep_left_office:
        d["pep_status"] = "currently in office"
    return d


def _entry(ctx: ToolContext, entry_id: str) -> dict:
    w = ctx.data.watchlist.get(entry_id)
    if not w:
        return {"error": f"no watchlist entry {entry_id}"}
    d = w.model_dump(mode="json")
    d["dob_precision"] = "none" if not w.dob else ("year" if len(w.dob) == 4 else "full")
    return d


def _compare_identity(ctx: ToolContext, alert_id: str) -> dict:
    """Field-by-field comparison between the alerted customer and the watchlist entry. Facts only."""
    a = ctx.data.alerts.get(alert_id)
    if not a:
        return {"error": f"no alert {alert_id}"}
    if not a.watchlist_entry_id:
        return {"error": f"{alert_id} is a {a.kind} alert with no watchlist entry"}
    c, w = ctx.data.customers[a.customer_id], ctx.data.watchlist[a.watchlist_entry_id]
    out: dict[str, Any] = {"alert_id": alert_id, "match_score": a.match_score, "customer": c.name, "entry": w.primary_name, "aliases": w.aliases}
    # date of birth
    if c.dob and w.dob:
        if len(w.dob) == 4:
            years = abs(c.dob.year - int(w.dob))
            out["date_of_birth"] = {"customer": c.dob.isoformat(), "entry": w.dob, "entry_precision": "year", "years_apart": years}
        else:
            wd = date.fromisoformat(w.dob)
            years = round(abs((c.dob - wd).days) / 365.25, 1)
            out["date_of_birth"] = {"customer": c.dob.isoformat(), "entry": w.dob, "entry_precision": "full", "years_apart": years, "same": c.dob == wd}
    else:
        out["date_of_birth"] = {"customer": c.dob.isoformat() if c.dob else None, "entry": w.dob, "entry_precision": "none" if not w.dob else "full", "comparable": False}

    def cmp(cv, wv):
        if cv is None or wv is None:
            return {"customer": cv, "entry": wv, "comparable": False}
        return {"customer": cv, "entry": wv, "same": str(cv).lower() == str(wv).lower()}

    out["nationality"] = cmp(c.nationality, w.nationality)
    out["gender"] = cmp(c.gender, w.gender)
    out["place_of_birth"] = cmp(c.place_of_birth, w.place_of_birth)
    out["identity_document_on_file"] = {"type": c.id_type, "number": c.id_number}
    out["identifiers"] = {"customer": c.id_number, "entry": w.identifiers, "customer_number_appears_on_entry": bool(c.id_number and c.id_number in w.identifiers), "comparable": bool(c.id_number and w.identifiers)}
    out["note"] = "This tool reports differences; which differences count as discriminators is a policy question (see SAN-3)."
    return out


def _analyst(ctx: ToolContext, analyst_id: str) -> dict:
    a = ctx.data.analysts.get(analyst_id)
    if not a:
        return {"error": f"no analyst {analyst_id}"}
    d = a.model_dump()
    mgr = ctx.data.analysts.get(a.manager_id) if a.manager_id else None
    d["manager_name"] = mgr.name if mgr else None
    d["direct_reports"] = ctx.data.direct_reports(analyst_id)
    return d


def _jurisdiction(ctx: ToolContext, code: str) -> dict:
    j = ctx.policy.jurisdictions.get(code.upper())
    if not j:
        return {"error": f"no jurisdiction {code} in Appendix A", "known_codes": sorted(ctx.policy.jurisdictions)}
    return {"code": j.code, "name": j.name, "rating": j.rating, "correspondent_accounts": ctx.policy.correspondents, "source": "APP-A"}


def _search_policy(ctx: ToolContext, query: str, k: int = 5) -> dict:
    hits = ctx.index.search(query, k=k, mode="hybrid")
    return {"query": query, "hits": [{"clause_id": h.clause_id, "title": h.title, "section": h.section, "text": h.text} for h in hits]}


def _clause(ctx: ToolContext, clause_id: str) -> dict:
    c = ctx.policy.by_id.get(clause_id.upper())
    if not c:
        return {"error": f"no clause {clause_id}", "hint": "use search_policy or list_policy_sections"}
    return {"clause_id": c.id, "title": c.title, "section": c.section, "text": c.text}


def _sections(ctx: ToolContext) -> dict:
    return {"sections": [{"section": s["section"], "clauses": [{"id": i, "title": ctx.policy.by_id[i].title} for i in s["clause_ids"]]} for s in ctx.policy.sections()]}


# ----------------------------------------------------------------------------------------------- registry


@dataclass
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[..., dict]
    terminal: bool = False


TOOLS: list[ToolSpec] = [
    ToolSpec("get_alert", "The alert as the first line closed it: disposition, narrative, analyst, timings, transactions or media, with business days to close.", AlertArgs, _alert),
    ToolSpec("get_customer", "The customer file: identity document, nationality, residence, risk rating, PEP status and dates. Pass as_of to get years since a PEP left office.", CustomerArgs, _customer),
    ToolSpec("get_watchlist_entry", "The watchlist entry the alert matched: names, aliases, date of birth (full, year-only or none), nationality, identifiers.", EntryArgs, _entry),
    ToolSpec("compare_identity", "Side-by-side of the customer and the watchlist entry for a sanctions alert: which fields are the same, which differ, years apart. Facts only.", AlertArgs, _compare_identity),
    ToolSpec("get_analyst", "Who an analyst or reviewer is, their team, their manager and their direct reports (for independence of the second reviewer).", AnalystArgs, _analyst),
    ToolSpec("get_jurisdiction", "A jurisdiction's rating (Standard, Elevated, High) from Appendix A, and the bank's correspondent account codes.", JurisdictionArgs, _jurisdiction),
    ToolSpec("search_policy", "Hybrid search over the policy manual. Returns the most relevant clauses with their ids and full text.", SearchArgs, _search_policy),
    ToolSpec("get_clause", "One policy clause by id, full text.", ClauseArgs, _clause),
    ToolSpec("list_policy_sections", "Table of contents of the policy: sections and clause ids with titles.", NoArgs, _sections),
    ToolSpec("submit_review", "Submit your final verdict on the disposition. Call this exactly once, when you are done.", VerdictDraft, lambda ctx, **kw: {"submitted": True}, terminal=True),
]
BY_NAME: dict[str, ToolSpec] = {t.name: t for t in TOOLS}


def call_tool(ctx: ToolContext, name: str, args: dict) -> dict:
    spec = BY_NAME.get(name)
    if not spec:
        return {"error": f"unknown tool {name}", "tools": list(BY_NAME)}
    try:
        parsed = spec.args.model_validate(args or {})
    except Exception as e:
        return {"error": f"invalid arguments for {name}: {str(e)[:300]}"}
    try:
        return spec.fn(ctx, **parsed.model_dump())
    except Exception as e:  # a tool bug must come back as a tool error, not kill the review
        return {"error": f"{name} failed: {e.__class__.__name__}: {str(e)[:200]}"}


def _schema(spec: ToolSpec) -> dict:
    s = spec.args.model_json_schema()
    s.pop("title", None)
    return s


def anthropic_tools() -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": _schema(t)} for t in TOOLS]


def openai_tools() -> list[dict]:
    return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": _schema(t)}} for t in TOOLS]


def tool_manual() -> str:
    """Plain-text description of the tools, for models without native tool calling (prompt protocol)."""
    lines = []
    for t in TOOLS:
        lines.append(f"- {t.name}: {t.description}\n  arguments JSON schema: {json.dumps(_schema(t))}")
    return "\n".join(lines)
