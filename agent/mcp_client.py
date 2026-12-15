"""The app's connection to the MCP server: start it, discover its tools, call them, recover.

    mcp = McpConnection()
    await mcp.start()                      # spawns `python -m mcp_server.server` (stdio)
    mcp.tools                              # discovered with list_tools, not hard-coded
    result = await mcp.call_tool("check_pto_balance", {"employee_id": "E1007"})
    await mcp.health()                     # {"connected": True, "tools": [...]}
    await mcp.stop()

One long-lived connection serves every request (opening one costs ~3 s; a call then takes
milliseconds). A *supervisor* task owns it: anyio requires a connection to be opened and closed
in the same task, so request handlers never open or close it themselves; they ask the
supervisor.

Recovery (R-4.4), as found in the Phase 0 spike:
- If the server process dies, every call fails at once with MCPError CONNECTION_CLOSED and the
  connection never recovers by itself. call_tool then asks the supervisor to reconnect, waits
  for the new connection, and retries once.
- A call that takes longer than the per-call timeout (20 s) is cancelled and retried once on
  the same connection.
- Errors *from the tool* (EMPLOYEE_NOT_FOUND, a schema violation) are not retried: the same
  call would fail the same way. They go back to the LLM, which can fix its call.
- If the server can't be reached at all, call_tool returns a failure after a bounded wait, and
  health() reports "degraded". Nothing hangs.

The server is started with only the environment it needs: the app's secrets, such as the LLM
API key, are never passed to it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from dataclasses import dataclass
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters, get_default_environment
from mcp.shared.exceptions import MCPError
from mcp.types import CONNECTION_CLOSED, Tool

from rag.parsers import REPO_ROOT

log = logging.getLogger("agent.mcp")

TOOL_TIMEOUT_SECONDS = float(os.getenv("MCP_TOOL_TIMEOUT_SECONDS", "20"))
CONNECT_TIMEOUT_SECONDS = float(os.getenv("MCP_CONNECT_TIMEOUT_SECONDS", "60"))
RECONNECT_DELAY_SECONDS = 1.0

# Settings the MCP server reads. Only these are passed on (plus the OS basics), never secrets.
SERVER_ENV_VARS = (
    "INDEX_DIR",
    "INDEX_COLLECTION",
    "MOCK_DATA_DIR",
    "RUNTIME_DIR",
    "REFERENCE_DATE",
    "EMBED_MODEL",
    "EMBED_TOKENIZER_REPO",
    "RETRIEVAL_K",
    "RETRIEVAL_MIN_SCORE",
    "HF_HOME",
    "FASTEMBED_CACHE_PATH",
)


def server_environment() -> dict[str, str]:
    env = get_default_environment()  # PATH, TEMP, HOME and the like
    env.update({k: os.environ[k] for k in SERVER_ENV_VARS if k in os.environ})
    return env


def default_server() -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=str(REPO_ROOT),
        env=server_environment(),
    )


@dataclass
class ToolCallResult:
    """What the agent gets back from one tool call, success or not."""

    name: str
    ok: bool  # the tool ran and reported no error
    content: dict[str, Any] | None  # the tool's JSON output (may hold an "error" field)
    error: str | None  # "CODE: message" when not ok
    duration_ms: int
    attempts: int


class McpConnection:
    def __init__(
        self,
        server: StdioServerParameters | None = None,
        tool_timeout: float = TOOL_TIMEOUT_SECONDS,
        connect_timeout: float = CONNECT_TIMEOUT_SECONDS,
    ):
        self.server = server or default_server()
        self.tool_timeout = tool_timeout
        self.connect_timeout = connect_timeout
        self.tools: list[Tool] = []
        self.last_error: str | None = None
        self.connects = 0  # how many times a connection was opened (1 + reconnects)
        self._client: Client | None = None
        self._ready = asyncio.Event()  # set while a connection is usable
        self._reconnect = asyncio.Event()  # set to ask the supervisor for a new connection
        self._stopping = False
        self._supervisor: asyncio.Task | None = None

    # --- Lifecycle ----------------------------------------------------------------------------
    async def start(self) -> bool:
        """Start the supervisor and wait (bounded) for the first connection. Returns whether
        it connected; the app starts either way and reports "degraded" until it does."""
        self._supervisor = asyncio.create_task(self._supervise(), name="mcp-supervisor")
        return await self._wait_ready()

    async def stop(self) -> None:
        self._stopping = True
        self._reconnect.set()
        if self._supervisor:
            await self._supervisor

    async def _supervise(self) -> None:
        """Owns the connection: open it, hold it until asked to reconnect, repeat."""
        while not self._stopping:
            try:
                started = time.perf_counter()
                async with Client(self.server) as client:
                    self.tools = (await client.list_tools()).tools
                    self._client, self.last_error = client, None
                    self.connects += 1
                    self._ready.set()
                    log.info(
                        "MCP connected in %.0f ms: %d tools",
                        (time.perf_counter() - started) * 1000,
                        len(self.tools),
                    )
                    await self._reconnect.wait()
            except Exception as e:  # a dead server surfaces here, often as an ExceptionGroup
                self.last_error = f"{type(e).__name__}: {e}"
                log.warning("MCP connection failed: %s", self.last_error)
            finally:
                self._client = None
                self._ready.clear()
                self._reconnect.clear()
            if not self._stopping:
                await asyncio.sleep(RECONNECT_DELAY_SECONDS)

    async def _wait_ready(self) -> bool:
        try:
            await asyncio.wait_for(self._ready.wait(), self.connect_timeout)
            return True
        except TimeoutError:
            return False

    def _request_reconnect(self, client: Client) -> None:
        if self._client is client:  # only once per dead connection, however many callers
            self._ready.clear()
            self._reconnect.set()

    # --- Calls --------------------------------------------------------------------------------
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolCallResult:
        started = time.perf_counter()

        def result(ok: bool, content: dict | None, error: str | None, attempts: int):
            ms = round((time.perf_counter() - started) * 1000)
            return ToolCallResult(name, ok, content, error, ms, attempts)

        error = "MCP server unavailable"
        for attempt in (1, 2):
            if not await self._wait_ready():
                return result(False, None, f"MCP_UNAVAILABLE: {self.last_error or error}", attempt)
            client = self._client
            try:
                # Our own timeout: in mcp 2.3 the SDK's read_timeout_seconds isn't enforced for
                # tool calls (measured). Cancelling a call leaves the connection usable.
                response = await asyncio.wait_for(
                    client.call_tool(name, arguments), self.tool_timeout
                )
            except TimeoutError:
                error = f"MCP_TIMEOUT: {name} took longer than {self.tool_timeout:g} s"
                log.warning("%s attempt %d: %s", name, attempt, error)
                continue
            except MCPError as e:
                error = f"MCP_ERROR: {e.message}"
                if e.code != CONNECTION_CLOSED:
                    return result(False, None, error, attempt)  # not worth retrying
                self._request_reconnect(client)
                log.warning("%s attempt %d: connection closed, reconnecting", name, attempt)
                continue
            except Exception as e:  # e.g. writing to a pipe that just closed
                error = f"MCP_ERROR: {type(e).__name__}: {e}"
                self._request_reconnect(client)
                continue

            content = response.structured_content
            if response.is_error:  # the SDK rejected the arguments, or the tool crashed
                text = " ".join(c.text for c in response.content if hasattr(c, "text"))
                return result(False, content, f"TOOL_ERROR: {text}", attempt)
            tool_error = (content or {}).get("error")
            if tool_error:
                return result(
                    False, content, f"{tool_error['code']}: {tool_error['message']}", attempt
                )
            return result(True, content, None, attempt)
        return result(False, None, error, 2)

    async def health(self) -> dict[str, Any]:
        """For GET /health. An uncached list_tools is the liveness check (ping was removed
        from the protocol in 2026-07-28)."""
        client = self._client
        connected = False
        if client is not None:
            try:
                await asyncio.wait_for(client.list_tools(cache_mode="bypass"), 5)
                connected = True
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                self._request_reconnect(client)
        return {
            "status": "ok" if connected else "degraded",
            "connected": connected,
            "tools": [t.name for t in self.tools],
            "connects": self.connects,
            "last_error": None if connected else self.last_error,
        }
