"""The agent loop: ask the LLM, run the tools it asks for, feed back the results, repeat.

    result = await run_agent("Can I take 13–15 January off?", "E1007", llm, mcp)
    result.answer          # the final answer
    result.trace           # every step, for the UI's trace panel
    result.pending_action  # a ticket preview waiting for the user's Confirm, if any

One turn:

    pre-check (agent/precheck.py): out of scope → refuse; ambiguous → ask; else continue
    messages = [system prompt, user question]
    loop:
        reply = LLM(messages, tools)
        if the reply has no tool calls: that's the answer → stop
        for each tool call: run it on the MCP server, append the result to messages
    at most 8 tool calls; then the LLM must answer with what it has

Rules enforced here, in code, whatever the LLM does:
- **At most 8 tool calls** per question (R-4.1). Extra calls are refused, and the LLM is told
  to answer with what it has and say what it couldn't check.
- **The ticket gate** (R-4.5): every create_mock_hr_ticket call the LLM makes is forced to be a
  preview (confirm=false). The preview's confirmation token is removed before the LLM sees the
  result and kept in `pending_action`, so only the app, when the user clicks Confirm, can use
  it.
- **Retrieve before answering** (rubric: RAG in every task): if the LLM tries to answer with
  policy citations or a compliance result but hasn't retrieved any policy text, it is sent back
  once to retrieve it. A clarifying question or an out-of-scope reply has neither, so it passes.
- **Requested actions use the tools**: if the user asked for an email or a ticket (pre-check)
  and the answer arrives without draft_hr_email / create_mock_hr_ticket having run, the LLM is
  sent back once to use them. Seen live: asked for both, it wrote them itself in the answer.
- **Own records only**: a tool call with another employee's ID is refused (agent/guardrails.py).
- **Citation check**: citations in the final answer that no tool result supports are removed and
  reported in the trace (agent/guardrails.py).
- **Contact check**: phone numbers and emails in the final answer that no tool result contains
  are replaced and reported in the trace (agent/guardrails.py).
- Bad tool calls (invalid JSON, a tool that doesn't exist) are answered with an error message
  the LLM can correct, rather than crashing the turn.
- An LLM failure ends the turn with a friendly message and `retry_after` when known (R-4.4).
- **MCP failures** (R-4.4): if the server never connected, a fixed message says the HR tools are
  unavailable (no LLM call). If a tool call fails because the server can't be reached (after
  the client's one retry), a notice is added to the answer in code, so the user always knows
  it may be incomplete, whatever the LLM wrote.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from agent.guardrails import (
    check_citations,
    check_contacts,
    check_employee_scope,
    supported_citations,
)
from agent.llm import Llm, LlmError
from agent.mcp_client import McpConnection, ToolCallResult
from agent.precheck import OUT_OF_SCOPE_ANSWER, PreCheck, precheck
from agent.prompts import precheck_note, system_prompt
from agent.tools import HIDDEN_ARGUMENTS, to_llm_tools
from agent.trace import Trace, summarize

MAX_TOOL_CALLS = 8
REFERENCE_DATE = date.fromisoformat(os.getenv("REFERENCE_DATE", "2027-01-06"))
TICKET_TOOL = "create_mock_hr_ticket"
RETRIEVAL_TOOLS = {"search_policy_documents", "get_policy_section"}

ACTION_TOOLS = {"email": "draft_hr_email", "ticket": "create_mock_hr_ticket"}
USE_ACTION_TOOLS = (
    "The user asked for {what}. Call {tools} now instead of writing it yourself, then answer again."
)

RETRIEVE_FIRST = (
    "You have not retrieved any policy text yet. Retrieve the policy sections your answer "
    "relies on with search_policy_documents or get_policy_section, then answer again, citing "
    "what you retrieved."
)

LIMIT_REACHED = (
    "The limit of {n} tool calls for this question has been reached. Answer now with the "
    "information you have, and say clearly what you could not check."
)
TOOLS_UNAVAILABLE_ANSWER = (
    "The HR policy and records tools are unavailable right now, so I can't look anything up. "
    "Please try again in a minute. For anything urgent, contact People Operations at "
    "people@harborlight.example."
)
OUTAGE_NOTICE = (
    "\n\n_Note: some HR systems could not be reached ({tools}), so this answer may be "
    "incomplete. Please try again in a moment._"
)
LLM_ERROR_ANSWER = {
    "rate_limit": "The assistant is busy right now. Please try again in a moment.",
    "unavailable": "The assistant can't reach its language model right now. Please try again.",
    "auth": "The assistant isn't configured correctly (language model key). Please tell IT.",
    "not_configured": "The assistant has no language model key configured yet.",
    "bad_request": "Something went wrong preparing the answer. Please rephrase and try again.",
}


@dataclass
class PendingAction:
    """A ticket preview waiting for the user. The token never goes to the LLM."""

    tool: str
    arguments: dict[str, Any]
    preview: dict[str, Any]
    confirmation_token: str


@dataclass
class AgentResult:
    answer: str
    trace: Trace
    tool_results: list[ToolCallResult] = field(default_factory=list)
    pending_action: PendingAction | None = None
    stopped: Literal["answered", "step_limit", "llm_error", "tools_unavailable"] = "answered"
    retry_after: float | None = None
    llm_calls: int = 0
    tokens: int = 0
    citations: list[str] = field(default_factory=list)  # kept in the answer, in order
    citations_removed: list[str] = field(default_factory=list)  # for the eval
    precheck: PreCheck | None = None


async def run_agent(
    question: str,
    employee_id: str | None,
    llm: Llm,
    mcp: McpConnection,
    history: list[dict] | None = None,
    today: date = REFERENCE_DATE,
) -> AgentResult:
    started = time.perf_counter()
    trace = Trace()
    result = AgentResult(answer="", trace=trace)
    if not mcp.tools:  # the MCP server has never connected: nothing to answer from
        result.stopped = "tools_unavailable"
        trace.add("guardrail", error=f"MCP unavailable: {getattr(mcp, 'last_error', None)}")
        return _finish(result, TOOLS_UNAVAILABLE_ANSWER, started)

    try:
        check, tokens = await precheck(question, history, llm)
    except LlmError as e:
        return _llm_failed(result, e)
    result.precheck, result.llm_calls, result.tokens = check, 1, tokens
    if check is None:
        trace.add("guardrail", output_summary="pre-check reply unreadable; continuing without it")
    elif check.sensitive:  # wins over the rest: never brush off or question a sensitive matter
        trace.add("escalation", output_summary="sensitive: POL-ESC-012 procedure")
    elif check.intent == "out_of_scope":
        trace.add("guardrail", output_summary="out of scope: refused without running the agent")
        return _finish(result, OUT_OF_SCOPE_ANSWER, started)
    elif check.intent == "ambiguous":
        trace.add("clarification", output_summary=check.clarifying_question)
        return _finish(result, check.clarifying_question or "", started)
    if check:
        trace.add("plan", output_summary=f"search query: {check.search_query}")

    tools = to_llm_tools(mcp.tools)
    system = system_prompt(today, employee_id) + (precheck_note(check) if check else "")
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        *(history or []),
        {"role": "user", "content": question},
    ]
    calls_left = MAX_TOOL_CALLS
    sent_back = False  # the retrieve-first check fires at most once per question
    actions_sent_back = False  # so does the requested-actions check

    while True:
        try:
            reply = await llm.complete(messages, tools if calls_left > 0 else None)
        except LlmError as e:
            return _llm_failed(result, e)
        result.llm_calls += 1
        result.tokens += reply.prompt_tokens + reply.completion_tokens

        if not reply.tool_calls:
            result.answer = (reply.content or "").strip()
            if not sent_back and calls_left > 0 and _answers_without_policy_text(result):
                sent_back = True
                trace.add("guardrail", output_summary="no policy text retrieved; sent back once")
                messages.append({"role": "assistant", "content": result.answer})
                messages.append({"role": "system", "content": RETRIEVE_FIRST})
                continue
            missing = _missing_actions(check, result)
            if missing and not actions_sent_back and calls_left > 0:
                actions_sent_back = True
                trace.add("guardrail", output_summary=f"asked for {', '.join(missing)}; sent back")
                messages.append({"role": "assistant", "content": result.answer})
                messages.append(
                    {
                        "role": "system",
                        "content": USE_ACTION_TOOLS.format(
                            what=" and ".join(
                                f"a {a} draft" if a == "email" else "a ticket" for a in missing
                            ),
                            tools=" and ".join(ACTION_TOOLS[a] for a in missing),
                        ),
                    }
                )
                continue
            checked = check_citations(result.answer, supported_citations(result.tool_results))
            result.answer, result.citations_removed = checked.answer, checked.removed
            result.citations = list(dict.fromkeys(checked.kept))  # unique, first-seen order
            if checked.removed:
                trace.add(
                    "guardrail",
                    output_summary=f"removed {len(checked.removed)} unsupported citation(s)",
                    error="; ".join(checked.removed),
                )
            unreachable = sorted(
                {r.name for r in result.tool_results if r.content is None and not r.ok}
            )
            if unreachable:
                result.answer += OUTAGE_NOTICE.format(tools=", ".join(unreachable))
                trace.add(
                    "guardrail", output_summary="outage notice added", error=", ".join(unreachable)
                )
            contacts = check_contacts(result.answer, result.tool_results, also_known=system)
            result.answer = contacts.answer
            if contacts.removed:
                trace.add(
                    "guardrail",
                    output_summary=f"replaced {len(contacts.removed)} unverified contact detail(s)",
                    error="; ".join(contacts.removed),
                )
            ms = round((time.perf_counter() - started) * 1000)
            trace.add(
                "final", output_summary=f"answer, {len(result.answer)} characters", duration_ms=ms
            )
            return result

        messages.append(
            {
                "role": "assistant",
                "content": reply.content or "",
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": c.arguments},
                    }
                    for c in reply.tool_calls
                ],
            }
        )
        for call in reply.tool_calls:
            if calls_left == 0:
                output: dict[str, Any] = {"error": "Not run: tool-call limit reached."}
                trace.add("tool_call", tool=call.name, error="not run: tool-call limit reached")
            else:
                calls_left -= 1
                output = await _run_tool(call.name, call.arguments, mcp, result, employee_id)
            messages.append(
                {"role": "tool", "tool_call_id": call.id, "content": json.dumps(output)}
            )
        if calls_left == 0:
            result.stopped = "step_limit"
            messages.append({"role": "system", "content": LIMIT_REACHED.format(n=MAX_TOOL_CALLS)})


def _finish(result: AgentResult, answer: str, started: float) -> AgentResult:
    """End the turn with an answer written in code (refusal or clarifying question)."""
    result.answer = answer
    ms = round((time.perf_counter() - started) * 1000)
    result.trace.add("final", output_summary=f"answer, {len(answer)} characters", duration_ms=ms)
    return result


def _llm_failed(result: AgentResult, e: LlmError) -> AgentResult:
    result.answer = LLM_ERROR_ANSWER[e.kind]
    result.stopped, result.retry_after = "llm_error", e.retry_after
    result.trace.add("final", error=f"LLM {e.kind}: {e.message}")
    return result


def _missing_actions(check: PreCheck | None, result: AgentResult) -> list[str]:
    """Actions the user asked for whose tool hasn't run. None when the request isn't allowed."""
    if not check or not check.actions:
        return []
    used = {r.name for r in result.tool_results}
    refused = any(
        r.name == "check_policy_compliance" and (r.content or {}).get("outcome") == "not_allowed"
        for r in result.tool_results
    )
    if refused:
        return []
    return sorted(a for a in check.actions if ACTION_TOOLS[a] not in used)


def _answers_without_policy_text(result: AgentResult) -> bool:
    """True if the answer rests on policy (cites it, or used the compliance check) but no
    policy text was retrieved this turn."""
    used = {r.name for r in result.tool_results}
    if used & RETRIEVAL_TOOLS:
        return False
    return "check_policy_compliance" in used or "[POL-" in result.answer


async def _run_tool(
    name: str,
    raw_arguments: str,
    mcp: McpConnection,
    result: AgentResult,
    employee_id: str | None,
) -> dict[str, Any]:
    """Run one tool call for the LLM; return what the LLM gets to see."""
    trace = result.trace
    try:
        arguments = json.loads(raw_arguments or "{}")
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be a JSON object")
    except ValueError as e:
        trace.add("tool_call", tool=name, error=f"invalid arguments: {e}")
        return {"error": f"Invalid JSON arguments ({e}). Call the tool again with valid JSON."}
    if name not in {t.name for t in mcp.tools}:
        trace.add("tool_call", tool=name, args=arguments, error="unknown tool")
        return {"error": f"There is no tool named {name!r}."}
    refused = check_employee_scope(arguments, employee_id)
    if refused:
        trace.add("guardrail", tool=name, args=arguments, error=refused)
        return {"error": refused}

    if name in HIDDEN_ARGUMENTS:  # the ticket gate: the LLM can only ever ask for a preview
        for hidden in HIDDEN_ARGUMENTS[name]:
            arguments.pop(hidden, None)
        arguments["confirm"] = False

    trace.add("tool_call", tool=name, args=arguments)
    outcome = await mcp.call_tool(name, arguments)
    result.tool_results.append(outcome)
    trace.add(
        "tool_result",
        tool=name,
        output_summary=summarize(name, outcome.content) if outcome.content else None,
        duration_ms=outcome.duration_ms,
        error=None if outcome.ok else outcome.error,
    )
    if outcome.content is None:  # transport failure: the LLM gets the error and carries on
        return {"error": outcome.error}

    content = dict(outcome.content)
    if name == TICKET_TOOL and content.get("status") == "preview":
        result.pending_action = PendingAction(
            tool=name,
            arguments={k: v for k, v in arguments.items() if k != "confirm"},
            preview=content["preview"],
            confirmation_token=content.pop("confirmation_token"),
        )
        content["message"] = (
            "Preview only: nothing was created. The user sees Confirm and Cancel buttons in the "
            "app; tell them to review the preview and confirm there if it is right."
        )
    return content
