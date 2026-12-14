"""Spike: standalone MCP client that launches the spike server as a stdio subprocess.

Usage:  python scripts/spikes/mcp_stdio/client.py
Checks: startup, list_tools (schemas), a good call, a structured error, an unhandled
exception, bad argument types, and concurrent calls over one session.
"""

import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError

SERVER = Path(__file__).with_name("server.py")
PARAMS = StdioServerParameters(command=sys.executable, args=[str(SERVER)])


def show(label: str, result) -> None:
    text = [c.text for c in result.content if getattr(c, "text", None)]
    print(f"  {label}: is_error={result.is_error}")
    print(f"    structured: {json.dumps(result.structured_content)}")
    print(f"    text: {text}")


async def main() -> int:
    t0 = time.perf_counter()
    async with Client(PARAMS, read_timeout_seconds=10) as client:
        print(
            f"connected in {(time.perf_counter() - t0) * 1000:.0f} ms "
            f"(protocol {client.protocol_version}, server {client.server_info})"
        )

        tools = (await client.list_tools()).tools
        print(f"list_tools -> {[t.name for t in tools]}")
        for t in tools:
            print(f"  {t.name} input_schema={json.dumps(t.input_schema)}")
            print(f"  {t.name} output_schema={'yes' if t.output_schema else 'no'}")

        t1 = time.perf_counter()
        show(
            "good call E1001", await client.call_tool("check_pto_balance", {"employee_id": "E1001"})
        )
        print(f"    took {(time.perf_counter() - t1) * 1000:.0f} ms")
        show("unknown E9999", await client.call_tool("check_pto_balance", {"employee_id": "E9999"}))
        show("raises", await client.call_tool("explode", {"reason": "test"}))
        show("bad args", await client.call_tool("check_pto_balance", {"employee_id": 123, "x": 1}))

        t2 = time.perf_counter()
        results = await asyncio.gather(
            *[
                client.call_tool("check_pto_balance", {"employee_id": eid})
                for eid in ["E1001", "E1007"] * 5
            ]
        )
        ok = all(not r.is_error for r in results)
        print(f"10 concurrent calls: all ok={ok} in {(time.perf_counter() - t2) * 1000:.0f} ms")

        # ping was removed in protocol 2026-07-28; check the session survives the MCPError
        try:
            await client.send_ping()
        except MCPError as exc:
            print(f"ping -> MCPError {exc!r} (expected on 2026-07-28)")
        t3 = time.perf_counter()
        n = len((await client.list_tools(cache_mode="bypass")).tools)
        ms = (time.perf_counter() - t3) * 1000
        print(f"health via list_tools(bypass): {n} tools in {ms:.0f} ms")
        r = await client.call_tool("check_pto_balance", {"employee_id": "E1007"})
        print(f"call after MCPError: is_error={r.is_error} -> session still usable")
    print("session closed cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
