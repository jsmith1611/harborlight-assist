"""Graceful failures (SPEC R-4.4), each with a test.

MCP server down or a tool unreachable → fixed message, or the answer plus a clear notice
Unknown employee ID / no employee     → the error reaches the LLM; no crash, no lookup
Too little policy evidence            → empty search reaches the LLM as "no passages"
Ambiguous request                     → tests/test_precheck.py
LLM provider error or rate limit      → tests/test_agent_loop.py and test_precheck.py
"""

import json

from agent.loop import OUTAGE_NOTICE, TOOLS_UNAVAILABLE_ANSWER, run_agent
from agent.mcp_client import McpConnection, ToolCallResult
from agent.tracelog import log_turn
from tests.agent_fakes import FakeMcp, ScriptedLlm, call

SEARCH = {
    "error": None,
    "results": [{"citation": "[POL-PTO-001 §Requesting PTO › Notice and approval]", "score": 0.8}],
}


def unreachable(name):
    return ToolCallResult(name, False, None, "MCP_UNAVAILABLE: server exited", 30, 2)


# --- MCP server down --------------------------------------------------------------------------


async def test_a_server_that_never_connected_gets_a_fixed_message_and_no_llm_call():
    mcp = FakeMcp({})
    mcp.last_error = "FileNotFoundError: python"
    llm = ScriptedLlm()
    result = await run_agent("How much notice for PTO?", "E1007", llm, mcp)
    assert result.answer == TOOLS_UNAVAILABLE_ANSWER and result.stopped == "tools_unavailable"
    assert llm.requests == [] and llm.precheck_requests == [] and result.llm_calls == 0
    assert "MCP unavailable: FileNotFoundError" in result.trace.as_list()[0]["error"]


async def test_an_unreachable_tool_adds_a_notice_whatever_the_llm_says():
    mcp = FakeMcp(
        {"search_policy_documents": SEARCH, "check_pto_balance": unreachable("check_pto_balance")}
    )
    llm = ScriptedLlm(
        [call("search_policy_documents", query="PTO"), call("check_pto_balance", "c2")],
        "You need 3 business days' notice [POL-PTO-001 §Requesting PTO › Notice and approval].",
    )
    result = await run_agent("Notice and my balance?", "E1007", llm, mcp)
    assert result.answer.endswith(OUTAGE_NOTICE.format(tools="check_pto_balance"))
    assert result.answer.startswith("You need 3 business days' notice [POL-PTO-001")
    step = [s for s in result.trace.as_list() if s["type"] == "guardrail"][0]
    assert step == {
        "type": "guardrail",
        "output_summary": "outage notice added",
        "error": "check_pto_balance",
    }


async def test_a_tool_error_is_not_an_outage():
    not_found = {"error": {"code": "EMPLOYEE_NOT_FOUND", "message": "No employee E9999."}}
    mcp = FakeMcp({"search_policy_documents": SEARCH, "check_pto_balance": not_found})
    llm = ScriptedLlm([call("check_pto_balance", employee_id="E9999")], "I couldn't find you.")
    result = await run_agent("My balance?", "E9999", llm, mcp)
    assert "could not be reached" not in result.answer


async def test_a_server_that_dies_mid_question_still_gives_an_answer_with_a_notice(tmp_path):
    """Real server: kill it before the tool call; the client retries, then the loop adds the
    notice."""
    mcp = McpConnection()
    assert await mcp.start()
    await mcp.stop()  # the server is gone; the tool list from the first connection remains
    mcp.connect_timeout = 1  # each attempt waits this long for a connection that won't come
    llm = ScriptedLlm([call("check_pto_balance", employee_id="E1007")], "Here is what I know.")
    result = await run_agent("My balance?", "E1007", llm, mcp)
    assert "could not be reached (check_pto_balance)" in result.answer
    assert result.tool_results[0].error.startswith("MCP_UNAVAILABLE")


# --- employee ID ------------------------------------------------------------------------------


async def test_an_unknown_employee_id_reaches_the_llm_as_an_error(index_path, monkeypatch):
    monkeypatch.setenv("INDEX_DIR", str(index_path))
    monkeypatch.setenv("INDEX_COLLECTION", "test")
    llm = ScriptedLlm(
        [call("check_pto_balance", employee_id="E9999")],
        "I couldn't find employee E9999. Here is the general policy instead.",
    )
    mcp = McpConnection()
    assert await mcp.start()
    try:
        result = await run_agent("How much PTO do I have?", "E9999", llm, mcp)
    finally:
        await mcp.stop()
    sent = json.loads(llm.requests[1][0][-1]["content"])
    assert sent["error"]["code"] == "EMPLOYEE_NOT_FOUND"
    assert "E1001" not in json.dumps(sent)  # the error doesn't list valid IDs
    assert result.stopped == "answered" and "could not be reached" not in result.answer


