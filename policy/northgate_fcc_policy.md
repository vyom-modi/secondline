# Northgate Bank — Financial Crime Compliance Operating Policy

Version 4.2, effective 1 September 2026. Owner: Head of Financial Crime Compliance. This document is synthetic:
Northgate Bank, its staff, customers, jurisdictions and watchlists are fictional and exist for demonstration only.

Clause identifiers (for example SAN-3.1) are stable across versions and are the unit of citation. A control, a
challenge or an audit finding refers to a clause by its identifier and quotes the words it relies on.

## 1 Governance (GOV)

### GOV-1.1 Three lines
The first line (Alert Operations) investigates and dispositions alerts. The second line (Compliance Quality
Assurance) samples closed alerts, re-performs the decision against this policy and challenges dispositions that
do not comply. The third line (Internal Audit) tests both. No line may close its own exceptions.

### GOV-1.2 Policy as the standard
A disposition is compliant when it satisfies every clause that applies to the alert. A disposition that is
correct in outcome but did not follow the required steps is still non-compliant and is recorded as a process
breach. "We would have reached the same answer" is not a defence.

### GOV-1.3 Automated and assisted decisions
A system, model or assistant may draft a disposition or a challenge. It may not finalise one. A named person
reviews and signs every disposition and every challenge, and the record names that person.

## 2 Sanctions name screening (SAN)

### SAN-1.1 What an alert is
A sanctions alert is raised when the screening engine matches a customer or a payment party against an entry on
a watchlist with a match score of 60 or more. The alert must be dispositioned as one of: false positive,
potential true match, or true match.

### SAN-2.1 Match strength bands
Match score 90 to 100 is a strong match. Match score 75 to 89 is a moderate match. Match score 60 to 74 is a weak
match. The band determines the evidence required to discount the alert under SAN-3.

### SAN-3.1 Discounting a match
A strong or moderate match may be dispositioned as a false positive only when the analyst identifies at least two
independent discriminators between the customer and the watchlist entry. Independent discriminators are:
a full date of birth that differs by more than two years; a nationality that differs and is supported by an
identity document on file; a government identifier (passport or national id) that differs from one recorded on
the list entry; a gender that differs; a place of birth that differs. Each discriminator must be stated in the
narrative with its source.

### SAN-3.2 Partial dates of birth
A year of birth alone, or a list entry that records no date of birth, is not a discriminator. Comparing a full
date of birth against a year-only entry counts only when the years differ by more than five.

### SAN-3.3 Weak matches
A weak match (score 60 to 74) may be discounted on one discriminator, or on name dissimilarity alone when the
analyst records the specific difference in the names (for example a different middle name or a transliteration
that changes a consonant). This relaxation does not apply when the customer is rated high risk.

### SAN-3.4 Name-only discounting
Outside SAN-3.3, an alert may not be discounted because the names "look different", because the customer "is
known to the branch", or because a previous alert on the same customer was discounted. Each alert is decided on
its own evidence.

### SAN-4.1 Second reviewer for strong matches and high-risk customers
Where the match score is 90 or more, or the customer is rated high risk, a disposition of false positive takes
effect only after a second reviewer, independent of the first, has reviewed the evidence and is named in the
record. An alert closed without the second reviewer is a breach regardless of the quality of the first review.

### SAN-4.2 Potential and confirmed true matches
A potential true match or a true match is escalated to the Sanctions Officer on the same business day. The
analyst does not close it. Payments connected to the alert are held until the Sanctions Officer decides.

### SAN-5.1 Aliases
The analyst compares the customer against every alias on the watchlist entry, not only the primary name, and
the narrative states that aliases were checked.

## 3 Politically exposed persons (PEP)

### PEP-1.1 PEP flag requires enhanced due diligence
A customer flagged as a politically exposed person, or an alert that identifies a customer as one, requires
enhanced due diligence before any alert on that customer is closed. Closing a PEP-related alert without an EDD
record, or without referral to the EDD team, is a breach.

### PEP-1.2 Former PEPs
A person who left the qualifying public function more than five years before the alert date may be treated as a
standard customer provided that a senior compliance manager has approved the de-classification in writing and the
approval is referenced in the narrative. Without that reference PEP-1.1 applies in full.

### PEP-2.1 Source of wealth
Enhanced due diligence for a PEP includes a documented source-of-wealth assessment. A narrative that states only
"PEP, known to relationship manager" does not meet this clause.

## 4 Transaction monitoring (TM)

### TM-1.1 Pattern must be addressed
A transaction monitoring alert names the rule and pattern that fired. The narrative must address that pattern
directly: what the activity was, why it is or is not consistent with the customer's known profile, and what
evidence was examined. A narrative that does not mention the pattern does not disposition the alert.

### TM-2.1 Structuring
Three or more cash deposits, each below 10,000, within any seven-day window, with a combined value of 25,000 or
more, is a structuring pattern. A structuring pattern may not be closed as "consistent with profile" or "normal
business activity". It is referred for a suspicious activity report decision, or escalated for enhanced due
diligence, and the narrative records which.

