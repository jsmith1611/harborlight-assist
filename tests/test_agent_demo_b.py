"""Demo B end to end with the real MCP server and a scripted LLM playing the gold sequence
(SPEC §Demo task B): policy search → compliance check → balance → email draft → ticket preview,
then the user's Confirm creates HR-1006."""

import json

from agent.actions import PendingActions
from agent.loop import run_agent
from agent.mcp_client import McpConnection
from tests.agent_fakes import ScriptedLlm, call


async def test_demo_b_sequence(index_path, tmp_path, monkeypatch):
    monkeypatch.setenv("INDEX_DIR", str(index_path))
    monkeypatch.setenv("INDEX_COLLECTION", "test")
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))
    llm = ScriptedLlm(
        [
            call(
                "search_policy_documents",
                "s",
                query="PTO notice period and manager approval",
                category="pto",
            ),
            call(
                "check_policy_compliance",
                "a",
                employee_id="E1007",
                request_type="pto",
                details={"start_date": "2027-01-13", "end_date": "2027-01-15"},
            ),
            call("check_pto_balance", "b", employee_id="E1007"),
        ],
        [
            call(
                "draft_hr_email",
                "c",
                employee_id="E1007",
                recipient="manager",
                subject="PTO request: 13-15 January",
                purpose="I'd like to take PTO from 13 to 15 January.",
            ),
            call(
                "create_mock_hr_ticket",
                "d",
                employee_id="E1007",
                category="pto",
                summary="PTO 2027-01-13 to 2027-01-15",
            ),
        ],
        "Yes, you can take 13-15 January off. Confirm the ticket preview below.",
    )
    mcp = McpConnection()
    assert await mcp.start()
    try:
        result = await run_agent("Can I take next Wed to Fri off?", "E1007", llm, mcp)
        assert not (tmp_path / "tickets.json").exists()  # nothing created without Confirm
        actions = PendingActions()
        action_id = actions.add(result.pending_action, "E1007")
        confirmed = await actions.confirm(action_id, "E1007", mcp)  # the user clicks Confirm
    finally:
        await mcp.stop()

    steps = [(s["type"], s.get("tool"), s.get("output_summary")) for s in result.trace.as_list()]
    top_hit = result.tool_results[0].content["results"][0]["citation"]
    assert top_hit.startswith("[POL-PTO-001")
    assert steps == [
        ("plan", None, "search query: Can I take next Wed to Fri off?"),
        ("tool_call", "search_policy_documents", None),
        ("tool_result", "search_policy_documents", steps[2][2]),
        ("tool_call", "check_policy_compliance", None),
        ("tool_result", "check_policy_compliance", "allowed"),
        ("tool_call", "check_pto_balance", None),
        ("tool_result", "check_pto_balance", "6.67 days available"),
        ("tool_call", "draft_hr_email", None),
        ("tool_result", "draft_hr_email", "draft to Casey Morgan (not sent)"),
        ("tool_call", "create_mock_hr_ticket", None),
        ("tool_result", "create_mock_hr_ticket", "preview shown; waiting for the user to confirm"),
        ("final", None, f"answer, {len(result.answer)} characters"),
    ]
    assert all(r.ok for r in result.tool_results)
    assert result.pending_action.preview["summary"] == "PTO 2027-01-13 to 2027-01-15"
    assert confirmed.status == "created" and confirmed.ticket["ticket_id"] == "HR-1006"
    saved = json.loads((tmp_path / "tickets.json").read_text(encoding="utf-8"))
    assert [(x["ticket_id"], x["summary"]) for x in saved["tickets"]] == [
        ("HR-1006", "PTO 2027-01-13 to 2027-01-15")
    ]
