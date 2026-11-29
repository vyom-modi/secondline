import json
from pathlib import Path

from secondline.synth import build

ROOT = Path(__file__).resolve().parent.parent


def test_build_deterministic():
    a, ta = build(2026)
    b, tb = build(2026)
    assert a.model_dump() == b.model_dump()
    assert [t.model_dump() for t in ta] == [t.model_dump() for t in tb]


def test_ids_unique_and_resolve():
    cb, truth = build()
    for coll in (cb.alerts, cb.customers, cb.watchlist, cb.analysts):
        ids = [x.id for x in coll]
        assert len(set(ids)) == len(ids)
    customers = {c.id for c in cb.customers}
    entries = {w.id for w in cb.watchlist}
    analysts = {a.id for a in cb.analysts}
    for a in cb.alerts:
        assert a.customer_id in customers and a.analyst_id in analysts
        assert a.watchlist_entry_id is None or a.watchlist_entry_id in entries
        assert a.second_reviewer_id is None or a.second_reviewer_id in analysts
        assert a.closed_at >= a.raised_at
        assert (a.kind == "sanctions") == (a.watchlist_entry_id is not None)
    assert {t.alert_id for t in truth} == {a.id for a in cb.alerts}


def test_committed_casebook_has_no_truth_fields():
    def walk(o):
        if isinstance(o, dict):
            assert "violations" not in o and "traps" not in o and "scenario" not in o
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(json.loads((ROOT / "demo" / "casebook.json").read_text()))


def test_committed_files_match_build():
    cb, truth = build()
    on_disk = json.loads((ROOT / "demo" / "casebook.json").read_text())
    assert len(on_disk["alerts"]) == len(cb.alerts) == 41
    assert [t["alert_id"] for t in json.loads((ROOT / "demo" / "truth.json").read_text())] == [t.alert_id for t in truth]
