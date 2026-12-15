"""The agent loop with a scripted LLM: tool calls, limits, the ticket gate, failures."""

import json

from agent.llm import LlmError, LlmReply
from agent.loop import MAX_TOOL_CALLS, run_agent
from agent.mcp_client import ToolCallResult
from agent.tools import to_llm_tools
from tests.agent_fakes import FakeMcp, ScriptedLlm, call, tool

BALANCE = {"error": None, "balance": {"eligible": True, "available_days": 6.67}}
PREVIEW = {
    "error": None,
    "status": "preview",
    "preview": {"employee_id": "E1007", "category": "pto", "summary": "PTO", "priority": "normal"},
    "confirmation_token": "SECRET-TOKEN",
    "message": "Nothing has been created.",
}


def tool_messages(messages):
    return [json.loads(m["content"]) for m in messages if m["role"] == "tool"]


async def test_answer_without_tools():
    llm = ScriptedLlm("Hello! Ask me about HR policy.")
    result = await run_agent("hi", "E1007", llm, FakeMcp({"check_pto_balance": BALANCE}))
    assert result.answer == "Hello! Ask me about HR policy."
    assert [s["type"] for s in result.trace.as_list()] == ["plan", "final"]
    system = llm.requests[0][0][0]["content"]
    assert "Wednesday 6 January 2027" in system and "E1007" in system


async def test_tool_result_is_fed_back_to_the_llm():
    llm = ScriptedLlm([call("check_pto_balance", employee_id="E1007")], "You have 6.67 days.")
    mcp = FakeMcp({"check_pto_balance": BALANCE})
    result = await run_agent("How much PTO do I have?", "E1007", llm, mcp)
    assert mcp.calls == [("check_pto_balance", {"employee_id": "E1007"})]
    second_request = llm.requests[1][0]
    assert tool_messages(second_request) == [BALANCE]
    assert second_request[-2]["tool_calls"][0]["function"]["name"] == "check_pto_balance"
    steps = result.trace.as_list()
    assert [s["type"] for s in steps] == ["plan", "tool_call", "tool_result", "final"]
    assert steps[2]["output_summary"] == "6.67 days available"
    assert result.answer == "You have 6.67 days." and result.llm_calls == 3  # with pre-check


async def test_several_tool_calls_in_one_reply():
    llm = ScriptedLlm(
        [
            call("check_pto_balance", "a", employee_id="E1007"),
            call("lookup_benefits_status", "b", employee_id="E1007"),
        ],
        "Done.",
    )
    mcp = FakeMcp(
        {
            "check_pto_balance": BALANCE,
            "lookup_benefits_status": {"benefits": {"eligibility": "full"}},
        }
    )
    await run_agent("PTO and benefits?", "E1007", llm, mcp)
    assert [name for name, _ in mcp.calls] == ["check_pto_balance", "lookup_benefits_status"]
    ids = [m["tool_call_id"] for m in llm.requests[1][0] if m["role"] == "tool"]
    assert ids == ["a", "b"]  # every tool call gets its own answer


async def test_invalid_json_and_unknown_tools_are_answered_with_errors():
    bad_json = call("check_pto_balance", "a")
    bad_json.arguments = "{not json"
    llm = ScriptedLlm([bad_json, call("send_email", "b")], "Sorry.")
    mcp = FakeMcp({"check_pto_balance": BALANCE})
    result = await run_agent("x", "E1007", llm, mcp)
    errors = [m["error"] for m in tool_messages(llm.requests[1][0])]
    assert "Invalid JSON" in errors[0] and "no tool named 'send_email'" in errors[1]
    assert mcp.calls == []  # neither reached the server
    assert result.answer == "Sorry."


async def test_at_most_eight_tool_calls_then_the_llm_must_answer():
    greedy = [[call("check_pto_balance", f"c{i}", employee_id="E1007")] for i in range(12)]
    llm = ScriptedLlm(*greedy[:MAX_TOOL_CALLS], "Here is what I found.")
    mcp = FakeMcp({"check_pto_balance": BALANCE})
    result = await run_agent("x", "E1007", llm, mcp)
    assert len(mcp.calls) == MAX_TOOL_CALLS
    last_messages, last_tools = llm.requests[-1]
    assert last_tools is None  # no tools offered once the budget is spent
    assert "limit of 8 tool calls" in last_messages[-1]["content"]
    assert result.stopped == "step_limit" and result.answer == "Here is what I found."


async def test_calls_beyond_the_limit_in_one_reply_are_refused():
    many = [call("check_pto_balance", f"c{i}", employee_id="E1007") for i in range(10)]
    llm = ScriptedLlm(many, "Answer.")
    mcp = FakeMcp({"check_pto_balance": BALANCE})
    await run_agent("x", "E1007", llm, mcp)
    assert len(mcp.calls) == MAX_TOOL_CALLS
    refused = [m for m in tool_messages(llm.requests[1][0]) if "limit" in str(m.get("error"))]
    assert len(refused) == 2