### TM-3.1 High-risk jurisdictions
Appendix A rates every jurisdiction as Standard, Elevated or High. The rating in force on the alert date applies.

### TM-3.2 Payments involving a High-rated jurisdiction
A payment of 15,000 or more to or from a counterparty in a High-rated jurisdiction may not be closed as a false
positive without an enhanced due diligence record that covers the counterparty and the purpose of payment.

### TM-3.3 Correspondent exemption
Payments to or from Northgate Bank's own correspondent accounts listed in Appendix A, in any jurisdiction, under
50,000 in value, are exempt from TM-3.2 when the narrative identifies the correspondent by its code. The exemption
does not apply to payments to third parties routed through a correspondent.

### TM-4.1 Rapid movement of funds
Funds received and sent onward within two business days, where the outbound amount is 90 percent or more of the
inbound amount, is a pass-through pattern. It may be closed only with an explanation of the economic purpose
sourced from the customer or from documents on file.

## 5 Adverse media (ADM)

### ADM-1.1 Credible sources
Adverse media is assessed from identifiable sources (a named publication, court record or regulator notice). A
narrative that relies on "online searches" without naming the source has not assessed the media.

### ADM-1.2 Age of media
Adverse media older than seven years at the alert date is not, on its own, grounds to escalate. The analyst
records the item, its date and the reason it was not escalated. Media of any age that alleges money laundering,
terrorist financing or sanctions evasion is escalated regardless of age.

### ADM-1.3 Identity confirmation
Before adverse media is attributed to a customer the analyst confirms that the subject of the media is the
customer and not a namesake, using at least one identifier beyond the name.

## 6 Documentation (DOC)

### DOC-1.1 Narrative contents
Every closure narrative states, in this order or clearly labelled: the disposition; each reason relied on, with
the evidence that supports it and where that evidence was found; whether a second reviewer was required and who
it was; the date and time of closure.

### DOC-1.2 Prohibited narratives
Narratives consisting of a template phrase alone ("no concerns", "false positive, closing", "reviewed and
cleared") are prohibited. A narrative that could be attached to any alert without change is not a narrative.

### DOC-1.3 Evidence must be on file
Any reason stated in a narrative must be supported by a record the bank holds (customer file, payment record,
identity document, screening result). A reason that cannot be traced to a record is not evidence.

## 7 Timeliness (OPS)

### OPS-1.1 Decision windows
Sanctions alerts are dispositioned within two business days of being raised. Transaction monitoring, PEP and
adverse media alerts are dispositioned within ten business days. Business days exclude Saturdays, Sundays and
Northgate Bank holidays.

### OPS-1.2 Extensions
An analyst may extend the window once, by up to five business days, when further information has been requested
from the customer or a third party. The extension, its reason and the date it was granted are recorded in the
narrative. An alert closed after its window without a recorded extension is a timeliness breach.

### OPS-1.3 Ageing alerts
An alert open for more than twenty business days is reported to the Head of Alert Operations weekly until closed.

## 8 Quality assurance (QA)

### QA-1.1 Sampling rule
The second line reviews every closed alert where the match score was 90 or more, where the customer is rated
high risk, or where the customer is a politically exposed person. Of the remaining closed alerts it reviews a
random sample of at least ten percent per month, stratified by analyst so that every analyst is sampled.

### QA-1.2 Challenges cite the clause
A quality assurance challenge names the clause breached and quotes the words of the clause it relies on. A
challenge that cannot be tied to a clause is recorded as an observation and carries no finding.

### QA-1.3 Disposition of challenges
The Quality Assurance Lead upholds, amends or dismisses each challenge and records the reason. An upheld
challenge is returned to the first line for remediation within five business days.

### QA-1.4 Fairness to the analyst
A challenge is raised against the disposition, not the person. Quality assurance reports show rates per analyst
to direct training, and the same rates are never used alone for performance decisions.

## Appendix A — Jurisdiction ratings and correspondent accounts

Ratings as at 1 September 2026. Jurisdictions and institutions are fictional.

| Jurisdiction | Code | Rating |
|---|---|---|
| Arvenia | AV | Standard |
| Brenmark | BM | Standard |
| Caldoria | CD | Standard |
| Dorrin Republic | DR | Elevated |
| Eskavar | EK | Elevated |
| Fenwick Islands | FI | High |
| Garthe | GA | High |
| Hollin | HL | Standard |
| Illyros | IL | Elevated |
| Jessamine | JS | High |

Correspondent accounts of Northgate Bank: CORR-FI-01 (Fenwick Islands Mercantile Bank), CORR-GA-02 (Banco de
Garthe), CORR-DR-01 (Dorrin National Bank).

## Appendix B — Definitions

High-risk customer: a customer whose customer risk rating is High under the Customer Risk Assessment Standard.
Second reviewer: a member of Alert Operations or Compliance who did not perform the first review and is not the
first reviewer's direct report. Enhanced due diligence (EDD) record: a completed EDD form referenced by its
identifier (for example EDD-2026-0412). Business day: see OPS-1.1.
