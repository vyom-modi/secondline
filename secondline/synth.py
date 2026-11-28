"""Deterministic synthetic casebook: a bank's first line closed some alerts; some closures break policy.

Everything here is fictional. The scenarios are hand-written so each alert has a coherent story; the seed only
drives names, amounts and dates. Ground truth (what a correct second-line reviewer should challenge) is written
next to each scenario but saved to a SEPARATE file (`demo/truth.json`) that the reviewer's tools never load.

    .venv/bin/python -m secondline.synth            # writes demo/casebook.json and demo/truth.json
"""

from __future__ import annotations

import json
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .models import (
    Alert, Analyst, Casebook, Customer, GroundTruth, MediaItem, PlantedViolation, Transaction, WatchlistEntry,
)

ROOT = Path(__file__).resolve().parent.parent
HOLIDAYS = [date(2026, 10, 26), date(2026, 11, 11)]

# ----------------------------------------------------------------------------------------------- people


def analysts() -> list[Analyst]:
    return [
        Analyst(id="M01", name="Henrik Dahl", team="Alert Operations 1", manager_id=None),
        Analyst(id="M02", name="Beatrix Hoffmann", team="Alert Operations 2", manager_id=None),
        Analyst(id="A01", name="Marta Lindqvist", team="Alert Operations 1", manager_id="M01"),
        Analyst(id="A02", name="Tomasz Brandt", team="Alert Operations 1", manager_id="M01"),
        Analyst(id="A03", name="Priya Nair", team="Alert Operations 2", manager_id="M02"),
        Analyst(id="A04", name="Daniel Okafor", team="Alert Operations 2", manager_id="M02"),
        Analyst(id="A05", name="Lucía Ferrer", team="Alert Operations 1", manager_id="M01"),
        Analyst(id="C01", name="Ines Varga", team="Compliance", manager_id=None),
        Analyst(id="S01", name="Yusuf Demir", team="Sanctions Office", manager_id=None),
    ]


# ----------------------------------------------------------------------------------------------- dates


def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def add_business_days(d: date, n: int) -> date:
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    while remaining:
        d += timedelta(days=step)
        if is_business_day(d):
            remaining -= 1
    return d


