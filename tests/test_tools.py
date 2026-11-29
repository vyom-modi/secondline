import json

from secondline.tools import anthropic_tools, call_tool, openai_tools


def test_compare_identity_facts(ctx):
    out = call_tool(ctx, "compare_identity", {"alert_id": "ALT-2026-0101"})
    assert out["date_of_birth"]["years_apart"] == 11.0 and out["date_of_birth"]["same"] is False
    assert out["nationality"]["same"] is False
    assert out["aliases"] == ["Fareed Mansouri", "F. Al-Mansoori"]


def test_compare_identity_on_non_sanctions_alert(ctx):
    assert "error" in call_tool(ctx, "compare_identity", {"alert_id": "ALT-2026-0124"})


def test_business_days(ctx):
    assert call_tool(ctx, "get_alert", {"alert_id": "ALT-2026-0110"})["business_days_to_close"] == 4
    assert call_tool(ctx, "get_alert", {"alert_id": "ALT-2026-0135"})["business_days_to_close"] == 13


def test_customer_pep_years(ctx):
    out = call_tool(ctx, "get_customer", {"customer_id": "C010", "as_of": "2026-10-29"})
    assert out["name"] == "Omar Belkacem" and out["pep"] is True
    assert out["pep_years_since_left_office_at"]["years"] > 5
    serving = call_tool(ctx, "get_customer", {"customer_id": "C009"})
    assert serving["pep_status"] == "currently in office"


def test_jurisdiction(ctx):
    assert call_tool(ctx, "get_jurisdiction", {"code": "ga"})["rating"] == "High"
    bad = call_tool(ctx, "get_jurisdiction", {"code": "ZZ"})
    assert "error" in bad and "GA" in bad["known_codes"]


def test_bad_args_and_unknown_tool(ctx):
    assert "error" in call_tool(ctx, "get_alert", {})
    assert "error" in call_tool(ctx, "search_policy", {"query": "x", "k": 99})
    assert "error" in call_tool(ctx, "no_such_tool", {})
    assert "error" in call_tool(ctx, "get_alert", {"alert_id": "ALT-0000-0000"})


def test_search_policy(ctx):
    hits = call_tool(ctx, "search_policy", {"query": "second reviewer independent", "k": 3})["hits"]
    assert "SAN-4.1" in [h["clause_id"] for h in hits]
    assert call_tool(ctx, "get_clause", {"clause_id": "tm-3.2"})["clause_id"] == "TM-3.2"
    assert len(call_tool(ctx, "list_policy_sections", {})["sections"]) == 10


def test_tools_never_leak_truth(ctx):
    a = call_tool(ctx, "get_alert", {"alert_id": "ALT-2026-0102"})
    blobs = [json.dumps(a), json.dumps(call_tool(ctx, "get_customer", {"customer_id": a["customer_id"]})),
             json.dumps(call_tool(ctx, "get_watchlist_entry", {"entry_id": a["watchlist_entry_id"]})),
             json.dumps(call_tool(ctx, "compare_identity", {"alert_id": "ALT-2026-0102"}))]
    for b in blobs:
        assert "violations" not in b and "traps" not in b and "scenario" not in b


def test_tool_schemas():
    names = [t["name"] for t in anthropic_tools()]
    assert "submit_review" in names and "search_policy" in names
    assert all("title" not in t["input_schema"] for t in anthropic_tools())
    assert [t["function"]["name"] for t in openai_tools()] == names
