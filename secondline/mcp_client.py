"""Run the agent's tool calls through the MCP server over stdio, instead of in-process (SECONDLINE_TOOLS_VIA=mcp)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .config import ROOT


class MCPToolClient:
    """Synchronous facade over an MCP stdio session: `call(name, args) -> dict`.

    The session's context managers are entered and exited inside ONE coroutine (anyio requires that), which lives
    on a background event loop; calls are dispatched to that loop from any thread.
    """

    def __init__(self, env: dict | None = None):
        self._env = {**os.environ, **(env or {})}
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._ready: asyncio.Future = asyncio.run_coroutine_threadsafe(self._make_future(), self._loop).result()
        self._stop: asyncio.Event | None = None
        self.session: ClientSession | None = None
        self.tool_names: list[str] = []
        self._runner = asyncio.run_coroutine_threadsafe(self._lifetime(), self._loop)
        asyncio.wrap_future(self._ready) if False else None
        # wait until connected (or failed)
        err = asyncio.run_coroutine_threadsafe(self._await_ready(), self._loop).result(timeout=180)
        if err:
            raise RuntimeError(f"MCP server did not start: {err}")

    async def _make_future(self) -> asyncio.Future:
        return asyncio.get_running_loop().create_future()

    async def _await_ready(self):
        return await self._ready

    async def _lifetime(self) -> None:
        self._stop = asyncio.Event()
        params = StdioServerParameters(command=sys.executable, args=["-m", "secondline.mcp_server"], cwd=str(ROOT), env=self._env)
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    self.session = session
                    self.tool_names = [t.name for t in tools.tools]
                    self._ready.set_result(None)
                    await self._stop.wait()
        except Exception as e:  # startup failure: surface it to the constructor
            if not self._ready.done():
                self._ready.set_result(f"{e.__class__.__name__}: {str(e)[:200]}")
        finally:
            self.session = None

    async def _call(self, name: str, args: dict) -> dict:
        assert self.session is not None, "MCP session is closed"
        result = await self.session.call_tool(name, args)
        text = "".join(getattr(c, "text", "") for c in getattr(result, "content", []) or [])
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"error": f"non-JSON result from {name}", "raw": text[:400]}

    def call(self, name: str, args: dict) -> dict:
        if name == "submit_review":
            return {"submitted": True}
        if name not in self.tool_names:
            return {"error": f"unknown tool {name}", "tools": self.tool_names}
        return asyncio.run_coroutine_threadsafe(self._call(name, args), self._loop).result(timeout=300)

    def close(self) -> None:
        if self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
        try:
            self._runner.result(timeout=30)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
