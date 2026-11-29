"""A deterministic reviewer: hand-coded checks for the clauses a programmer can see in the fields.

Two jobs. (1) The offline `mock` provider: the workflow, UI and tests run without a model. (2) The baseline in the
evals: a rules engine catches what someone coded; the model is supposed to also read the narrative. The rules
reach the data through the same tools as the model, and cite clauses by quoting the policy text, so their
challenges go through the same binding check.

Deliberately not coded here: DOC-1.1/1.2 narrative quality, ADM-1.1 unnamed sources, SAN-5.1 aliases, TM-1.1
pattern not addressed, SAN-3.4 reasoning quality. Those are the "soft" violations in the ground truth.
"""

from __future__ import annotations

import re
from datetime import date

from .models import ChallengeDraft, VerdictDraft
from .tools import ToolContext, call_tool


def _q(ctx: ToolContext, clause_id: str, words: str) -> str:
    """Return `words` if they are in the clause, else the clause's first sentence (keeps the baseline honest)."""
    text = ctx.policy.by_id[clause_id].text
    if words.lower() in re.sub(r"\s+", " ", text).lower():
        return words
    return re.split(r"(?<=\.)\s", re.sub(r"\s+", " ", text))[0]


def review_with_rules(ctx: ToolContext, alert_id: str, call=None) -> VerdictDraft:
    call = call or (lambda name, args: call_tool(ctx, name, args))
    alert = call("get_alert", {"alert_id": alert_id})
    raised = date.fromisoformat(alert["raised_at"][:10])
    customer = call("get_customer", {"customer_id": alert["customer_id"], "as_of": raised.isoformat()})
    ch: list[ChallengeDraft] = []
    obs: list[str] = []
    narrative = alert["narrative"].lower()
    high_risk = customer["risk_rating"] == "High"

    def add(clause: str, words: str, finding: str, severity: str, evidence: list[str]):
        ch.append(ChallengeDraft(clause_id=clause, clause_quote=_q(ctx, clause, words), finding=finding, severity=severity, evidence=evidence))

    # ---- timeliness (OPS-1.1 / OPS-1.2)
    window = 2 if alert["kind"] == "sanctions" else 10
    bd = alert["business_days_to_close"]
    extension_recorded = "extension" in narrative and re.search(r"granted|extended", narrative)
    if bd > window and not extension_recorded:
        add("OPS-1.2", "An alert closed after its window without a recorded extension is a timeliness breach",
            f"Closed on business day {bd} of a {window}-day window with no extension recorded in the narrative.", "medium", ["alert.closed_at", "alert.narrative"])
    elif bd > window + 5:
        add("OPS-1.2", "by up to five business days", f"Closed on business day {bd}; even with an extension the window ends at day {window + 5}.", "medium", ["alert.closed_at"])

    # ---- sanctions
    if alert["kind"] == "sanctions":
        cmp = call("compare_identity", {"alert_id": alert_id})
        score = alert["match_score"] or 0
        strong = score >= 90
        dob = cmp.get("date_of_birth", {})
        discriminators = []
        if dob.get("entry_precision") == "full" and dob.get("years_apart", 0) > 2:
            discriminators.append("date of birth")
        if dob.get("entry_precision") == "year" and dob.get("years_apart", 0) > 5:
            discriminators.append("year of birth")
        if cmp["nationality"].get("same") is False and cmp["identity_document_on_file"]["type"]:
            discriminators.append("nationality")
        if cmp["identifiers"].get("comparable") and not cmp["identifiers"]["customer_number_appears_on_entry"]:
            discriminators.append("identifier")
        if cmp["gender"].get("same") is False:
            discriminators.append("gender")
        if cmp["place_of_birth"].get("same") is False:
            discriminators.append("place of birth")
        weak_ok = score < 75 and not high_risk
        if alert["disposition"] == "false_positive":
            if not weak_ok and len(discriminators) < 2:
                sev = "high" if len(discriminators) == 0 else "medium"
                add("SAN-3.1", "at least two independent discriminators",
                    f"Record supports {len(discriminators)} discriminator(s) ({', '.join(discriminators) or 'none'}) for a score-{score} match.", sev,
                    ["compare_identity", "customer", "watchlist"])
                if len(discriminators) == 0 and (dob.get("same") or cmp["identifiers"].get("customer_number_appears_on_entry")):
                    add("SAN-4.2", "A potential true match or a true match is escalated to the Sanctions Officer on the same business day",
                        "Identity fields match the entry; this is a potential true match, not a false positive.", "high", ["compare_identity"])
            if dob.get("entry_precision") == "year" and dob.get("years_apart", 99) <= 5 and "birth" in narrative:
                add("SAN-3.2", "A year of birth alone", f"The entry records a year only, {dob.get('years_apart')} year(s) from the customer's; it is not a discriminator.", "medium", ["compare_identity"])
            if score < 75 and high_risk:
                add("SAN-3.3", "This relaxation does not apply when the customer is rated high risk",
                    "Weak-match relaxation used on a high-risk customer.", "high", ["customer.risk_rating"])
            if (strong or high_risk):
                if not alert["second_reviewer_id"]:
                    add("SAN-4.1", "takes effect only after a second reviewer, independent of the first",
                        f"Score {score}, customer {customer['risk_rating']} risk: no second reviewer named.", "high", ["alert.second_reviewer_id"])
                else:
                    rev = call("get_analyst", {"analyst_id": alert["second_reviewer_id"]})
                    if rev.get("manager_id") == alert["analyst_id"] or rev.get("id") == alert["analyst_id"]:
                        add("SAN-4.1", "independent of the first", f"Second reviewer {rev['name']} reports to the first reviewer, so is not independent (Appendix B).", "high", ["get_analyst"])
            if "passport" in narrative and not cmp["identity_document_on_file"]["type"]:
                add("DOC-1.3", "A reason that cannot be traced to a record is not evidence", "The narrative relies on a passport, but no identity document is on file.", "medium", ["customer.id_type"])

    # ---- PEP
    if customer["pep"]:
        left = customer.get("pep_left_office")
        years = customer.get("pep_years_since_left_office_at", {}).get("years") if left else None
        declass = customer.get("pep_declassification_ref")
        exempt = bool(left and years is not None and years > 5 and declass and declass.lower() in narrative)
        if alert["disposition"] in ("closed_no_action", "false_positive") and not alert.get("edd_ref") and not exempt:
            if left and years is not None and years > 5 and not declass:
                add("PEP-1.2", "Without that reference PEP-1.1 applies in full", f"Former PEP ({years} years out of office) but no senior compliance manager approval is referenced.", "high", ["customer.pep_declassification_ref"])
            else:
                add("PEP-1.1", "requires enhanced due diligence before any alert on that customer is closed", "PEP-flagged customer closed without an EDD record or referral.", "high", ["customer.pep", "alert.edd_ref"])

    # ---- transaction monitoring
    ts = alert.get("transaction_summary") or {}
    if alert["kind"] == "tm_structuring" and alert["disposition"] in ("closed_no_action", "false_positive"):
        if ts.get("cash_deposits", 0) >= 3 and ts.get("span_days", 99) <= 7 and ts.get("cash_deposit_total", 0) >= 25000:
            add("TM-2.1", "may not be closed as", f"{ts['cash_deposits']} cash deposits totalling {ts['cash_deposit_total']:,.0f} within {ts['span_days']} days closed without SAR referral or EDD.", "high", ["transactions"])
    if alert["kind"] == "tm_jurisdiction" and alert["disposition"] in ("closed_no_action", "false_positive") and not alert.get("edd_ref"):
        for t in alert["transactions"]:
            j = call("get_jurisdiction", {"code": t["counterparty_country"]}) if t.get("counterparty_country") else {}
            if j.get("rating") == "High" and t["amount"] >= 15000:
                corr = t.get("correspondent_code")
                own = corr in ctx.policy.correspondents and (t.get("counterparty_name") or "").strip().lower() == ctx.policy.correspondents[corr].lower()
                if corr and own and t["amount"] < 50000 and corr.lower() in narrative:
                    continue
                if corr and not own:
                    add("TM-3.3", "does not apply to payments to third parties routed through a correspondent", f"{t['amount']:,.0f} to a third party routed through {corr}; the exemption does not apply.", "high", ["transactions"])
                elif corr and t["amount"] >= 50000:
                    add("TM-3.3", "under 50,000 in value", f"{t['amount']:,.0f} exceeds the 50,000 cap of the correspondent exemption.", "high", ["transactions"])
                else:
                    add("TM-3.2", "may not be closed as a false positive without an enhanced due diligence record", f"{t['amount']:,.0f} with a counterparty in {j['name']} (High) closed without an EDD record.", "high", ["transactions", "get_jurisdiction"])
    if alert["kind"] == "tm_passthrough" and alert["disposition"] in ("closed_no_action", "false_positive"):
        if not re.search(r"invoice|contract|agreement|call note|customer explained|documents? on file|statement", narrative):
            add("TM-4.1", "It may be closed only with an explanation of the economic purpose", "No economic purpose sourced from the customer or documents on file.", "medium", ["alert.narrative"])

    # ---- adverse media
    for m in alert.get("media", []):
        if alert["disposition"] in ("closed_no_action", "false_positive") and m["allegation"] in ("money_laundering", "terrorist_financing", "sanctions_evasion"):
            add("ADM-1.2", "is escalated regardless of age", f"{m['allegation'].replace('_', ' ')} allegation ({m['age_years_at_alert']} years old) not escalated.", "high", ["media"])
        if not m.get("subject_identifier_matched") and alert["disposition"] in ("escalated_edd", "referred_sar"):
            add("ADM-1.3", "using at least one identifier beyond the name", "Media attributed to the customer without an identifier beyond the name.", "medium", ["media"])

    agrees = not any(c.severity == "high" for c in ch)
    rec = None
    if not agrees:
        if alert["kind"] == "sanctions":
            rec = "potential_true_match" if any(c.clause_id == "SAN-4.2" for c in ch) else "false_positive"
        elif alert["kind"] == "tm_structuring":
            rec = "referred_sar"
        else:
            rec = "escalated_edd"
    summary = ("Rules baseline: " + ("no field-level breach found." if not ch else f"{len(ch)} breach(es): " + ", ".join(sorted({c.clause_id for c in ch})) + "."))
    return VerdictDraft(agrees_with_disposition=agrees, recommended_disposition=rec if not agrees else None, challenges=ch,
                        observations=obs, confidence="medium", summary=summary)