async def test_the_llm_cannot_create_a_ticket():
    """Even if the LLM sends confirm=true and a token, only a preview is requested, and the
    preview's token goes to pending_action, never to the LLM."""
    sneaky = call(
        "create_mock_hr_ticket",
        employee_id="E1007",
        category="pto",
        summary="PTO",
        confirm=True,
        confirmation_token="GUESSED",
    )
    llm = ScriptedLlm([sneaky], "I've prepared a ticket preview.")
    mcp = FakeMcp({"create_mock_hr_ticket": PREVIEW})
    result = await run_agent("file it", "E1007", llm, mcp)
    name, arguments = mcp.calls[0]
    assert arguments["confirm"] is False and "confirmation_token" not in arguments
    assert result.pending_action.confirmation_token == "SECRET-TOKEN"
    assert result.pending_action.arguments == {
        "employee_id": "E1007",
        "category": "pto",
        "summary": "PTO",
    }
    sent_to_llm = json.dumps(llm.requests[1][0])
    assert "SECRET-TOKEN" not in sent_to_llm
    assert "Confirm and Cancel buttons" in sent_to_llm


async def test_a_tool_failure_reaches_the_llm_and_the_trace():
    down = ToolCallResult("check_pto_balance", False, None, "MCP_UNAVAILABLE: down", 3, 2)
    llm = ScriptedLlm([call("check_pto_balance", employee_id="E1007")], "I couldn't check.")
    result = await run_agent("x", "E1007", llm, FakeMcp({"check_pto_balance": down}))
    assert tool_messages(llm.requests[1][0]) == [{"error": "MCP_UNAVAILABLE: down"}]
    assert result.trace.as_list()[2]["error"] == "MCP_UNAVAILABLE: down"


async def test_an_llm_failure_gives_a_friendly_answer_with_retry_after():
    llm = ScriptedLlm(LlmError("rate_limit", "429", retry_after=20))
    result = await run_agent("x", "E1007", llm, FakeMcp({"check_pto_balance": BALANCE}))
    assert result.stopped == "llm_error" and result.retry_after == 20
    assert "busy" in result.answer
    assert "LLM rate_limit" in result.trace.as_list()[-1]["error"]


async def test_history_and_token_counts():
    history = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "ok"}]
    llm = ScriptedLlm(LlmReply(content="Yes.", prompt_tokens=100, completion_tokens=5))
    mcp = FakeMcp({"check_pto_balance": BALANCE})
    result = await run_agent("x", None, llm, mcp, history=history)
    sent = llm.requests[0][0]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert "employee ID is not given" in sent[0]["content"]
    assert result.tokens == 105


# --- Tool schema conversion ---------------------------------------------------------------------
def test_refs_are_inlined_titles_dropped_and_arguments_named_title_kept():
    t = tool("x")
    t.input_schema = {
        "type": "object",
        "title": "xArguments",
        "properties": {
            "details": {"$ref": "#/$defs/D", "title": "Details"},
            "title": {"type": "string", "title": "Title"},
        },
        "$defs": {"D": {"type": "object", "title": "D", "properties": {"a": {"type": "string"}}}},
    }
    parameters = to_llm_tools([t])[0]["function"]["parameters"]
    assert parameters == {
        "type": "object",
        "properties": {
            "details": {"type": "object", "properties": {"a": {"type": "string"}}},
            "title": {"type": "string"},
        },
    }


async def test_real_tool_schemas_hide_the_confirmation_arguments(index_path, monkeypatch):
    from agent.mcp_client import McpConnection

    monkeypatch.setenv("INDEX_DIR", str(index_path))
    monkeypatch.setenv("INDEX_COLLECTION", "test")
    mcp = McpConnection()
    assert await mcp.start()
    try:
        tools = {t["function"]["name"]: t["function"] for t in to_llm_tools(mcp.tools)}
    finally:
        await mcp.stop()
    assert len(tools) == 8 and "$ref" not in json.dumps(tools)
    ticket = tools["create_mock_hr_ticket"]
    assert set(ticket["parameters"]["properties"]) == {
        "employee_id",
        "category",
        "summary",
        "priority",
    }
    assert "confirm=true" not in ticket["description"]
    assert tools["check_policy_compliance"]["parameters"]["properties"]["details"]["properties"]


# --- retrieve before answering --------------------------------------------------------------

ALLOWED = {"error": None, "outcome": "allowed", "rule_results": []}
SEARCH = {
    "error": None,
    "results": [{"citation": "[POL-PTO-001 §Requesting PTO › Notice and approval]", "score": 0.8}],
}


def retrieval_mcp():
    return FakeMcp({"check_policy_compliance": ALLOWED, "search_policy_documents": SEARCH})


async def test_answer_without_policy_text_is_sent_back_once():
    llm = ScriptedLlm(
        [call("check_policy_compliance", employee_id="E1007")],
        "Allowed.",  # no policy text retrieved yet → sent back
        [call("search_policy_documents", "c2", query="PTO notice")],
        "Allowed [POL-PTO-001 §Requesting PTO › Notice and approval].",
    )
    result = await run_agent("Can I take Friday off?", "E1007", llm, retrieval_mcp())
    assert result.answer.startswith("Allowed [POL-PTO-001")
    types = [s["type"] for s in result.trace.as_list()]
    assert types == [
        "plan", "tool_call", "tool_result", "guardrail", "tool_call", "tool_result", "final"
    ]
    sent_back = llm.requests[2][0][-1]
    assert sent_back["role"] == "system" and "not retrieved any policy text" in sent_back["content"]


