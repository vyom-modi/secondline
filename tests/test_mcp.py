"""The MCP server exposes the same tools; the agent can run through it."""

import os

os.environ.setdefault("SECONDLINE_EMBEDDER", "hash")
os.environ.setdefault("LLM_PROVIDER", "mock")

import pytest  # noqa: E402

from secondline.agent import review_alert  # noqa: E402
from secondline.mcp_client import MCPToolClient  # noqa: E402


@pytest.fixture(scope="module")
def mcp_client():
    c = MCPToolClient(env={"SECONDLINE_EMBEDDER": "hash", "LLM_PROVIDER": "mock"})
    yield c
    c.close()


def test_lists_the_registry_tools(mcp_client):
    assert {"get_alert", "get_customer", "compare_identity", "search_policy", "get_clause", "get_analyst", "get_jurisdiction", "list_alerts"} <= set(mcp_client.tool_names)
    assert "submit_review" not in mcp_client.tool_names  # the verdict is the agent's, not a server tool


def test_calls_return_the_same_facts(mcp_client, ctx):
    from secondline.tools import call_tool

    via_mcp = mcp_client.call("compare_identity", {"alert_id": "ALT-2026-0101"})
    direct = call_tool(ctx, "compare_identity", {"alert_id": "ALT-2026-0101"})
    assert via_mcp["date_of_birth"] == direct["date_of_birth"]
    assert mcp_client.call("get_clause", {"clause_id": "TM-3.3"})["title"] == "Correspondent exemption"
    assert mcp_client.call("get_clause", {"clause_id": "NOPE-1.1"}).get("error")
    assert mcp_client.call("search_policy", {"query": "second reviewer independent", "k": 3})["hits"][0]["clause_id"] in ("SAN-4.1", "APP-B")


def test_rules_review_through_mcp_matches_in_process(mcp_client, ctx):
    direct = review_alert(ctx, "ALT-2026-0136", provider="mock")
    over_mcp = review_alert(ctx, "ALT-2026-0136", provider="mock", call=mcp_client.call)
    assert [c.clause_id for c in direct.verdict.challenges] == [c.clause_id for c in over_mcp.verdict.challenges] == ["TM-3.3"]
    assert [t.name for t in over_mcp.trace] == [t.name for t in direct.trace]