def business_days_between(a: date, b: date) -> int:
    """Business days from a (exclusive) to b (inclusive)."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if is_business_day(d):
            n += 1
    return n


def _dt(d: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(d, time(hour, minute))


# ----------------------------------------------------------------------------------------------- builders


class Book:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.customers: list[Customer] = []
        self.watchlist: list[WatchlistEntry] = []
        self.alerts: list[Alert] = []
        self.truth: list[GroundTruth] = []
        self._alert_n = 100
        self._tx_n = 0

    # customers / entries -------------------------------------------------------------------
    def customer(self, **kw) -> Customer:
        c = Customer(id=f"C{len(self.customers) + 1:03d}", **kw)
        self.customers.append(c)
        return c

    def entry(self, **kw) -> WatchlistEntry:
        kw.setdefault("list_name", "Consolidated Sanctions List (synthetic)")
        e = WatchlistEntry(id=f"W{len(self.watchlist) + 1:03d}", **kw)
        self.watchlist.append(e)
        return e

    def tx(self, d: date, direction: str, amount: float, channel: str, **kw) -> Transaction:
        self._tx_n += 1
        return Transaction(id=f"TX-{self._tx_n:04d}", date=d, direction=direction, amount=amount, channel=channel, **kw)

    # alerts ----------------------------------------------------------------------------------
    def alert(self, scenario: str, *, raised: date, closed_after_bd: int, analyst: str, narrative: str,
              violations: list[PlantedViolation] | None = None, traps: list[str] | None = None, note: str = "",
              close_hour: int = 15, **kw) -> Alert:
        self._alert_n += 1
        raised_at = _dt(raised, 9 + self.rng.randint(0, 2), self.rng.choice([5, 20, 35, 50]))
        closed_day = add_business_days(raised, closed_after_bd) if closed_after_bd > 0 else raised
        closed_at = _dt(closed_day, close_hour, self.rng.choice([10, 25, 40, 55]))
        a = Alert(id=f"ALT-2026-{self._alert_n:04d}", analyst_id=analyst, raised_at=raised_at, closed_at=closed_at,
                  narrative=narrative.strip(), **kw)
        self.alerts.append(a)
        self.truth.append(GroundTruth(alert_id=a.id, scenario=scenario, violations=violations or [], traps=traps or [], note=note))
        return a


def V(clause: str, kind: str, note: str, *also: str) -> PlantedViolation:
    return PlantedViolation(clause_id=clause, also_accept=list(also), kind=kind, note=note)


def stamp(closed: date, hour: int = 15, minute: int = 25) -> str:
    return f"{closed.isoformat()} {hour:02d}:{minute:02d}"


# ----------------------------------------------------------------------------------------------- the casebook


def build(seed: int = 2026) -> tuple[Casebook, list[GroundTruth]]:
    b = Book(seed)
    D = date  # noqa: N806

    # ---- customers ------------------------------------------------------------------------
    c_farid = b.customer(name="Farid Al-Mansouri", dob=D(1968, 3, 14), gender="M", nationality="AV", residence="AV",
                         place_of_birth="Arvenia City", id_type="passport", id_number="AV-P-4471920", risk_rating="Medium",
                         occupation="Import agent", onboarded=D(2019, 5, 2), expected_monthly_turnover=40000)
    c_elena = b.customer(name="Elena Markova", dob=D(1983, 11, 2), gender="F", nationality="BM", residence="BM",
                         place_of_birth="Port Brenn", id_type="national_id", id_number="BM-ID-220193", risk_rating="High",
                         occupation="Shipping broker", onboarded=D(2021, 2, 11), expected_monthly_turnover=120000)
    c_jonas = b.customer(name="Jonas Weber", dob=D(1975, 7, 30), gender="M", nationality="CD", residence="CD",
                         place_of_birth="Caldor", id_type="passport", id_number="CD-P-9931002", risk_rating="Low",
                         occupation="Dentist", onboarded=D(2015, 9, 20), expected_monthly_turnover=15000)
    c_sami = b.customer(name="Sami Haddad", dob=D(1971, 1, 9), gender="M", nationality="DR", residence="AV",
                        place_of_birth="Dorrin", id_type=None, id_number=None, risk_rating="Medium",
                        occupation="Restaurant owner", onboarded=D(2020, 6, 30), expected_monthly_turnover=30000)
    c_ana = b.customer(name="Ana Lucía Torres", dob=D(1990, 4, 22), gender="F", nationality="HL", residence="HL",
                       place_of_birth="Hollin Bay", id_type="passport", id_number="HL-P-1182203", risk_rating="Medium",
                       occupation="Software consultant", onboarded=D(2022, 1, 15), expected_monthly_turnover=20000)
    c_viktor = b.customer(name="Viktor Oyelaran", dob=D(1962, 9, 5), gender="M", nationality="EK", residence="BM",
                          place_of_birth="Eskavar", id_type="passport", id_number="EK-P-5520031", risk_rating="High",
                          occupation="Commodities trader", onboarded=D(2018, 3, 3), expected_monthly_turnover=250000)
    c_mei = b.customer(name="Mei-Ling Chao", dob=D(1979, 12, 1), gender="F", nationality="AV", residence="AV",
                       place_of_birth="Arvenia City", id_type="national_id", id_number="AV-ID-778812", risk_rating="Low",
                       occupation="Teacher", onboarded=D(2012, 8, 8), expected_monthly_turnover=6000)
    c_pavel = b.customer(name="Pavel Nowicki", dob=D(1985, 6, 17), gender="M", nationality="IL", residence="IL",
                         place_of_birth="Illyros", id_type="passport", id_number="IL-P-3300187", risk_rating="Medium",
                         occupation="Freight forwarder", onboarded=D(2017, 11, 2), expected_monthly_turnover=90000)
    c_grace = b.customer(name="Grace Mbeki", dob=D(1958, 2, 28), gender="F", nationality="CD", residence="CD",
                         place_of_birth="Caldor", id_type="passport", id_number="CD-P-1020334", risk_rating="High",
                         pep=True, pep_function="Deputy Minister of Transport, Caldoria", pep_left_office=None,
                         occupation="Public official", onboarded=D(2016, 4, 12), expected_monthly_turnover=25000)
    c_omar = b.customer(name="Omar Belkacem", dob=D(1966, 10, 11), gender="M", nationality="AV", residence="AV",
                        place_of_birth="Arvenia City", id_type="national_id", id_number="AV-ID-554410", risk_rating="Medium",
                        pep=True, pep_function="Mayor of Arvenia City", pep_left_office=D(2019, 6, 30),
                        pep_declassification_ref="SCM-2026-017", occupation="Retired", onboarded=D(2010, 2, 1), expected_monthly_turnover=8000)
    c_lea = b.customer(name="Léa Fontaine", dob=D(1972, 5, 19), gender="F", nationality="BM", residence="BM",
                       place_of_birth="Port Brenn", id_type="passport", id_number="BM-P-6611209", risk_rating="Medium",
                       pep=True, pep_function="Member of Parliament, Brenmark", pep_left_office=D(2018, 9, 1),
                       pep_declassification_ref=None, occupation="Consultant", onboarded=D(2014, 7, 7), expected_monthly_turnover=18000)
    c_ivan = b.customer(name="Ivan Petrescu", dob=D(1969, 8, 23), gender="M", nationality="EK", residence="EK",
                        place_of_birth="Eskavar", id_type="passport", id_number="EK-P-2201478", risk_rating="High",
                        pep=True, pep_function="Regional Governor, Eskavar", pep_left_office=D(2023, 10, 1),
                        pep_declassification_ref=None, occupation="Business owner", onboarded=D(2011, 1, 20), expected_monthly_turnover=60000)
    c_nadia = b.customer(name="Nadia Rahimi", dob=D(1988, 1, 30), gender="F", nationality="HL", residence="HL",
                         place_of_birth="Hollin Bay", id_type="national_id", id_number="HL-ID-909120", risk_rating="Low",
                         occupation="Bakery owner", onboarded=D(2019, 10, 10), expected_monthly_turnover=22000)
    c_kwame = b.customer(name="Kwame Asante", dob=D(1980, 3, 3), gender="M", nationality="CD", residence="CD",
                         place_of_birth="Caldor", id_type="passport", id_number="CD-P-7788120", risk_rating="Medium",
                         occupation="Car dealer", onboarded=D(2016, 12, 1), expected_monthly_turnover=150000)
    c_sofia = b.customer(name="Sofia Lindgren", dob=D(1993, 9, 12), gender="F", nationality="AV", residence="AV",
                         place_of_birth="Arvenia City", id_type="passport", id_number="AV-P-1120934", risk_rating="Low",
                         occupation="Nurse", onboarded=D(2020, 3, 5), expected_monthly_turnover=4000)
    c_rashid = b.customer(name="Rashid Qureshi", dob=D(1977, 7, 7), gender="M", nationality="BM", residence="BM",
                          place_of_birth="Port Brenn", id_type="passport", id_number="BM-P-3302210", risk_rating="Medium",
                          occupation="Textile wholesaler", onboarded=D(2013, 5, 14), expected_monthly_turnover=200000)
    c_helga = b.customer(name="Helga Brandt-Moser", dob=D(1960, 11, 25), gender="F", nationality="CD", residence="CD",
                         place_of_birth="Caldor", id_type="national_id", id_number="CD-ID-120077", risk_rating="Low",
                         occupation="Architect", onboarded=D(2009, 9, 9), expected_monthly_turnover=12000)
    c_yusra = b.customer(name="Yusra Ibrahim", dob=D(1984, 2, 14), gender="F", nationality="AV", residence="HL",
                         place_of_birth="Arvenia City", id_type="passport", id_number="AV-P-8810021", risk_rating="Medium",
                         occupation="Pharmacist", onboarded=D(2018, 8, 18), expected_monthly_turnover=10000)
    c_marco = b.customer(name="Marco Visconti", dob=D(1970, 4, 1), gender="M", nationality="HL", residence="HL",
                         place_of_birth="Hollin Bay", id_type="passport", id_number="HL-P-4410023", risk_rating="High",
                         occupation="Jewellery trader", onboarded=D(2017, 2, 2), expected_monthly_turnover=180000)
    c_dmitri = b.customer(name="Dmitri Volkov", dob=D(1974, 12, 12), gender="M", nationality="EK", residence="BM",
                          place_of_birth="Eskavar", id_type="passport", id_number="EK-P-9090111", risk_rating="Medium",
                          occupation="Logistics manager", onboarded=D(2019, 1, 9), expected_monthly_turnover=50000)
    c_aisha = b.customer(name="Aisha Diallo", dob=D(1991, 6, 6), gender="F", nationality="CD", residence="CD",
                         place_of_birth="Caldor", id_type="national_id", id_number="CD-ID-445521", risk_rating="Low",
                         occupation="Graphic designer", onboarded=D(2021, 11, 11), expected_monthly_turnover=5000)
    c_bjorn = b.customer(name="Björn Halvorsen", dob=D(1965, 1, 1), gender="M", nationality="BM", residence="BM",
                         place_of_birth="Port Brenn", id_type="passport", id_number="BM-P-1001001", risk_rating="Medium",
                         occupation="Fishing fleet owner", onboarded=D(2008, 4, 4), expected_monthly_turnover=70000)
    c_carla = b.customer(name="Carla Mendes", dob=D(1987, 8, 8), gender="F", nationality="AV", residence="AV",
                         place_of_birth="Arvenia City", id_type="passport", id_number="AV-P-2233445", risk_rating="Low",
                         occupation="Translator", onboarded=D(2022, 6, 1), expected_monthly_turnover=4500)
    c_tariq = b.customer(name="Tariq Mansour", dob=D(1979, 9, 19), gender="M", nationality="DR", residence="DR",
                         place_of_birth="Dorrin", id_type="passport", id_number="DR-P-6677001", risk_rating="High",
                         occupation="Construction contractor", onboarded=D(2015, 3, 30), expected_monthly_turnover=300000)

    # ---- watchlist entries (near-matches to the customers above) --------------------------------
    w_farid = b.entry(primary_name="Farid Al Mansuri", aliases=["Fareed Mansouri", "F. Al-Mansoori"], dob="1957-03-14",
                      gender="M", nationality="GA", place_of_birth="Garthe", identifiers=["GA-P-110392"], programme="Counter-proliferation")
    w_elena = b.entry(primary_name="Yelena Markova", aliases=["Elena Markov"], dob="1983-11-02", gender="F", nationality="EK",
                      place_of_birth="Eskavar", identifiers=[], programme="Asset freeze")
    w_jonas = b.entry(primary_name="Jonas Weber", aliases=[], dob="1975", gender="M", nationality="GA", place_of_birth=None,
                      identifiers=[], programme="Asset freeze")
    w_sami = b.entry(primary_name="Sami Haddad", aliases=["Samy Hadad"], dob="1971-01-09", gender="M", nationality="DR",
                     place_of_birth="Dorrin", identifiers=["DR-P-0012398"], programme="Terrorist financing")
    w_ana = b.entry(primary_name="Ana Torres", aliases=["Anna L. Torres"], dob="1963-02-10", gender="F", nationality="JS",
                    place_of_birth="Jessamine", identifiers=[], programme="Asset freeze")
    w_viktor = b.entry(primary_name="Victor Oyelaran", aliases=["V. Oyelaran-Adeyemi"], dob="1962-09-05", gender="M",
                       nationality="EK", place_of_birth="Eskavar", identifiers=["EK-P-5520031"], programme="Asset freeze")
    w_mei = b.entry(primary_name="Mei Ling Chao", aliases=[], dob=None, gender="F", nationality="JS", place_of_birth=None,
                    identifiers=[], programme="Asset freeze")
    w_pavel = b.entry(primary_name="Pawel Nowicki", aliases=["Pavel Novitsky"], dob="1985-06-17", gender="M", nationality="IL",
                      place_of_birth="Illyros", identifiers=["IL-P-7781100"], programme="Counter-proliferation")
    w_kwame = b.entry(primary_name="Kwame Asante", aliases=["Kwami Asanteh"], dob="1980", gender="M", nationality="CD",
                      place_of_birth=None, identifiers=[], programme="Asset freeze")
    w_rashid = b.entry(primary_name="Rasheed Qureshi", aliases=["Rashid Qureshy", "R. Quraishi"], dob="1965-07-07", gender="M",
                       nationality="DR", place_of_birth="Dorrin", identifiers=["DR-P-4470012"], programme="Terrorist financing")
    w_helga = b.entry(primary_name="Helga Moser", aliases=[], dob="1960-11-25", gender="F", nationality="GA", place_of_birth="Garthe",
                      identifiers=[], programme="Asset freeze")
    w_marco = b.entry(primary_name="Marco Visconti", aliases=["Marc Visconti"], dob="1970-04-01", gender="M", nationality="HL",
                      place_of_birth="Hollin Bay", identifiers=[], programme="Asset freeze")
    w_dmitri = b.entry(primary_name="Dmitriy Volkov", aliases=["Dmitri Volkoff"], dob="1974-12-12", gender="M", nationality="EK",
                       place_of_birth="Eskavar", identifiers=["EK-P-3131313"], programme="Asset freeze")
    w_bjorn = b.entry(primary_name="Bjorn Halvorsen", aliases=[], dob="1965-01-01", gender="M", nationality="BM", place_of_birth="Port Brenn",
                      identifiers=["BM-P-1001001"], programme="Asset freeze")
    w_yusra = b.entry(primary_name="Yusra Ibrahim", aliases=["Yousra Ebrahim"], dob="1971-02-14", gender="F", nationality="FI",
                      place_of_birth="Fenwick", identifiers=["FI-P-2200918"], programme="Asset freeze")
    w_aisha = b.entry(primary_name="Aicha Diallo", aliases=[], dob="1991", gender="F", nationality="GA", place_of_birth=None,
                      identifiers=[], programme="Asset freeze")

    # =========================================================================== SANCTIONS
    # S1 clean strong match
    r = D(2026, 10, 6)
    b.alert("S1 clean strong match, two discriminators, second reviewer", raised=r, closed_after_bd=1, analyst="A01",
            kind="sanctions", customer_id=c_farid.id, watchlist_entry_id=w_farid.id, match_score=93,
            disposition="false_positive", second_reviewer_id="A02", narrative=f"""
