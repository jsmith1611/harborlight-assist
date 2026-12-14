# Spike: MCP over stdio (2026-12-14)

Throwaway proof that the Phase 3–4 design works on Windows with `mcp` 2.3.0, Python 3.12.10,
FastAPI 0.168, uvicorn 0.57. Not the real implementation. Kept as a reference.

| File | What it proves |
|---|---|
| `server.py` | `MCPServer` with a pydantic-typed tool (structured output) and a tool that raises |
| `client.py` | Standalone `mcp.Client` over stdio: discovery, calls, errors, concurrency |
| `app.py` | One long-lived session opened in the FastAPI lifespan, used from request handlers |

Run: `python scripts/spikes/mcp_stdio/client.py` and
`uvicorn scripts.spikes.mcp_stdio.app:app --port 8765` (then `/health`, `/ping/E1001`).

## Results

| Check | Result |
|---|---|
| Startup (spawn + handshake) | ~1.3 s standalone, ~1.3–1.6 s in the lifespan. Negotiated protocol `2026-07-28` |
| `list_tools` | Works. Input schemas come from type hints. Pydantic return types give an `output_schema` |
| Good call | `structured_content` holds the pydantic model as JSON. ~90 ms first call, then a few ms |
| Domain error returned as data | `is_error=False`, `structured_content.error = {code, message}`. This is the R-5.3 pattern |
| Tool raises | `is_error=True`, text `"Error executing tool explode"`. Traceback goes to server stderr only. Transport survives |
| Bad argument types | `is_error=True` with the pydantic validation message. Transport survives |
| 10 concurrent calls on one session | All OK in ~20 ms. Also 10 parallel HTTP requests under uvicorn: all 200 |
| Real uvicorn on Windows | Works. The default event loop can spawn the subprocess |
| MCP server killed mid-run | uvicorn stays up. Every later call fails fast with `MCPError(-32000, "Connection closed")`. No hang |
| uvicorn killed | The MCP child sees stdin close and exits. No orphan processes |

## Things that change the design

1. **FastMCP is now `MCPServer`** (`from mcp.server.mcpserver import MCPServer`). `mcp.server.fastmcp`
   raises on import. The client is `mcp.Client(StdioServerParameters(...))`, an async context manager.
2. **`ping` no longer exists** in protocol `2026-07-28`. It returns "Method not found". Use
   `client.list_tools(cache_mode="bypass")` as the health check (~2 ms).
3. **A dead session never recovers by itself.** Phase 4 needs a reconnect supervisor. Catch `MCPError`
   with code -32000, open a new `Client`, and retry the call once (R-4.4). `/health` should report
   `degraded` until the new session is up.
4. **`list_tools` is cached by default** (`CacheConfig`). That's fine for schema discovery, but the
   health check must bypass the cache.
5. **An exception escaping `async with Client(...)` comes out as an `ExceptionGroup`** (anyio task
   groups). Handle errors inside the block. In the app, request handlers run outside the lifespan
   task, so their errors don't tear down the session.
6. **Server logging must go to stderr.** stdout carries JSON-RPC.
7. **On Windows, `.venv\Scripts\python.exe` is a launcher stub**, so each spawn is two processes
   (launcher + real interpreter). Kill the process tree (`taskkill /T`). On Linux/Render this
   doesn't happen.
