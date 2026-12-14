"""Spike: long-lived MCP stdio session opened in the FastAPI lifespan (the Phase 4 pattern).

Usage:  uvicorn scripts.spikes.mcp_stdio.app:app --port 8765
        then GET /health and GET /ping/E1001
"""

import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from mcp import Client
from mcp.client.stdio import StdioServerParameters

SERVER = Path(__file__).with_name("server.py")


@asynccontextmanager
async def lifespan(app: FastAPI):
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    t0 = time.perf_counter()
    # One session for the app's whole life; entered and exited in the lifespan task.
    async with Client(params, read_timeout_seconds=10) as client:
        app.state.mcp = client
        app.state.tools = [t.name for t in (await client.list_tools()).tools]
        app.state.mcp_startup_ms = round((time.perf_counter() - t0) * 1000)
        yield
    app.state.mcp = None


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health(request: Request):
    client = request.app.state.mcp
    try:
        # ping is gone in protocol 2026-07-28; an uncached tools/list is the liveness check
        await client.list_tools(cache_mode="bypass")
        connected = True
    except Exception as exc:  # noqa: BLE001 - spike: report anything
        connected = f"error: {exc!r}"
    return {
        "mcp": {"connected": connected, "tools": request.app.state.tools},
        "mcp_startup_ms": request.app.state.mcp_startup_ms,
    }


@app.get("/ping/{employee_id}")
async def ping(employee_id: str, request: Request):
    t0 = time.perf_counter()
    result = await request.app.state.mcp.call_tool(
        "check_pto_balance", {"employee_id": employee_id}
    )
    return {
        "is_error": result.is_error,
        "structured": result.structured_content,
        "ms": round((time.perf_counter() - t0) * 1000),
    }