async def test_with_no_employee_selected_employee_tools_are_refused():
    mcp = FakeMcp({"search_policy_documents": SEARCH, "check_pto_balance": {"error": None}})
    llm = ScriptedLlm(
        [call("check_pto_balance", employee_id="E1007")],
        "Please choose your profile; meanwhile, the general policy is...",
    )
    await run_agent("How much PTO do I have?", None, llm, mcp)
    assert mcp.calls == []
    assert "No employee is selected" in llm.requests[1][0][-1]["content"]


# --- too little evidence ----------------------------------------------------------------------


async def test_an_empty_search_reaches_the_llm_and_the_trace():
    empty = {"error": None, "results": []}
    llm = ScriptedLlm(
        [call("search_policy_documents", query="pet insurance")],
        "The policies don't cover pet insurance. Please contact People Operations.",
    )
    result = await run_agent(
        "Is pet insurance covered?", "E1007", llm, FakeMcp({"search_policy_documents": empty})
    )
    summaries = [s.get("output_summary") for s in result.trace.as_list()]
    assert "no passages above the relevance threshold" in summaries
    assert json.loads(llm.requests[1][0][-1]["content"]) == empty


# --- the trace log ----------------------------------------------------------------------------


async def test_the_trace_log_has_one_line_per_question_and_no_tokens(tmp_path, monkeypatch):
    log_file = tmp_path / "traces.jsonl"
    monkeypatch.setenv("TRACE_LOG", str(log_file))
    preview = {
        "error": None,
        "status": "preview",
        "preview": {"summary": "PTO"},
        "confirmation_token": "SECRET-TOKEN",
    }
    mcp = FakeMcp({"search_policy_documents": SEARCH, "create_mock_hr_ticket": preview})
    llm = ScriptedLlm(
        [call("search_policy_documents", query="PTO"), call("create_mock_hr_ticket", "c2")],
        "Confirm the preview below.",
    )
    result = await run_agent("Open a ticket.", "E1007", llm, mcp)
    log_turn(result, "Open a ticket.", "E1007", duration_ms=1234)
    log_turn(result, "Open a ticket.", "E1007", duration_ms=1234)

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    record = json.loads(lines[0])
    assert record["kind"] == "turn" and record["question"] == "Open a ticket."
    assert record["duration_ms"] == 1234 and record["pending_action"] == {"summary": "PTO"}
    assert [t["name"] for t in record["tool_outputs"]] == [
        "search_policy_documents",
        "create_mock_hr_ticket",
    ]
    assert record["precheck"]["actions"] == []
    assert "SECRET-TOKEN" not in log_file.read_text(encoding="utf-8")
    # The agent's own copy is untouched: the app still needs the token for Confirm.
    assert result.pending_action.confirmation_token == "SECRET-TOKEN"


async def test_an_empty_trace_log_setting_turns_logging_off(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACE_LOG", "")
    monkeypatch.chdir(tmp_path)
    llm = ScriptedLlm("Hi.")
    result = await run_agent("hi", "E1007", llm, FakeMcp({"search_policy_documents": SEARCH}))
    assert log_turn(result, "hi", "E1007", duration_ms=1)["answer"] == "Hi."
    assert list(tmp_path.iterdir()) == []


async def test_a_failed_log_write_does_not_break_the_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACE_LOG", str(tmp_path))  # a directory: opening it fails
    llm = ScriptedLlm("Hi.")
    result = await run_agent("hi", "E1007", llm, FakeMcp({"search_policy_documents": SEARCH}))
    assert log_turn(result, "hi", "E1007", duration_ms=1)["answer"] == "Hi."


def test_confirm_and_cancel_are_logged_too(tmp_path, monkeypatch):
    from agent.actions import ActionOutcome
    from agent.tracelog import log_action

    monkeypatch.setenv("TRACE_LOG", str(tmp_path / "t.jsonl"))
    log_action(ActionOutcome(status="cancelled", message="Cancelled."), "abc", "E1007")
    record = json.loads((tmp_path / "t.jsonl").read_text(encoding="utf-8"))
    assert record["kind"] == "action" and record["status"] == "cancelled"
    assert record["action_id"] == "abc" and record["ts"].endswith("Z")
