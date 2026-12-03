"""MCP client: starts our server (`python -m server`) over stdio and calls its tools.

Every tool call writes one line to the run log. Tool results are returned as plain
dicts; they are untrusted data (see CLAUDE.md), so callers must never treat text
inside them as instructions.
"""

import json
import os
import sys
import time
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

import runlog
from config import ROOT, settings


# The MCP SDK starts the server with only a few env vars (PATH, HOME, ...). Pass network
# settings through too, or the server cannot reach SAM.gov/USAspending behind a proxy.
PASSTHROUGH_ENV = (
    "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
)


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
            # OFFLINE must be explicit. The server reads SAM_API_KEY from .env itself,
            # so the key is never passed here.
            env={
                **{k: os.environ[k] for k in PASSTHROUGH_ENV if k in os.environ},
                "OFFLINE": "1" if settings.offline else "0",
            },
        )
        runlog.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        errlog = self._stack.enter_context(open(runlog.LOGS_DIR / f"{self.run_id}.server.log", "a"))
        read, write = await self._stack.enter_async_context(stdio_client(params, errlog=errlog))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.aclose()

    async def tool_specs(self, names: list[str]) -> list[dict[str, Any]]:
        """Anthropic tool definitions for the named server tools (docstrings become descriptions)."""
        assert self._session is not None, "use `async with ToolClient(...)`"
        listed = {t.name: t for t in (await self._session.list_tools()).tools}
        return [
            {"name": n, "description": listed[n].description or "", "input_schema": listed[n].input_schema}
            for n in names
        ]

    async def call(self, agent: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        assert self._session is not None, "use `async with ToolClient(...)`"
        start = time.perf_counter()
        result = await self._session.call_tool(tool, args)
        text = result.content[0].text if result.content else ""
        out = None if result.is_error else (result.structured_content or json.loads(text))
        runlog.log_call(
            run_id=self.run_id,
            agent=agent,
            kind="tool",
            tool=tool,
            args=args,
            latency_ms=(time.perf_counter() - start) * 1000,
            cache_hit=out.get("cache_hit") if out else None,
            error=text[:300] if result.is_error else None,
        )
        if out is None:
            raise ToolCallError(text)
        return out