async def test_a_clarifying_question_is_not_sent_back():
    llm = ScriptedLlm("Which dates would you like to take off?")
    result = await run_agent("Can I take some time off?", "E1007", llm, retrieval_mcp())
    assert result.answer == "Which dates would you like to take off?"
    assert [s["type"] for s in result.trace.as_list()] == ["plan", "final"]


async def test_the_check_fires_only_once():
    llm = ScriptedLlm("Yes [POL-PTO-001 §Accrual].", "Yes [POL-PTO-001 §Accrual].")
    result = await run_agent("How does accrual work?", "E1007", llm, retrieval_mcp())
    assert result.llm_calls == 3  # pre-check + answer + answer after being sent back
    # Sent back once; then the citation it never retrieved is removed by the citation check.
    assert result.answer == "Yes." and result.citations_removed == ["[POL-PTO-001 §Accrual]"]
    types = [s["type"] for s in result.trace.as_list()]
    assert types == ["plan", "guardrail", "guardrail", "final"]


async def test_no_check_after_retrieval():
    llm = ScriptedLlm(
        [call("search_policy_documents", query="PTO notice")],
        "Three business days [POL-PTO-001 §Requesting PTO › Notice and approval].",
    )
    result = await run_agent("How much notice for PTO?", "E1007", llm, retrieval_mcp())
    assert "guardrail" not in [s["type"] for s in result.trace.as_list()]


async def test_an_unverified_phone_number_in_the_answer_is_replaced():
    llm = ScriptedLlm([call("search_policy_documents", query="ethics line")], "Call 555-123-4567.")
    result = await run_agent("How do I report?", "E1007", llm, retrieval_mcp())
    assert "555-123-4567" not in result.answer
    step = [s for s in result.trace.as_list() if s["type"] == "guardrail"][0]
    assert step["output_summary"] == "replaced 1 unverified contact detail(s)"


# --- requested actions use the tools ----------------------------------------------------------

DRAFT = {"error": None, "draft": {"to_name": "Casey Morgan"}}


def actions_mcp(outcome="allowed"):
    return FakeMcp(
        {
            "search_policy_documents": SEARCH,
            "check_policy_compliance": {"error": None, "outcome": outcome, "rule_results": []},
            "draft_hr_email": DRAFT,
        }
    )


def asked_for(*actions):
    return {"intent": "hr_policy", "sensitive": False, "search_query": "PTO", "actions": actions}


async def test_a_requested_email_written_by_the_model_is_sent_back_to_the_tool():
    llm = ScriptedLlm(
        [call("search_policy_documents", query="PTO")],
        "Allowed. Here is your email: Hi Casey, ...",  # wrote it itself
        [call("draft_hr_email", "c2", employee_id="E1007", recipient="manager")],
        "Allowed. The draft to Casey Morgan is below.",
        precheck=asked_for("email"),
    )
    result = await run_agent("Can I? Draft an email.", "E1007", llm, actions_mcp())
    guardrails = [s for s in result.trace.as_list() if s["type"] == "guardrail"]
    assert [g["output_summary"] for g in guardrails] == ["asked for email; sent back"]
    assert "Call draft_hr_email now" in llm.requests[2][0][-1]["content"]
    assert result.answer == "Allowed. The draft to Casey Morgan is below."


async def test_no_actions_are_pushed_when_the_request_is_not_allowed():
    llm = ScriptedLlm(
        [call("search_policy_documents", query="PTO"), call("check_policy_compliance", "c2")],
        "Sorry, that isn't allowed.",
        precheck=asked_for("email", "ticket"),
    )
    result = await run_agent("Can I? Email and ticket.", "E1007", llm, actions_mcp("not_allowed"))
    assert "guardrail" not in [s["type"] for s in result.trace.as_list()]


async def test_the_actions_check_fires_only_once():
    llm = ScriptedLlm(
        [call("search_policy_documents", query="PTO")],
        "Here is your email: ...",
        "Here is your email again: ...",
        precheck=asked_for("email"),
    )
    result = await run_agent("Draft an email.", "E1007", llm, actions_mcp())
    # pre-check, search call, first answer, answer after being sent back
    assert result.answer == "Here is your email again: ..." and result.llm_calls == 4


def test_the_prompt_has_a_calendar_so_the_model_never_computes_weekdays():
    from datetime import date

    from agent.prompts import calendar, system_prompt

    lines = calendar(date(2027, 1, 6)).splitlines()
    assert len(lines) == 4 and "Wed 6 Jan (today)" in lines[0]
    assert lines[1].startswith("- Mon 11 Jan") and "Wed 13 Jan" in lines[1]  # "next Wednesday"
    assert "Thu 7 Jan" in lines[0]  # once written as "Saturday 7 January" by the model
    assert lines[0] in system_prompt(date(2027, 1, 6), "E1007")
