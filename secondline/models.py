"""Pydantic models: the policy, the casebook the first line produced, and what the second line writes about it.

Ground truth (planted violations) is deliberately NOT part of these models or of the casebook file: it lives in
`demo/truth.json` and is only ever read by the evals, never by the tools the reviewer can call.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

# ----------------------------------------------------------------------------------------------- policy


class Clause(BaseModel):
    id: str  # SAN-3.1, APP-A, ...
    section: str  # "2 Sanctions name screening (SAN)"
    title: str
    text: str
    order: int


# ----------------------------------------------------------------------------------------------- casebook

RiskRating = Literal["Low", "Medium", "High"]
AlertKind = Literal["sanctions", "tm_structuring", "tm_jurisdiction", "tm_passthrough", "pep", "adverse_media"]
Disposition = Literal["false_positive", "potential_true_match", "true_match", "closed_no_action", "escalated_edd", "referred_sar"]


class Analyst(BaseModel):
    id: str  # A01
    name: str
    team: str
    manager_id: str | None = None  # another analyst/manager id; used for "independent second reviewer"


class Customer(BaseModel):
    id: str  # C001
    name: str
    dob: date | None = None
    gender: Literal["F", "M"] | None = None
    nationality: str  # jurisdiction code (Appendix A)
    residence: str  # jurisdiction code
    place_of_birth: str | None = None
    id_type: Literal["passport", "national_id"] | None = None  # None -> no identity document on file
    id_number: str | None = None
    risk_rating: RiskRating = "Medium"
    pep: bool = False
    pep_function: str | None = None
    pep_left_office: date | None = None
    pep_declassification_ref: str | None = None  # e.g. "SCM-2026-017" when a senior compliance manager approved
    occupation: str = ""
    onboarded: date | None = None
    expected_monthly_turnover: int | None = None


class WatchlistEntry(BaseModel):
    id: str  # W001
    list_name: str
    primary_name: str
    aliases: list[str] = Field(default_factory=list)
    dob: str | None = None  # "1971-04-09" (full) | "1971" (year only) | None
    gender: Literal["F", "M"] | None = None
    nationality: str | None = None
    place_of_birth: str | None = None
    identifiers: list[str] = Field(default_factory=list)  # passport numbers etc., as the list records them
    programme: str = ""


class Transaction(BaseModel):
    id: str
    date: date
    direction: Literal["in", "out"]
    amount: float
    currency: str = "EUR"
    channel: Literal["cash", "wire", "card"]
    counterparty_name: str | None = None
    counterparty_country: str | None = None  # jurisdiction code
    correspondent_code: str | None = None  # CORR-GA-02 when routed through / paid to a correspondent
    memo: str | None = None


class MediaItem(BaseModel):
    source: str  # publication / court / regulator; "online search" marks an unnamed source
    published: date
    headline: str
    allegation: Literal["fraud", "money_laundering", "terrorist_financing", "sanctions_evasion", "corruption", "other"]
    subject_identifier_matched: bool = False  # analyst confirmed subject == customer on an identifier beyond the name


class Alert(BaseModel):
    id: str  # ALT-2026-0101
    kind: AlertKind
    customer_id: str
    analyst_id: str
    raised_at: datetime
    closed_at: datetime
    disposition: Disposition
    second_reviewer_id: str | None = None
    narrative: str
    # sanctions
    match_score: int | None = None
    watchlist_entry_id: str | None = None
    # transaction monitoring
    rule_name: str | None = None
    rule_pattern: str | None = None
    transactions: list[Transaction] = Field(default_factory=list)
    # pep / edd
    edd_ref: str | None = None
    # adverse media
    media: list[MediaItem] = Field(default_factory=list)


class Casebook(BaseModel):
    seed: int
    generated_at: datetime
    policy_version: str
    holidays: list[date] = Field(default_factory=list)
    analysts: list[Analyst]
    customers: list[Customer]
    watchlist: list[WatchlistEntry]
    alerts: list[Alert]


# ----------------------------------------------------------------------------------------------- ground truth (evals only)


class PlantedViolation(BaseModel):
    clause_id: str  # the clause a correct reviewer cites
    also_accept: list[str] = Field(default_factory=list)  # clause ids that count as the same finding
    kind: Literal["hard", "soft"]  # hard = a field-level rule a coded check can see; soft = needs the narrative read
    note: str


class GroundTruth(BaseModel):
    alert_id: str
    scenario: str
    violations: list[PlantedViolation] = Field(default_factory=list)
    traps: list[str] = Field(default_factory=list)  # clauses that look breached but are not, by an exception
    note: str = ""


# ----------------------------------------------------------------------------------------------- what the reviewer writes

Severity = Literal["low", "medium", "high"]


class ChallengeDraft(BaseModel):
    """One challenge, as the model submits it. Binding (bind.py) decides whether it stands."""

    clause_id: str = Field(description="Clause identifier exactly as written in the policy, e.g. SAN-4.1")
    clause_quote: str = Field(description="Verbatim words copied from that clause (8-40 words), unchanged")
    finding: str = Field(description="One or two sentences: what the disposition did or omitted, against that clause")
    severity: Severity
    evidence: list[str] = Field(default_factory=list, description="Where the facts came from: 'alert.narrative', 'customer.dob', 'watchlist.dob', 'transactions', 'analysts', 'policy'")


class VerdictDraft(BaseModel):
    """The second-line verdict on one disposition."""

    agrees_with_disposition: bool
    recommended_disposition: Disposition | None = Field(default=None, description="Only when you disagree")
    challenges: list[ChallengeDraft] = Field(default_factory=list)
    observations: list[str] = Field(default_factory=list, description="Remarks that are not tied to a clause")
    confidence: Literal["high", "medium", "low"]
    summary: str = Field(description="One sentence a QA lead can read in the queue")


class Challenge(ChallengeDraft):
    id: str  # CH1
    status: Literal["bound", "unbound"] = "bound"
    bind_note: str | None = None
    clause_title: str | None = None
    qa_decision: Literal["upheld", "amended", "dismissed"] | None = None
    qa_reason: str | None = None


class Verdict(BaseModel):
    agrees_with_disposition: bool
    recommended_disposition: Disposition | None = None
    challenges: list[Challenge] = Field(default_factory=list)
    observations: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"]
    summary: str


class ToolCall(BaseModel):
    seq: int
    name: str
    args: dict
    ok: bool
    result_preview: str
    ms: int


class Review(BaseModel):
    alert_id: str
    verdict: Verdict | None = None
    trace: list[ToolCall] = Field(default_factory=list)
    provider: str
    model: str
    rounds: int = 0  # model turns
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    forced_submit: bool = False
    tool_protocol: Literal["native", "prompt", "none"] = "native"
    oracle: bool = False  # gold clauses were injected (evals ablation)
    error: str | None = None
    finished_at: datetime | None = None


# ----------------------------------------------------------------------------------------------- a QA run

RunStatus = Literal["sampling", "reviewing", "aggregating", "awaiting_qa", "signed", "error"]


class SampleEntry(BaseModel):
    alert_id: str
    reason: str  # "match score 93 (QA-1.1)" | "random 10% stratum A02 (QA-1.1)"


class Aggregate(BaseModel):
    reviewed: int = 0
    disagreed: int = 0
    challenges_bound: int = 0
    challenges_unbound: int = 0
    severity_counts: dict[str, int] = Field(default_factory=dict)
    clause_citations: dict[str, int] = Field(default_factory=dict)  # clause id -> times cited (bound)
    uncited_clauses: list[str] = Field(default_factory=list)  # policy never exercised by this sample
    by_analyst: dict[str, dict] = Field(default_factory=dict)  # analyst id -> {reviewed, challenged, rate}
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms_total: int = 0
    tool_calls: int = 0
    forced_submits: int = 0
    errors: int = 0


class Event(BaseModel):
    at: datetime
    message: str


class Run(BaseModel):
    id: str
    created_at: datetime
    status: RunStatus
    provider: str
    model: str
    mode: Literal["policy", "all", "pick"] = "policy"
    sample: list[SampleEntry] = Field(default_factory=list)
    reviews: dict[str, Review] = Field(default_factory=dict)
    aggregate: Aggregate | None = None
    qa_lead: str | None = None
    signed_at: datetime | None = None
    error: str | None = None
    events: list[Event] = Field(default_factory=list)
    report_md: str | None = None


class QADecision(BaseModel):
    alert_id: str
    challenge_id: str
    decision: Literal["upheld", "amended", "dismissed"]
    reason: str = ""
    amended_finding: str | None = None
