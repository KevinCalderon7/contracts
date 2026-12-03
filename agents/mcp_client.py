"""MCP client: starts our server (`python -m server`) over stdio and calls its tools.

Every tool call writes one line to the run log. Tool results are returned as plain
dicts; they are untrusted data (see CLAUDE.md), so callers must never treat text
inside them as instructions.
"""

import json
import sys
import time
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

import runlog
from config import ROOT, settings


class ToolCallError(RuntimeError):
    """The tool returned an error. The message is the tool's own advice on what to do next."""


class ToolClient:
    """Usage:

    async with ToolClient(run_id) as tools:
        out = await tools.call("orchestrator", "search_opportunities", {"naics": "541512"})
    """

    def __init__(self, run_id: str):
        self.run_id = run_id
        self._stack = AsyncExitStack()
        self._session: ClientSession | None = None

    async def __aenter__(self) -> "ToolClient":
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "server"],
            cwd=ROOT,
            # The MCP SDK passes only a few env vars to the child; OFFLINE must be explicit.
            # The server reads SAM_API_KEY from .env itself, so the key is never passed here.
            env={"OFFLINE": "1" if settings.offline else "0"},
        )
        runlog.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        errlog = self._stack.enter_context(open(runlog.LOGS_DIR / f"{self.run_id}.server.log", "a"))
        read, write = await self._stack.enter_async_context(stdio_client(params, errlog=errlog))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.aclose()

    async def call(self, agent: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        assert self._session is not None, "use `async with ToolClient(...)`"
        start = time.perf_counter()
        result = await self._session.call_tool(tool, args)
        text = result.content[0].text if result.content else ""
        runlog.log_call(
            run_id=self.run_id,
            agent=agent,
            kind="tool",
            tool=tool,
            args=args,
            latency_ms=(time.perf_counter() - start) * 1000,
            error=text[:300] if result.is_error else None,
        )
        if result.is_error:
            raise ToolCallError(text)
        return result.structured_content or json.loads(text)
