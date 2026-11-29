"""Policy binding: a challenge stands only if its clause exists and its quote is verbatim from that clause (QA-1.2).

Same idea as the transcript anchor in ClearBrief: the model's citation is a claim, and the system checks it.
A challenge that fails is kept, marked `unbound`, and shown as an observation; it never counts as a finding.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from .config import settings
from .models import Challenge, ChallengeDraft, Verdict, VerdictDraft
from .policy import Policy

_WS = re.compile(r"\s+")


def _norm(s: str) -> str:
    s = s.replace("’", "'").replace("“", '"').replace("”", '"')
    return _WS.sub(" ", s).strip().lower()


def bind_challenge(policy: Policy, draft: ChallengeDraft, n: int) -> Challenge:
    cid = draft.clause_id.strip().upper()
    clause = policy.by_id.get(cid)
    ch = Challenge(**draft.model_dump(), id=f"CH{n}")
    ch.clause_id = cid
    if clause is None:
        ch.status, ch.bind_note = "unbound", f"no clause {cid} in the policy"
        return ch
    ch.clause_title = clause.title
    quote = _norm(draft.clause_quote)
    if len(quote.split()) < 4:
        ch.status, ch.bind_note = "unbound", "quote too short to identify the words relied on"
        return ch
    body = _norm(clause.text)
    score = 100.0 if quote in body else fuzz.partial_ratio(quote, body)
    if score < settings.quote_threshold:
        # was the quote lifted from another clause? say so, it is the most common failure
        best = max(((c.id, fuzz.partial_ratio(quote, _norm(c.text))) for c in policy.clauses), key=lambda x: x[1])
        hint = f"; the words match {best[0]} ({best[1]:.0f})" if best[1] >= settings.quote_threshold and best[0] != cid else ""
        ch.status, ch.bind_note = "unbound", f"quote is not in {cid} (match {score:.0f}){hint}"
        return ch
    ch.status = "bound"
    if score < 100:
        ch.bind_note = f"near-verbatim ({score:.0f})"
    return ch


def bind_verdict(policy: Policy, draft: VerdictDraft) -> Verdict:
    challenges = [bind_challenge(policy, c, i + 1) for i, c in enumerate(draft.challenges)]
    return Verdict(
        agrees_with_disposition=draft.agrees_with_disposition,
        recommended_disposition=draft.recommended_disposition,
        challenges=challenges,
        observations=list(draft.observations),
        confidence=draft.confidence,
        summary=draft.summary,
    )
