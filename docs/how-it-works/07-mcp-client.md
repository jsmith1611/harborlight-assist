# Step 7: The MCP client: how the app connects to its tools and recovers

**In one sentence:** when the app starts, it launches the MCP server as a child process, keeps
one connection to it open, discovers the 8 tools, and calls them for the agent. If the server
dies or a call hangs, the client reconnects or retries once, and otherwise reports a clear
failure instead of hanging.

Code: [`agent/mcp_client.py`](../../agent/mcp_client.py) · tests:
[`tests/test_mcp_client.py`](../../tests/test_mcp_client.py) · background:
[`scripts/spikes/mcp_stdio/FINDINGS.md`](../../scripts/spikes/mcp_stdio/FINDINGS.md)

## What it does

```python
mcp = McpConnection()
await mcp.start()            # spawn `python -m mcp_server.server`, connect, list_tools (≈3.5 s)
mcp.tools                    # the 8 tools with their schemas, discovered, not hard-coded
await mcp.call_tool("check_pto_balance", {"employee_id": "E1007"})
    # → ToolCallResult(ok=True, content={...}, error=None, duration_ms=12, attempts=1)
await mcp.health()           # {"status": "ok", "connected": True, "tools": [...], ...}
```

Every call returns a `ToolCallResult`, success or not: `ok`, the tool's JSON `content`, an `error`
string like `"EMPLOYEE_NOT_FOUND: No employee E9999..."`, `duration_ms` and `attempts`. The agent
never has to catch exceptions from the tool layer, and the trace (R-4.3) can record all of it.

## One long-lived connection, owned by a supervisor

Opening a connection costs about 3.5 s (starting Python, loading Chroma and fastembed). A call on an
open connection costs about 12 ms, and the first search about 0.5 s while the model loads. So the
app opens **one** connection at startup and shares it across requests.

The spike found a constraint: the connection must be opened and closed **in the same async task**.
So a background **supervisor** task owns it:

```
supervisor task:  loop: open connection → list_tools → "ready" → wait for a reconnect request
request handlers: wait until "ready" → call_tool → on a dead connection, ask for a reconnect
```

## Failure handling (R-4.4)

| What goes wrong | What the client does | What the agent gets |
|---|---|---|
| A tool returns an error (`EMPLOYEE_NOT_FOUND`) | nothing: the same call would fail the same way | `ok=False`, the code and message, `attempts=1` |
| The SDK rejects the arguments (`k: 50`) | nothing, for the same reason | `TOOL_ERROR: ...validation message` |
| **The server process dies** | the call fails with `CONNECTION_CLOSED`; asks the supervisor to reconnect, waits, retries once | normally success with `attempts=2` |
| A call takes over 20 s | cancels it and retries once on the same connection | `MCP_TIMEOUT` if both attempts time out |
| The server can't start at all | waits at most the connect timeout (60 s) | `MCP_UNAVAILABLE`; `/health` says `degraded` |

**Found while testing:** in mcp 2.3 the SDK's own `read_timeout_seconds` isn't enforced for tool
calls. A 1 ms timeout still let a 20 ms call finish. So the client uses `asyncio.wait_for`, and a
check confirmed that cancelling a call leaves the connection usable.

**Health check:** `ping` was removed in protocol 2026-07-28, so `health()` makes an *uncached*
`list_tools` call (about 2 ms). If that fails, health reports `degraded` and asks for a reconnect,
so the next request usually finds a fresh connection.

## Least privilege

The server gets only the settings it reads (`INDEX_DIR`, `REFERENCE_DATE`, `RUNTIME_DIR`, …) plus
the operating system basics. **The LLM API key is never passed to it.** The tools don't need it,
so a bug or injection in tool code can't leak it. A test checks this.

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| One shared connection | Startup is 3.5 s, a call 12 ms | A connection per request: 3.5 s added to every answer |
| Supervisor task owns the connection | anyio requires open and close in the same task (spike finding) | Opening in request handlers: crashes on close |
| Retry only transport failures and timeouts, once | Tool errors are deterministic; one retry covers a crash or a blip | Retry everything: wastes the 8-step budget on errors that will repeat |
| Our own timeout (`asyncio.wait_for`) | The SDK's isn't enforced for tool calls (measured) | Trusting the SDK: a hung tool would hang the request |
| Result object instead of exceptions | The agent and trace handle success and failure the same way | Exceptions: every caller needs try/except |
| Minimal server environment | Least privilege: no API keys in the tool process | Inherit everything (the default for many launchers) |

## How we know it works

`pytest tests/test_mcp_client.py` (8 tests, each with its own real server):
- the 8 tools are discovered; a call succeeds on the first attempt; health is ok
- a tool error and a schema rejection come back at once, without a retry
- **the server process is killed** (found by a unique tag on its command line): the next call
  reconnects and succeeds on attempt 2, and health is ok again
- health notices a dead server (`degraded`), and the next call recovers
- a call over the timeout is retried once, then reported as `MCP_TIMEOUT`
- a server that can't start fails fast with `MCP_UNAVAILABLE` and `degraded` health
- the LLM API key isn't in the server's environment

After the test run, no server processes are left behind (checked).

## Questions you might be asked

- **What if the server crashes during the demo?** The next call reconnects (about 4 s) and
  retries. The user sees a slower answer, not an error. `/health` shows `connects: 2`.
- **Why not HTTP between the app and server?** One process tree on one Render service, no port
  and no auth to manage. An HTTP transport (`MCP_TRANSPORT=http`, R-7.2) is not built: adding it
  would mean a second way to start the server and a change to how this client connects.
