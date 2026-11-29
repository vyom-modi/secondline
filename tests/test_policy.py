from secondline.policy import load_policy


def test_clauses_parse():
    p = load_policy()
    assert len(p.clauses) == 36
    ids = [c.id for c in p.clauses]
    assert len(set(ids)) == len(ids)
    assert p.version == "4.2"
    assert p.by_id["SAN-3.1"].text.startswith("A strong or moderate match")
    assert p.by_id["SAN-3.1"].title == "Discounting a match"
    assert p.by_id["APP-A"].section == "Appendix A"


def test_jurisdictions_and_correspondents():
    p = load_policy()
    assert p.jurisdictions["GA"].rating == "High"
    assert p.jurisdictions["DR"].rating == "Elevated"
    assert p.jurisdictions["AV"].name == "Arvenia"
    assert p.correspondents["CORR-GA-02"] == "Banco de Garthe"
    assert set(p.correspondents) == {"CORR-FI-01", "CORR-GA-02", "CORR-DR-01"}


def test_sections_ordered():
    p = load_policy()
    secs = p.sections()
    assert secs[0]["section"].startswith("1 Governance")
    assert secs[0]["clause_ids"] == ["GOV-1.1", "GOV-1.2", "GOV-1.3"]
    orders = [p.by_id[i].order for s in secs for i in s["clause_ids"]]
    assert orders == sorted(orders)
