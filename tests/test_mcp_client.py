"""The app's MCP client against the real server: discovery, calls, timeouts, recovery (R-4.4).

Each test starts its own server with a unique tag on its command line, so a test can kill
exactly that server process (and, on Windows, the venv launcher in front of it).
"""

import os
import subprocess
import sys
import uuid

import pytest
from mcp.client.stdio import StdioServerParameters

from agent.mcp_client import McpConnection, server_environment
from rag.parsers import REPO_ROOT


@pytest.fixture
def tag():
    return f"test-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def server(index_path, tmp_path, tag, monkeypatch):
    monkeypatch.setenv("INDEX_DIR", str(index_path))
    monkeypatch.setenv("INDEX_COLLECTION", "test")
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server", tag],  # the tag is ignored by the server
        cwd=str(REPO_ROOT),
        env=server_environment(),
    )


def kill_server(tag):
    if os.name == "nt":
        # $PID: this PowerShell's own command line contains the tag too.
        script = (
            "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "
            f"'*{tag}*' -and $_.ProcessId -ne $PID }} | ForEach-Object {{ "
            "Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    else:
        subprocess.run(["pkill", "-f", tag], check=False)


@pytest.fixture
async def mcp(server):
    connection = McpConnection(server, connect_timeout=60)
    assert await connection.start()
    yield connection
    await connection.stop()


async def test_tools_are_discovered_and_called(mcp):
    assert len(mcp.tools) == 8
    result = await mcp.call_tool("check_pto_balance", {"employee_id": "E1007"})
    assert result.ok and result.attempts == 1
    assert result.content["balance"]["available_days"] == 6.67
    assert (await mcp.health())["status"] == "ok"


async def test_a_tool_error_is_returned_without_retrying(mcp):
    result = await mcp.call_tool("check_pto_balance", {"employee_id": "E9999"})
    assert not result.ok and result.attempts == 1
    assert result.error.startswith("EMPLOYEE_NOT_FOUND")
    assert result.content["error"]["code"] == "EMPLOYEE_NOT_FOUND"  # the LLM sees the details


async def test_arguments_the_schema_rejects_are_a_tool_error(mcp):
    result = await mcp.call_tool("search_policy_documents", {"query": "PTO", "k": 50})
    assert not result.ok and result.error.startswith("TOOL_ERROR") and result.attempts == 1


async def test_reconnects_after_the_server_dies(mcp, tag):
    kill_server(tag)
    result = await mcp.call_tool("lookup_employee_profile", {"employee_id": "E1004"})
    assert result.ok, result.error
    assert result.attempts == 2  # first attempt hit the dead connection
    assert mcp.connects == 2
    assert (await mcp.health())["status"] == "ok"


async def test_health_notices_a_dead_server_and_recovers(mcp, tag):
    kill_server(tag)
    assert (await mcp.health())["status"] == "degraded"
    result = await mcp.call_tool("check_pto_balance", {"employee_id": "E1007"})
    assert result.ok and (await mcp.health())["status"] == "ok"


async def test_a_slow_call_times_out_and_is_retried_once(server):
    connection = McpConnection(server, tool_timeout=0.001)  # nothing finishes in 1 ms
    try:
        await connection.start()
        result = await connection.call_tool("check_pto_balance", {"employee_id": "E1007"})
        assert not result.ok and result.error.startswith("MCP_TIMEOUT")
        assert result.attempts == 2
    finally:
        await connection.stop()


async def test_an_unreachable_server_fails_fast_without_hanging():
    broken = StdioServerParameters(command=sys.executable, args=["-c", "raise SystemExit(1)"])
    connection = McpConnection(broken, connect_timeout=3)
    try:
        assert await connection.start() is False
        result = await connection.call_tool("check_pto_balance", {"employee_id": "E1007"})
        assert not result.ok and result.error.startswith("MCP_UNAVAILABLE")
        health = await connection.health()
        assert health["status"] == "degraded" and health["last_error"]
    finally:
        await connection.stop()


def test_secrets_are_not_passed_to_the_server(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secret")
    monkeypatch.setenv("REFERENCE_DATE", "2027-01-06")
    env = server_environment()
    assert "GROQ_API_KEY" not in env
    assert env["REFERENCE_DATE"] == "2027-01-06"
