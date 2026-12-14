"""The MCP server over real stdio, the way the agent will use it (R-5.1, R-5.3).

Starts `python -m mcp_server.server` as a subprocess, discovers its tools with list_tools and
calls them by name. Nothing here imports tool code directly.
"""

import os
import sys

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from mcp_server import server as server_module
from mcp_server.errors import ErrorCode
from rag.parsers import REPO_ROOT

EXPECTED_TOOLS = {
    "search_policy_documents",
    "get_policy_section",
    "lookup_employee_profile",
    "check_pto_balance",
    "lookup_benefits_status",
    "check_policy_compliance",
    "draft_hr_email",
    "create_mock_hr_ticket",
}


@pytest.fixture
def params(index_path, tmp_path):
    env = {
        **os.environ,
        "INDEX_DIR": str(index_path),
        "INDEX_COLLECTION": "test",
        "RUNTIME_DIR": str(tmp_path),  # mock tickets go here, not to the project's runtime/
    }
    return StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_server.server"], cwd=str(REPO_ROOT), env=env
    )


async def test_tools_are_discovered_and_called_over_stdio(params):
    async with Client(params, read_timeout_seconds=60) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == EXPECTED_TOOLS  # grows as each step adds tools
        search = tools["search_policy_documents"]
        assert search.input_schema["required"] == ["query"]
        assert "remote_work" in str(search.input_schema["properties"]["category"])
        assert search.output_schema is not None
        assert search.annotations.read_only_hint is True

        result = await client.call_tool(
            "search_policy_documents", {"query": "How many PTO days can I carry over?"}
        )
        assert not result.is_error
        top = result.structured_content["results"][0]
        assert top["citation"] == "[POL-PTO-001 §Accrual › Carryover]"

        # A domain error comes back as data the LLM can read, not as a failure.
        result = await client.call_tool("get_policy_section", {"doc_id": "POL-XYZ-999"})
        assert not result.is_error
        assert result.structured_content["error"]["code"] == "DOC_NOT_FOUND"

        # Arguments that break the schema are rejected by the SDK; the session survives.
        result = await client.call_tool("search_policy_documents", {"query": "PTO", "k": 50})
        assert result.is_error
        result = await client.call_tool("get_policy_section", {"doc_id": "POL-PTO-001"})
        assert not result.is_error and result.structured_content["outline"]

        result = await client.call_tool("lookup_employee_profile", {"employee_id": "E1001"})
        assert result.structured_content["employee"]["name"] == "Evelyn Marsh"
        result = await client.call_tool("check_pto_balance", {"employee_id": "E9999"})
        assert result.structured_content["error"]["code"] == "EMPLOYEE_NOT_FOUND"

        # Demo A over the protocol: dates go in and come back as JSON strings.
        result = await client.call_tool(
            "check_policy_compliance",
            {
                "employee_id": "E1004",
                "request_type": "remote_work",
                "details": {"start_date": "2027-02-01", "end_date": "2027-03-14", "country": "PT"},
            },
        )
        content = result.structured_content
        assert content["outcome"] == "needs_exception"
        assert {d["by"] for d in content["deadlines"]} == {"2027-01-07", "2027-01-22"}

        # Demo B's ticket: preview, refused without the token, created with it.
        ticket = {"employee_id": "E1007", "category": "pto", "summary": "PTO 2027-01-13 to 15"}
        preview = await client.call_tool("create_mock_hr_ticket", ticket)
        token = preview.structured_content["confirmation_token"]
        refused = await client.call_tool("create_mock_hr_ticket", {**ticket, "confirm": True})
        assert refused.structured_content["error"]["code"] == "CONFIRMATION_REQUIRED"
        created = await client.call_tool(
            "create_mock_hr_ticket", {**ticket, "confirm": True, "confirmation_token": token}
        )
        assert created.structured_content["ticket"]["ticket_id"] == "HR-1006"
        assert tools["create_mock_hr_ticket"].annotations.read_only_hint is False


async def test_an_unexpected_exception_becomes_internal_error(monkeypatch):
    """The never-raise rule: a bug in tool code returns INTERNAL_ERROR, not a crash."""

    def broken(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(server_module.policies, "search", broken)
    result = await server_module.server.call_tool("search_policy_documents", {"query": "PTO"})
    assert not result.is_error
    assert result.structured_content["error"]["code"] == ErrorCode.INTERNAL_ERROR
    assert "bug" not in result.structured_content["error"]["message"]  # details stay in logs
