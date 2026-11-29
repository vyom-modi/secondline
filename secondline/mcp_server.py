"""The reviewer's tools as an MCP server (stdio). The same registry the in-process agent uses.

Why: a QA lead can point Claude Desktop or Claude Code at this server and ask "what does the policy say about
correspondent payments?" or "show me ALT-2026-0129 and compare it with the entry" against the same data and the
same policy index the agent used. And the agent itself can run through it (SECONDLINE_TOOLS_VIA=mcp), which is the
test that the MCP surface is complete.

    .venv/bin/python -m secondline.mcp_server          # stdio; see .mcp.json
"""

from __future__ import annotations

import json
import os

from mcp.server.mcpserver import MCPServer

from .tools import BY_NAME, TOOLS, ToolContext, call_tool, default_context

_ctx: ToolContext | None = None


def ctx() -> ToolContext:
    global _ctx
    if _ctx is None:
        # a separate process cannot share the embedded on-disk Qdrant with the API, so index in memory
        _ctx = default_context(in_memory_index=True)
    return _ctx


mcp = MCPServer("secondline", instructions=(
    "Second Line: Northgate Bank's (synthetic) alert casebook and Financial Crime Compliance policy. "
    "Use search_policy / get_clause for the policy, get_alert / get_customer / get_watchlist_entry / compare_identity "
    "for the record, get_analyst for reporting lines, get_jurisdiction for Appendix A. Cite clauses by id and quote them."
))


def _register(name: str):
    spec = BY_NAME[name]
    fields = spec.args.model_fields

    # FastMCP builds the tool schema from the function signature; build one per tool with the pydantic fields.
    if name == "get_alert" or name == "compare_identity":
        def fn(alert_id: str) -> str:
            return json.dumps(call_tool(ctx(), name, {"alert_id": alert_id}), default=str)
    elif name == "get_customer":
        def fn(customer_id: str, as_of: str | None = None) -> str:
            return json.dumps(call_tool(ctx(), name, {"customer_id": customer_id, "as_of": as_of}), default=str)
    elif name == "get_watchlist_entry":
        def fn(entry_id: str) -> str:
            return json.dumps(call_tool(ctx(), name, {"entry_id": entry_id}), default=str)
    elif name == "get_analyst":
        def fn(analyst_id: str) -> str:
            return json.dumps(call_tool(ctx(), name, {"analyst_id": analyst_id}), default=str)
    elif name == "get_jurisdiction":
        def fn(code: str) -> str:
            return json.dumps(call_tool(ctx(), name, {"code": code}), default=str)
    elif name == "search_policy":
        def fn(query: str, k: int = 5) -> str:
            return json.dumps(call_tool(ctx(), name, {"query": query, "k": k}), default=str)
    elif name == "get_clause":
        def fn(clause_id: str) -> str:
            return json.dumps(call_tool(ctx(), name, {"clause_id": clause_id}), default=str)
    elif name == "list_policy_sections":
        def fn() -> str:
            return json.dumps(call_tool(ctx(), name, {}), default=str)
    else:
        return
    fn.__name__ = name
    fn.__doc__ = spec.description + (" Arguments: " + ", ".join(fields) if fields else "")
    mcp.tool(name=name, description=spec.description)(fn)


for _t in TOOLS:
    if not _t.terminal:
        _register(_t.name)


@mcp.tool(name="list_alerts", description="All alerts in the casebook with kind, analyst, disposition and match score. Use it to find an alert id.")
def list_alerts() -> str:
    d = ctx().data
    return json.dumps([
        {"id": a.id, "kind": a.kind, "analyst_id": a.analyst_id, "disposition": a.disposition, "match_score": a.match_score, "customer_id": a.customer_id}
        for a in d.casebook.alerts
    ])


@mcp.resource("policy://manual", name="Northgate FCC policy", description="The full policy manual (markdown)", mime_type="text/markdown")
def policy_manual() -> str:
    return ctx().policy.text


if __name__ == "__main__":
    os.environ.setdefault("SECONDLINE_EMBEDDER", os.environ.get("SECONDLINE_EMBEDDER", "fastembed"))
    mcp.run(transport="stdio")