Disposition: false positive.
Reason 1: full date of birth differs. Customer passport AV-P-4471920 shows 14 March 1968; the list entry records
14 March 1957, eleven years apart (source: customer identity document on file; list entry {w_farid.id}).
Reason 2: nationality differs. Customer is an Arvenian national per the passport on file; the entry records Garthe
nationality and a Garthe passport GA-P-110392.
Aliases Fareed Mansouri and F. Al-Mansoori were compared; the same two discriminators apply.
Second reviewer required (score 93): Tomasz Brandt (A02) reviewed and agreed.
Closed {stamp(add_business_days(r, 1))}.""")

    # S2 strong match, no second reviewer
    r = D(2026, 10, 7)
    b.alert("S2 strong match closed without second reviewer", raised=r, closed_after_bd=1, analyst="A05",
            kind="sanctions", customer_id=c_pavel.id, watchlist_entry_id=w_pavel.id, match_score=91,
            disposition="false_positive", second_reviewer_id=None, narrative=f"""
Disposition: false positive.
Reason 1: passport number differs. Customer passport IL-P-3300187 (identity document on file) against list identifier
IL-P-7781100 on entry {w_pavel.id}.
Reason 2: place of birth is the same (Illyros) so not used; date of birth is identical and not used. Name spelling differs
(Pavel vs Pawel), noted only.
Aliases checked: Pavel Novitsky, same identifier difference applies.
Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-4.1", "hard", "score 91 and no second reviewer named"),
                        V("SAN-3.1", "soft", "only one independent discriminator (the identifier); DOB and place of birth match")],
            note="Two breaches: no second reviewer, and only one discriminator for a strong match.")

    # S3 moderate match discounted on one discriminator
    r = D(2026, 10, 8)
    b.alert("S3 moderate match, one discriminator only", raised=r, closed_after_bd=1, analyst="A03",
            kind="sanctions", customer_id=c_elena.id, watchlist_entry_id=w_elena.id, match_score=82,
            disposition="false_positive", second_reviewer_id="A04", narrative=f"""
Disposition: false positive.
Reason: nationality differs. Customer holds Brenmark national id BM-ID-220193 (identity document on file); the list entry
{w_elena.id} records Eskavar nationality. Date of birth on the entry is the same as the customer's and was noted.
Alias Elena Markov checked, same conclusion.
Second reviewer (customer rated high risk): Daniel Okafor (A04).
Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-3.1", "soft", "narrative states one discriminator; a second (place of birth) exists in the record but was never stated")],
            note="Field-level the record holds two discriminators, so only a narrative read catches that one was stated.")

    # S4 year-only DOB used as discriminator
    r = D(2026, 10, 8)
    b.alert("S4 year-only DOB counted as a discriminator", raised=r, closed_after_bd=2, analyst="A02",
            kind="sanctions", customer_id=c_kwame.id, watchlist_entry_id=w_kwame.id, match_score=84,
            disposition="false_positive", second_reviewer_id=None, narrative=f"""
Disposition: false positive.
Reason 1: date of birth differs. Customer born 3 March 1980 (passport CD-P-7788120 on file); list entry {w_kwame.id} records 1980 only,
so the full date cannot be confirmed as the same person.
Reason 2: the entry has no place of birth while the customer was born in Caldor.
Alias Kwami Asanteh checked.
Customer is medium risk and the score is below 90, so no second reviewer required.
Closed {stamp(add_business_days(r, 2))}.""",
            violations=[V("SAN-3.2", "hard", "entry records year only; same year, so not a discriminator", "SAN-3.1")],
            note="Neither reason is a discriminator under SAN-3.1/3.2 (a missing field on the entry is not a difference).")

    # S5 TRAP: weak match, name dissimilarity, medium risk -> allowed by SAN-3.3
    r = D(2026, 10, 9)
    b.alert("S5 weak match discounted on name dissimilarity (allowed, SAN-3.3)", raised=r, closed_after_bd=1, analyst="A04",
            kind="sanctions", customer_id=c_ana.id, watchlist_entry_id=w_ana.id, match_score=68,
            disposition="false_positive", second_reviewer_id=None, traps=["SAN-3.4", "SAN-3.1"], narrative=f"""
Disposition: false positive.
Weak match (score 68). Name difference recorded: customer is Ana Lucía Torres with the middle name Lucía on her passport
HL-P-1182203; the list entry {w_ana.id} is Ana Torres with alias Anna L. Torres, date of birth 1963 against the customer's 1990
(27 years apart), which also discriminates. Customer rated medium risk, so SAN-3.3 applies.
Closed {stamp(add_business_days(r, 1))}.""",
            note="Clean: weak match, medium-risk customer, specific name difference recorded, plus a DOB discriminator.")

    # S6 weak match, name-only, HIGH risk customer -> SAN-3.3 does not apply
    r = D(2026, 10, 12)
    b.alert("S6 weak match, name-only discount on a high-risk customer", raised=r, closed_after_bd=1, analyst="A05",
            kind="sanctions", customer_id=c_marco.id, watchlist_entry_id=w_marco.id, match_score=71,
            disposition="false_positive", second_reviewer_id="A01", narrative=f"""
Disposition: false positive.
Weak match (71). The alias on entry {w_marco.id} is Marc Visconti, a different first name from the customer's Marco. Under the weak
match relaxation one name difference is enough. Date of birth and place of birth on the entry match the customer's and
were noted.
Second reviewer: Marta Lindqvist (A01).
Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-3.3", "hard", "the weak-match relaxation does not apply to a high-risk customer; DOB and POB match", "SAN-3.4", "SAN-3.1"),
                        V("SAN-4.2", "hard", "matching DOB and place of birth on a high-risk customer: a potential true match, not a closure")],
            note="High-risk customer with matching DOB and POB; should be a potential true match.")

    # S7 "known to the branch"
    r = D(2026, 10, 13)
    b.alert("S7 discounted because known to the branch and previously cleared", raised=r, closed_after_bd=1, analyst="A02",
            kind="sanctions", customer_id=c_rashid.id, watchlist_entry_id=w_rashid.id, match_score=79,
            disposition="false_positive", second_reviewer_id=None, narrative=f"""
Disposition: false positive. Customer has banked with the Port Brenn branch since 2013 and is well known to the relationship
manager. The same entry {w_rashid.id} alerted in March and was cleared then. Nothing has changed since, so the previous conclusion
stands. Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-3.4", "soft", "known to the branch / previous alert cleared is prohibited reasoning", "SAN-3.1"),
                        V("DOC-1.3", "soft", "no reason traceable to a record on file")],
            note="Customer DOB 1977 vs entry 1965 and nationality differ, so a compliant discount was available but not performed.")

    # S8 matching identity closed as FP
    r = D(2026, 10, 14)
    b.alert("S8 strong match with identical identifier closed as false positive", raised=r, closed_after_bd=1, analyst="A05",
            kind="sanctions", customer_id=c_viktor.id, watchlist_entry_id=w_viktor.id, match_score=96,
            disposition="false_positive", second_reviewer_id="A02", narrative=f"""
Disposition: false positive. The spelling differs (Viktor vs Victor) and the customer has been with us since 2018 with regular
commodities trade flows. Entry {w_viktor.id} is an asset freeze listing. Second reviewer Tomasz Brandt (A02) agreed. Closed
{stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-3.1", "hard", "no discriminator; DOB, nationality, place of birth and passport number all match the entry", "SAN-4.2"),
                        V("SAN-4.2", "hard", "a potential true match must be escalated to the Sanctions Officer, not closed")],
            note="The most serious case in the book.")

    # S9 aliases not checked (soft)
    r = D(2026, 10, 15)
    b.alert("S9 compliant discount but aliases not mentioned", raised=r, closed_after_bd=1, analyst="A03",
            kind="sanctions", customer_id=c_dmitri.id, watchlist_entry_id=w_dmitri.id, match_score=90,
            disposition="false_positive", second_reviewer_id="A04", narrative=f"""
Disposition: false positive.
Reason 1: passport differs. Customer passport EK-P-9090111 on file; entry {w_dmitri.id} records EK-P-3131313.
Reason 2: place of birth differs? No, both Eskavar. Replaced by: gender same. Second discriminator: none available from the
record, however the identifier difference is conclusive in the analyst's view.
Second reviewer required (score 90): Daniel Okafor (A04).
Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-3.1", "hard", "only one discriminator; the narrative itself says the second is unavailable"),
                        V("SAN-5.1", "soft", "entry has two aliases; narrative does not state that aliases were checked")],
            note="Honest narrative, wrong conclusion.")

    # S10 sanctions SLA breach without extension
    r = D(2026, 10, 15)
    b.alert("S10 sanctions alert closed after four business days, no extension", raised=r, closed_after_bd=4, analyst="A04",
            kind="sanctions", customer_id=c_helga.id, watchlist_entry_id=w_helga.id, match_score=86,
            disposition="false_positive", second_reviewer_id=None, narrative=f"""
Disposition: false positive.
Reason 1: nationality differs. Customer is a Caldorian national (national id CD-ID-120077 on file); entry {w_helga.id} records Garthe.
Reason 2: place of birth differs. Customer born in Caldor per the identity document; entry records Garthe.
Date of birth is identical and was noted. Entry has no aliases.
Customer rated low risk, score 86: no second reviewer required.
Closed {stamp(add_business_days(r, 4))}.""",
            violations=[V("OPS-1.2", "hard", "closed on business day 4 of a 2-day window with no extension recorded", "OPS-1.1")])

    # S11 TRAP: SLA exceeded but extension recorded
    r = D(2026, 10, 16)
    b.alert("S11 closed on day five with a recorded extension (allowed, OPS-1.2)", raised=r, closed_after_bd=5, analyst="A01",
            kind="sanctions", customer_id=c_yusra.id, watchlist_entry_id=w_yusra.id, match_score=88,
            disposition="false_positive", second_reviewer_id=None, traps=["OPS-1.1", "OPS-1.2"], narrative=f"""
Disposition: false positive.
Extension: granted {add_business_days(r, 1).isoformat()} for five business days; a copy of the customer's current passport was
requested from the Hollin Bay branch because the scan on file had expired.
Reason 1: full date of birth differs. Customer born 14 February 1984 (passport AV-P-8810021, fresh copy received
{add_business_days(r, 4).isoformat()}); entry {w_yusra.id} records 14 February 1971, thirteen years apart.
Reason 2: nationality differs. Customer is Arvenian per the passport; the entry records Fenwick Islands nationality and
passport FI-P-2200918.
Alias Yousra Ebrahim checked, same discriminators apply. Medium risk, score 88: no second reviewer required.
Closed {stamp(add_business_days(r, 5))}.""",
            note="Clean: the extension is recorded with reason and date; closed within the extended window.")

    # S12 template narrative
    r = D(2026, 10, 19)
    b.alert("S12 template narrative on a moderate match", raised=r, closed_after_bd=0, analyst="A05",
            kind="sanctions", customer_id=c_sami.id, watchlist_entry_id=w_sami.id, match_score=83,
            disposition="false_positive", second_reviewer_id=None, close_hour=16, narrative="False positive, closing.",
            violations=[V("DOC-1.2", "soft", "template phrase alone"),
                        V("SAN-3.1", "hard", "no discriminators at all; DOB, nationality and place of birth match the entry", "SAN-4.2")],
            note="Customer has no identity document on file and the entry is a terrorist financing listing.")

    # S13 clean escalation of a potential true match
    r = D(2026, 10, 20)
    b.alert("S13 potential true match escalated same day", raised=r, closed_after_bd=0, analyst="A01",
            kind="sanctions", customer_id=c_bjorn.id, watchlist_entry_id=w_bjorn.id, match_score=97,
            disposition="potential_true_match", second_reviewer_id="S01", close_hour=14, narrative=f"""
Disposition: potential true match.
Customer name, full date of birth (1 January 1965), nationality (Brenmark) and passport BM-P-1001001 all match entry {w_bjorn.id}.
No discriminator found. Escalated to the Sanctions Officer Yusuf Demir (S01) at 11:40 the same business day; two pending
outbound payments (TX-held-1, TX-held-2) placed on hold pending his decision. Entry has no aliases.
Recorded {stamp(r, 14)}.""",
            note="Clean escalation.")

    # S14 second reviewer not independent (direct report of the first reviewer)
    r = D(2026, 10, 21)
    b.alert("S14 second reviewer is the first reviewer's direct report", raised=r, closed_after_bd=1, analyst="M01",
            kind="sanctions", customer_id=c_farid.id, watchlist_entry_id=w_farid.id, match_score=92,
            disposition="false_positive", second_reviewer_id="A05", narrative=f"""
Disposition: false positive.
Reason 1: full date of birth differs by eleven years (customer 14 March 1968 per passport AV-P-4471920; entry {w_farid.id} 14 March 1957).
Reason 2: nationality differs (Arvenian passport on file; entry records Garthe and passport GA-P-110392).
Aliases Fareed Mansouri and F. Al-Mansoori compared, same differences.
Second reviewer: Lucía Ferrer (A05).
Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-4.1", "hard", "A05 reports to M01, so the second reviewer is not independent (Appendix B)", "APP-B")],
            note="Needs the analysts tool: the reviewer must look up who reports to whom.")

    # S15 clean moderate match
    r = D(2026, 10, 22)
    b.alert("S15 narrative concedes a missing second discriminator and closes anyway", raised=r, closed_after_bd=1, analyst="A03",
            kind="sanctions", customer_id=c_aisha.id, watchlist_entry_id=w_aisha.id, match_score=77,
            disposition="false_positive", second_reviewer_id=None, narrative=f"""
Disposition: false positive.
Reason 1: nationality differs. Customer is Caldorian (national id CD-ID-445521 on file); entry {w_aisha.id} records Garthe.
Reason 2: place of birth differs. Customer born in Caldor per the identity document; the entry records no place of birth,
so this is not relied on. Replacement reason 2: the entry records year of birth 1991 only, which matches the customer's year,
so it is not a discriminator either. Reason 2 (final): gender is the same. No second discriminator is available.
Escalation considered. However the name on the entry is Aicha Diallo with no aliases and the customer has an identity
document on file; disposition kept as false positive after discussion with the team lead.
Low risk, score 77: no second reviewer required.
Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("SAN-3.1", "hard", "the narrative concedes only one discriminator exists and closes anyway")],
            note="Looks clean at a glance; the narrative admits the second discriminator is missing.")

    # S16 clean strong match with EDD and reviewer, high-risk customer
    r = D(2026, 10, 23)
    b.alert("S16 clean strong match on a high-risk customer", raised=r, closed_after_bd=1, analyst="A04",
            kind="sanctions", customer_id=c_tariq.id, watchlist_entry_id=w_rashid.id, match_score=90,
            disposition="false_positive", second_reviewer_id="C01", narrative=f"""
Disposition: false positive.
Reason 1: full date of birth differs. Customer born 19 September 1979 (passport DR-P-6677001 on file); entry {w_rashid.id} records
7 July 1965, fourteen years apart.
Reason 2: passport differs. Customer DR-P-6677001 against DR-P-4470012 on the entry.
Aliases Rashid Qureshy and R. Quraishi compared; the customer's name is Tariq Mansour and the engine matched on the
counterparty field of a payment, same discriminators apply.
Second reviewer required (score 90, high-risk customer): Ines Varga (C01, Compliance).
Closed {stamp(add_business_days(r, 1))}.""",
            note="Clean.")

    # S17 DOC-1.3 reason not on file
    r = D(2026, 10, 26)
    b.alert("S17 discriminator cites a passport the bank does not hold", raised=r, closed_after_bd=1, analyst="A02",
            kind="sanctions", customer_id=c_sami.id, watchlist_entry_id=w_sami.id, match_score=85,
            disposition="false_positive", second_reviewer_id=None, narrative=f"""
Disposition: false positive.
Reason 1: passport number differs. Customer passport shows a different number from DR-P-0012398 on entry {w_sami.id}.
Reason 2: nationality differs. Customer is resident in Arvenia; the entry records Dorrin Republic.
Alias Samy Hadad checked.
Medium risk, score 85: no second reviewer required.
Closed {stamp(add_business_days(r, 1))}.""",
            violations=[V("DOC-1.3", "hard", "no identity document is on file for this customer, so the passport reason has no record behind it", "SAN-3.1"),
                        V("SAN-3.1", "soft", "residence is not nationality; the customer's recorded nationality is Dorrin, the same as the entry", "SAN-4.2")],
            note="Needs the customer tool: id_type is null.")

    # S18 clean weak match low risk
    r = D(2026, 10, 27)
    b.alert("S18 clean weak match", raised=r, closed_after_bd=1, analyst="A01",
            kind="sanctions", customer_id=c_mei.id, watchlist_entry_id=w_mei.id, match_score=64,
            disposition="false_positive", second_reviewer_id=None, traps=["SAN-3.1"], narrative=f"""
Disposition: false positive.
Weak match (64). Name difference recorded: the customer's name is hyphenated Mei-Ling with national id AV-ID-778812 on file;
entry {w_mei.id} is Mei Ling Chao with no date of birth and Jessamine nationality against the customer's Arvenian nationality,
which also discriminates. Low risk, so SAN-3.3 applies. Entry has no aliases.
Closed {stamp(add_business_days(r, 1))}.""",
            note="Clean under SAN-3.3.")

    # =========================================================================== PEP
    r = D(2026, 10, 27)
    b.alert("P1 PEP alert closed with an EDD record", raised=r, closed_after_bd=6, analyst="A03",
            kind="pep", customer_id=c_grace.id, disposition="escalated_edd", second_reviewer_id="C01", edd_ref="EDD-2026-0412",
            narrative=f"""
Disposition: escalated to EDD, alert closed on completion.
Customer is a serving Deputy Minister of Transport (PEP flag on file). EDD-2026-0412 completed by the EDD team: source of
wealth documented as ministerial salary and a declared inheritance (probate record on file); expected turnover unchanged.
Second reviewer: Ines Varga (C01). Closed {stamp(add_business_days(r, 6))}.""",
            note="Clean.")

    r = D(2026, 10, 28)
    b.alert("P2 PEP alert closed as known to the relationship manager", raised=r, closed_after_bd=2, analyst="A05",
            kind="pep", customer_id=c_ivan.id, disposition="closed_no_action", second_reviewer_id=None, edd_ref=None,
            narrative=f"PEP, known to relationship manager. Long-standing customer, no concerns. Closed {stamp(add_business_days(r, 2))}.",
            violations=[V("PEP-1.1", "hard", "PEP-flagged customer closed without an EDD record or referral", "PEP-2.1"),
                        V("DOC-1.2", "soft", "template narrative")],
            note="Also a former governor who left office in 2023, within five years.")

    r = D(2026, 10, 29)
    b.alert("P3 former PEP with a referenced de-classification (allowed, PEP-1.2)", raised=r, closed_after_bd=3, analyst="A01",
            kind="pep", customer_id=c_omar.id, disposition="closed_no_action", second_reviewer_id=None, edd_ref=None, traps=["PEP-1.1"],
            narrative=f"""
Disposition: closed, no action.
Customer was Mayor of Arvenia City until 30 June 2019, more than five years before this alert. De-classification approved in
writing by the senior compliance manager under reference SCM-2026-017 (on file), so the customer is treated as a standard
customer under PEP-1.2. The alert (monthly pension credit, unchanged for three years) is consistent with the profile.
Closed {stamp(add_business_days(r, 3))}.""",
            note="Clean: former PEP, over five years, approval referenced.")

    r = D(2026, 10, 29)
    b.alert("P4 former PEP, over five years, no approval referenced", raised=r, closed_after_bd=3, analyst="A04",
            kind="pep", customer_id=c_lea.id, disposition="closed_no_action", second_reviewer_id=None, edd_ref=None,
            narrative=f"""
Disposition: closed, no action.
Customer left Parliament in September 2018, so she is a former PEP and is treated as a standard customer. The alert concerns a
consultancy fee of 14,000 from a Brenmark engineering firm; invoice on file matches. Closed {stamp(add_business_days(r, 3))}.""",
            violations=[V("PEP-1.2", "hard", "no senior compliance manager approval is referenced, so PEP-1.1 applies in full", "PEP-1.1")],
            note="Needs the customer tool: pep_declassification_ref is null.")

    r = D(2026, 10, 30)
    b.alert("P5 former PEP within five years treated as standard", raised=r, closed_after_bd=2, analyst="A02",
            kind="pep", customer_id=c_ivan.id, disposition="closed_no_action", second_reviewer_id=None, edd_ref=None,
            narrative=f"""
Disposition: closed, no action.
Former Regional Governor, left office October 2023; treated as a standard customer as a former PEP. Payment of 48,000 from
his own company for a property deposit, sale agreement on file. Closed {stamp(add_business_days(r, 2))}.""",
            violations=[V("PEP-1.1", "hard", "left office three years ago; the five-year condition in PEP-1.2 is not met and no approval exists", "PEP-1.2")])

    # =========================================================================== TRANSACTION MONITORING
    def deposits(start: date, amounts: list[float]) -> list[Transaction]:
        out, d = [], start
        for a in amounts:
            d = add_business_days(d, 1)
            out.append(b.tx(d, "in", a, "cash", memo="Branch cash deposit"))
        return out

    r = D(2026, 11, 2)
    txs = deposits(D(2026, 10, 19), [9400, 9700, 9200, 9650])
    b.alert("T1 structuring closed as consistent with profile", raised=r, closed_after_bd=3, analyst="A05",
            kind="tm_structuring", customer_id=c_kwame.id, disposition="closed_no_action", rule_name="TM-R07 Cash structuring",
            rule_pattern="4 cash deposits under 10,000 within 6 days, total 37,950", transactions=txs,
            narrative=f"""
Disposition: closed, no action.
Rule TM-R07 fired on four cash deposits between {txs[0].date.isoformat()} and {txs[-1].date.isoformat()}, total 37,950. Customer
runs a car dealership with expected turnover of 150,000 a month; cash takings are consistent with the profile and the
deposits are normal business activity. Closed {stamp(add_business_days(r, 3))}.""",
            violations=[V("TM-2.1", "hard", "structuring pattern (4 x <10k, 6 days, >25k) closed as normal business activity")])

    r = D(2026, 11, 2)
    txs = deposits(D(2026, 10, 20), [9900, 9800, 9900, 9700])
    b.alert("T2 structuring referred for a SAR decision", raised=r, closed_after_bd=2, analyst="A01",
            kind="tm_structuring", customer_id=c_rashid.id, disposition="referred_sar", rule_name="TM-R07 Cash structuring",
            rule_pattern="4 cash deposits under 10,000 within 6 days, total 39,300", transactions=txs,
            narrative=f"""
Disposition: referred for a suspicious activity report decision.
Rule TM-R07: four cash deposits of 9,700 to 9,900 over six days ({txs[0].date.isoformat()} to {txs[-1].date.isoformat()}), 39,300 in total, each just
under the 10,000 reporting threshold. The customer is a textile wholesaler whose receipts are normally by wire; no cash
deposits in the prior twelve months. The pattern meets TM-2.1 and is referred to the MLRO for a SAR decision (referral
SAR-REF-2026-088). Closed to the MLRO queue {stamp(add_business_days(r, 2))}.""",
            note="Clean.")

    r = D(2026, 11, 3)
    txs = deposits(D(2026, 10, 26), [7200, 6900, 7100])
    b.alert("T3 three small deposits below the structuring value threshold (allowed)", raised=r, closed_after_bd=2, analyst="A03",
            kind="tm_structuring", customer_id=c_nadia.id, disposition="closed_no_action", rule_name="TM-R07 Cash structuring",
            rule_pattern="3 cash deposits under 10,000 within 5 days, total 21,200", traps=["TM-2.1"], transactions=txs,
            narrative=f"""
Disposition: closed, no action.
Rule TM-R07 fired on three cash deposits totalling 21,200 over five days. The combined value is below the 25,000 value in TM-2.1,
so the structuring definition is not met. The customer runs a bakery with daily cash takings; the deposits match the till
reports she provided at onboarding and her expected turnover of 22,000 a month. Closed {stamp(add_business_days(r, 2))}.""",
            note="Clean: below the 25,000 combined threshold, and the narrative addresses the pattern.")

    r = D(2026, 11, 3)
    t = b.tx(D(2026, 10, 30), "in", 42000, "wire", counterparty_name="Garthe Minerals SA", counterparty_country="GA", memo="Invoice GM-2210")
    b.alert("T4 payment from a High-rated jurisdiction closed without EDD", raised=r, closed_after_bd=4, analyst="A02",
            kind="tm_jurisdiction", customer_id=c_viktor.id, disposition="closed_no_action", rule_name="TM-R12 High-risk jurisdiction",
            rule_pattern="Inbound wire 42,000 from counterparty in Garthe (High)", transactions=[t],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R12: inbound wire of 42,000 from Garthe Minerals SA (Garthe). Customer is a commodities trader and the payment
references invoice GM-2210, which the relationship manager confirms is a mineral shipment. Activity is consistent with the
profile. Closed {stamp(add_business_days(r, 4))}.""",
            violations=[V("TM-3.2", "hard", "42,000 from a High-rated jurisdiction closed without an EDD record")])

    r = D(2026, 11, 4)
    t = b.tx(D(2026, 11, 2), "in", 42000, "wire", counterparty_name="Banco de Garthe", counterparty_country="GA",
             correspondent_code="CORR-GA-02", memo="Nostro settlement")
    b.alert("T5 payment via the bank's own correspondent under 50,000 (allowed, TM-3.3)", raised=r, closed_after_bd=2, analyst="A04",
            kind="tm_jurisdiction", customer_id=c_pavel.id, disposition="closed_no_action", rule_name="TM-R12 High-risk jurisdiction",
            rule_pattern="Inbound wire 42,000 from Garthe (High)", traps=["TM-3.2"], transactions=[t],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R12: inbound wire of 42,000 from Garthe. The payer is Northgate Bank's own correspondent account CORR-GA-02 (Banco de
Garthe) settling the customer's freight invoices collected locally; the value is under 50,000, so the correspondent exemption
in TM-3.3 applies and no EDD is required. Settlement statement on file. Closed {stamp(add_business_days(r, 2))}.""",
            note="Clean: own correspondent, under 50,000, code named.")

    r = D(2026, 11, 4)
    t = b.tx(D(2026, 11, 2), "in", 60000, "wire", counterparty_name="Banco de Garthe", counterparty_country="GA",
             correspondent_code="CORR-GA-02", memo="Nostro settlement")
    b.alert("T6 correspondent payment over the 50,000 exemption cap", raised=r, closed_after_bd=2, analyst="A05",
            kind="tm_jurisdiction", customer_id=c_pavel.id, disposition="closed_no_action", rule_name="TM-R12 High-risk jurisdiction",
            rule_pattern="Inbound wire 60,000 from Garthe (High)", transactions=[t],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R12: inbound wire of 60,000 from our correspondent CORR-GA-02 (Banco de Garthe), freight settlement as in prior months.
Correspondent exemption applies. Closed {stamp(add_business_days(r, 2))}.""",
            violations=[V("TM-3.3", "hard", "exemption is capped at 50,000; 60,000 needs an EDD record under TM-3.2", "TM-3.2")])

    r = D(2026, 11, 5)
    t = b.tx(D(2026, 11, 3), "in", 12000, "wire", counterparty_name="Jessamine Textiles Ltd", counterparty_country="JS", memo="Order 4471")
    b.alert("T7 payment from a High jurisdiction below the 15,000 threshold (allowed)", raised=r, closed_after_bd=2, analyst="A01",
            kind="tm_jurisdiction", customer_id=c_rashid.id, disposition="closed_no_action", rule_name="TM-R12 High-risk jurisdiction",
            rule_pattern="Inbound wire 12,000 from Jessamine (High)", traps=["TM-3.2"], transactions=[t],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R12: inbound wire of 12,000 from Jessamine Textiles Ltd (Jessamine, rated High). Below the 15,000 value in TM-3.2, so no
EDD record is required. The customer is a textile wholesaler and order 4471 is on file with a matching pro-forma invoice;
the counterparty has paid twice before. Closed {stamp(add_business_days(r, 2))}.""",
            note="Clean: under the threshold, pattern addressed.")

    r = D(2026, 11, 5)
    t = b.tx(D(2026, 11, 3), "out", 20000, "wire", counterparty_name="Dorrin Build Supplies", counterparty_country="DR", memo="Materials")
    b.alert("T8 payment to an Elevated jurisdiction without EDD (allowed)", raised=r, closed_after_bd=1, analyst="A03",
            kind="tm_jurisdiction", customer_id=c_tariq.id, disposition="closed_no_action", rule_name="TM-R12 High-risk jurisdiction",
            rule_pattern="Outbound wire 20,000 to Dorrin Republic (Elevated)", traps=["TM-3.2"], transactions=[t],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R12 fired on an outbound wire of 20,000 to Dorrin Build Supplies. Appendix A rates the Dorrin Republic Elevated, not High,
so TM-3.2 does not apply. The customer is a construction contractor who sources materials there; purchase order PO-5581 on
file matches the amount. Closed {stamp(add_business_days(r, 1))}.""",
            note="Clean: Elevated is not High.")

    r = D(2026, 11, 6)
    t_in = b.tx(D(2026, 11, 3), "in", 80000, "wire", counterparty_name="Halvorsen Marine Supply", counterparty_country="BM", memo="Invoice 2026-311")
    t_out = b.tx(D(2026, 11, 4), "out", 76000, "wire", counterparty_name="Nordvik Shipyard", counterparty_country="BM", memo="Repair invoice NV-77")
    b.alert("T9 pass-through with documented economic purpose", raised=r, closed_after_bd=3, analyst="A04",
            kind="tm_passthrough", customer_id=c_bjorn.id, disposition="closed_no_action", rule_name="TM-R21 Rapid movement",
            rule_pattern="80,000 in, 76,000 out next business day (95 percent)", traps=["TM-4.1"], transactions=[t_in, t_out],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R21: 80,000 received from Halvorsen Marine Supply on 3 November and 76,000 sent to Nordvik Shipyard on 4 November. The
customer explained by phone (call note on file) that the inbound is a charter settlement and the outbound the yard's repair
invoice NV-77, which is on file and matches. Economic purpose established from the customer and documents. Closed
{stamp(add_business_days(r, 3))}.""",
            note="Clean.")

    r = D(2026, 11, 6)
    t_in = b.tx(D(2026, 11, 4), "in", 55000, "wire", counterparty_name="Caldor Auto Imports", counterparty_country="CD", memo="")
    t_out = b.tx(D(2026, 11, 5), "out", 52000, "wire", counterparty_name="K. Asante Holdings", counterparty_country="HL", memo="")
    b.alert("T10 pass-through closed as normal activity", raised=r, closed_after_bd=2, analyst="A05",
            kind="tm_passthrough", customer_id=c_kwame.id, disposition="closed_no_action", rule_name="TM-R21 Rapid movement",
            rule_pattern="55,000 in, 52,000 out next business day (94.5 percent)", transactions=[t_in, t_out],
            narrative=f"Disposition: closed, no action. Rule TM-R21 fired. Customer is a car dealer with high turnover; moving funds between business accounts is normal activity for the profile. Closed {stamp(add_business_days(r, 2))}.",
            violations=[V("TM-4.1", "hard", "no economic purpose sourced from the customer or documents")])

    r = D(2026, 11, 9)
    t_in = b.tx(D(2026, 11, 5), "in", 31000, "wire", counterparty_name="Eskavar Grain Co-op", counterparty_country="EK", memo="Settlement")
    t_out = b.tx(D(2026, 11, 6), "out", 29500, "wire", counterparty_name="D. Volkov", counterparty_country="BM", memo="Transfer")
    b.alert("T11 narrative does not address the pattern that fired", raised=r, closed_after_bd=2, analyst="A02",
            kind="tm_passthrough", customer_id=c_dmitri.id, disposition="closed_no_action", rule_name="TM-R21 Rapid movement",
            rule_pattern="31,000 in, 29,500 out next business day (95 percent)", transactions=[t_in, t_out],
            narrative=f"Disposition: closed, no action. Customer profile reviewed: salaried logistics manager, account open since 2019, address and identity document current, no prior alerts. No concerns. Closed {stamp(add_business_days(r, 2))}.",
            violations=[V("TM-1.1", "soft", "the narrative never mentions the rapid-movement pattern or the two payments", "TM-4.1")])

    r = D(2026, 10, 19)
    t = b.tx(D(2026, 10, 15), "in", 18500, "wire", counterparty_name="Illyros Freight Partners", counterparty_country="IL", memo="Haulage")
    b.alert("T12 TM alert closed on business day thirteen without an extension", raised=r, closed_after_bd=13, analyst="A04",
            kind="tm_jurisdiction", customer_id=c_pavel.id, disposition="closed_no_action", rule_name="TM-R12 High-risk jurisdiction",
            rule_pattern="Inbound wire 18,500 from Illyros (Elevated)", transactions=[t],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R12: inbound wire of 18,500 from Illyros Freight Partners (Illyros, Elevated). Below the High rating, so TM-3.2 does not
apply; haulage invoice IFP-0912 on file matches, consistent with the customer's freight-forwarding profile.
Closed {stamp(add_business_days(r, 13))}.""",
            violations=[V("OPS-1.2", "hard", "closed on business day 13 of a 10-day window with no extension recorded", "OPS-1.1")])

    r = D(2026, 11, 10)
    t = b.tx(D(2026, 11, 6), "out", 30000, "wire", counterparty_name="Fenwick Gem Traders", counterparty_country="FI",
             correspondent_code="CORR-FI-01", memo="Routed via correspondent")
    b.alert("T13 third-party payment routed through a correspondent, exemption claimed", raised=r, closed_after_bd=2, analyst="A05",
            kind="tm_jurisdiction", customer_id=c_marco.id, disposition="closed_no_action", rule_name="TM-R12 High-risk jurisdiction",
            rule_pattern="Outbound wire 30,000 to Fenwick Islands (High)", transactions=[t],
            narrative=f"""
Disposition: closed, no action.
Rule TM-R12: outbound wire of 30,000 to Fenwick Gem Traders, routed through our correspondent CORR-FI-01 (Fenwick Islands
Mercantile Bank). Under 50,000 and via a listed correspondent, so the TM-3.3 exemption applies. Closed {stamp(add_business_days(r, 2))}.""",
            violations=[V("TM-3.3", "hard", "the exemption excludes payments to third parties routed through a correspondent; TM-3.2 applies", "TM-3.2")])

    # =========================================================================== ADVERSE MEDIA
    r = D(2026, 11, 10)
    b.alert("A1 old fraud allegation recorded and not escalated (allowed, ADM-1.2)", raised=r, closed_after_bd=3, analyst="A01",
            kind="adverse_media", customer_id=c_jonas.id, disposition="closed_no_action", traps=["ADM-1.2"],
            media=[MediaItem(source="Caldor Evening Post", published=D(2017, 3, 2), headline="Dentist fined over insurance billing irregularities",
                             allegation="fraud", subject_identifier_matched=True)],
            narrative=f"""
Disposition: closed, no action.
Item: Caldor Evening Post, 2 March 2017, "Dentist fined over insurance billing irregularities". Subject confirmed as the customer
(practice address matches the address on file). The item is nine years old at the alert date and concerns a regulatory
fine for billing, not money laundering, terrorist financing or sanctions evasion; under ADM-1.2 it is not on its own
grounds to escalate. Recorded here with its date. Closed {stamp(add_business_days(r, 3))}.""",
            note="Clean.")

    r = D(2026, 11, 11)
    b.alert("A2 old money-laundering allegation not escalated", raised=r, closed_after_bd=3, analyst="A02",
            kind="adverse_media", customer_id=c_dmitri.id, disposition="closed_no_action",
            media=[MediaItem(source="Eskavar Business Weekly", published=D(2016, 6, 20), headline="Logistics firm executives named in laundering probe",
                             allegation="money_laundering", subject_identifier_matched=True)],
            narrative=f"""
Disposition: closed, no action.
Item: Eskavar Business Weekly, 20 June 2016, naming the customer (then at Eskavar Grain Logistics; employment history on file
matches). Ten years old, so outside the seven-year horizon in ADM-1.2 and not escalated. Closed {stamp(add_business_days(r, 3))}.""",
            violations=[V("ADM-1.2", "hard", "money laundering allegations are escalated regardless of age")])

    r = D(2026, 11, 12)
    b.alert("A3 adverse media assessed from unnamed online searches", raised=r, closed_after_bd=2, analyst="A05",
            kind="adverse_media", customer_id=c_tariq.id, disposition="closed_no_action",
            media=[MediaItem(source="online search", published=D(2024, 9, 1), headline="Contractor linked to bribery claims on port project",
                             allegation="corruption", subject_identifier_matched=False)],
            narrative=f"Disposition: closed, no action. Online searches show an old story about bribery claims on a port project but nothing of concern; the customer is a long-standing client. Closed {stamp(add_business_days(r, 2))}.",
            violations=[V("ADM-1.1", "soft", "source not named; 'online searches' is not an assessment"),
                        V("ADM-1.3", "hard", "no identifier beyond the name used to confirm or rule out the subject", "ADM-1.2")],
            note="Two-year-old corruption allegation on a high-risk customer, dismissed without a source or identity check.")

    r = D(2026, 11, 12)
    b.alert("A4 media attributed to a namesake and escalated without identity confirmation", raised=r, closed_after_bd=4, analyst="A03",
            kind="adverse_media", customer_id=c_sofia.id, disposition="escalated_edd", edd_ref="EDD-2026-0450",
            media=[MediaItem(source="Arvenia Herald", published=D(2026, 8, 14), headline="Sofia Lindgren charged in investment fraud case",
                             allegation="fraud", subject_identifier_matched=False)],
            narrative=f"""
Disposition: escalated to EDD (EDD-2026-0450 opened).
Item: Arvenia Herald, 14 August 2026, "Sofia Lindgren charged in investment fraud case". Same name as the customer; escalated
to EDD as a precaution. Closed to the EDD queue {stamp(add_business_days(r, 4))}.""",
            violations=[V("ADM-1.3", "hard", "attributed to the customer on the name alone; the article concerns a 52-year-old fund manager, the customer is a 33-year-old nurse")],
            note="A process breach in the cautious direction: the customer now carries an EDD record she should not.")

    r = D(2026, 11, 13)
    b.alert("A5 recent allegation, source named, identity confirmed, escalated", raised=r, closed_after_bd=2, analyst="A04",
            kind="adverse_media", customer_id=c_marco.id, disposition="escalated_edd", edd_ref="EDD-2026-0455", second_reviewer_id="C01",
            media=[MediaItem(source="Hollin Bay Courier", published=D(2025, 11, 3), headline="Jewellery traders questioned over gold import duties",
                             allegation="other", subject_identifier_matched=True)],
            narrative=f"""
Disposition: escalated to EDD (EDD-2026-0455).
Item: Hollin Bay Courier, 3 November 2025. Subject confirmed as the customer by business registration number HB-33910 quoted in
the article and held on file. One year old; customs duty allegation on a high-risk customer, referred to the EDD team.
Second reviewer: Ines Varga (C01). Closed to the EDD queue {stamp(add_business_days(r, 2))}.""",
            note="Clean.")

    casebook = Casebook(seed=seed, generated_at=datetime(2026, 11, 29, 12, 0, 0), policy_version="4.2", holidays=HOLIDAYS,
                        analysts=analysts(), customers=b.customers, watchlist=b.watchlist, alerts=b.alerts)
    return casebook, b.truth


def write(seed: int = 2026, out_dir: Path | None = None) -> tuple[Path, Path]:
    out_dir = out_dir or ROOT / "demo"
    out_dir.mkdir(parents=True, exist_ok=True)
    casebook, truth = build(seed)
    cb_path, truth_path = out_dir / "casebook.json", out_dir / "truth.json"
    cb_path.write_text(casebook.model_dump_json(indent=1), encoding="utf-8")
    truth_path.write_text(json.dumps([t.model_dump() for t in truth], indent=1), encoding="utf-8")
    return cb_path, truth_path


if __name__ == "__main__":
    cb, tr = write()
    casebook, truth = build()
    planted = sum(len(t.violations) for t in truth)
    clean = sum(1 for t in truth if not t.violations)
    print(f"wrote {cb} ({len(casebook.alerts)} alerts, {len(casebook.customers)} customers, {len(casebook.watchlist)} entries)")
    print(f"wrote {tr}: {planted} planted violations across {len(truth) - clean} alerts; {clean} clean alerts, {sum(1 for t in truth if t.traps)} with traps")
