"""The casebook as the first line left it: alerts, customers, watchlist, analysts. Never the ground truth."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from .config import settings
from .models import Alert, Analyst, Casebook, Customer, WatchlistEntry


class Data:
    def __init__(self, casebook: Casebook):
        self.casebook = casebook
        self.alerts: dict[str, Alert] = {a.id: a for a in casebook.alerts}
        self.customers: dict[str, Customer] = {c.id: c for c in casebook.customers}
        self.watchlist: dict[str, WatchlistEntry] = {w.id: w for w in casebook.watchlist}
        self.analysts: dict[str, Analyst] = {a.id: a for a in casebook.analysts}
        self.holidays: set[date] = set(casebook.holidays)

    # business-day arithmetic (OPS-1.1 defines business days; the tools only count them)
    def is_business_day(self, d: date) -> bool:
        return d.weekday() < 5 and d not in self.holidays

    def business_days_between(self, a: date, b: date) -> int:
        from datetime import timedelta

        n, d = 0, a
        while d < b:
            d += timedelta(days=1)
            if self.is_business_day(d):
                n += 1
        return n

    def direct_reports(self, analyst_id: str) -> list[str]:
        return [a.id for a in self.casebook.analysts if a.manager_id == analyst_id]


@lru_cache(maxsize=1)
def load_data(path: Path | None = None) -> Data:
    p = path or settings.casebook_path
    return Data(Casebook.model_validate_json(p.read_text(encoding="utf-8")))
