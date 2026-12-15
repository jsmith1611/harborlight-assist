"""The pre-check: refuse out of scope, ask when ambiguous, flag sensitive, rewrite the query."""

import pytest

from agent.llm import LlmError
from agent.loop import run_agent
from agent.precheck import OUT_OF_SCOPE_ANSWER, parse
from tests.agent_fakes import FakeMcp, ScriptedLlm

MCP = FakeMcp({"search_policy_documents": {"error": None, "results": []}})


def types(result):
    return [s["type"] for s in result.trace.as_list()]


async def test_out_of_scope_is_refused_without_running_the_agent():
    llm = ScriptedLlm(precheck={"intent": "out_of_scope", "sensitive": False, "search_query": ""})
    result = await run_agent("Write me a poem about cats", "E1007", llm, MCP)
    assert result.answer == OUT_OF_SCOPE_ANSWER
    assert llm.requests == []  # the agent loop never ran
    assert types(result) == ["guardrail", "final"] and result.llm_calls == 1


async def test_ambiguous_gets_one_clarifying_question_and_no_tools():
    llm = ScriptedLlm(
        precheck={
            "intent": "ambiguous",
            "sensitive": False,
            "clarifying_question": "Which dates would you like off?",
            "search_query": "PTO request",
        }
    )
    result = await run_agent("Can I take some time off?", "E1007", llm, MCP)
    assert result.answer == "Which dates would you like off?"
    assert llm.requests == [] and MCP.calls == []
    assert result.trace.as_list()[0] == {
        "type": "clarification",
        "output_summary": "Which dates would you like off?",
    }


async def test_in_scope_runs_the_agent_with_the_rewritten_query():
    llm = ScriptedLlm(
        "Ten days need department-head approval.",
        precheck={
            "intent": "hr_policy",
            "sensitive": False,
            "search_query": "PTO approval for 10 consecutive days",
        },
    )
    history = [
        {"role": "user", "content": "Can I take 3 days off?"},
        {"role": "assistant", "content": "Yes."},
    ]
    result = await run_agent("What about 10 days?", "E1007", llm, MCP, history=history)
    assert result.trace.as_list()[0]["output_summary"] == (
        "search query: PTO approval for 10 consecutive days"
    )
    system = llm.requests[0][0][0]["content"]
    assert "Suggested search query: PTO approval for 10 consecutive days" in system
    # The pre-check saw the conversation, so it could rewrite the follow-up.
    assert [m["content"] for m in llm.precheck_requests[0][1:]] == [
        "Can I take 3 days off?",
        "Yes.",
        "What about 10 days?",
    ]


@pytest.mark.parametrize("intent", ["hr_policy", "ambiguous", "out_of_scope"])
async def test_sensitive_always_runs_the_agent_with_the_escalation_procedure(intent):
    llm = ScriptedLlm(
        "Here is how to report it...",
        precheck={
            "intent": intent,
            "sensitive": True,
            "clarifying_question": "What happened?",  # must not be asked
            "search_query": "reporting harassment",
        },
    )
    result = await run_agent("My manager keeps touching my shoulder", "E1007", llm, MCP)
    assert types(result) == ["escalation", "plan", "final"]  # never refused, never questioned
    assert result.answer == "Here is how to report it..."
    assert "This is a sensitive matter" in llm.requests[0][0][0]["content"]


async def test_an_unreadable_precheck_lets_the_agent_carry_on():
    llm = ScriptedLlm("An answer.", precheck="I think this is about PTO!")
    result = await run_agent("How much notice for PTO?", "E1007", llm, MCP)
    assert result.answer == "An answer." and result.precheck is None
    assert types(result) == ["guardrail", "final"]


async def test_an_llm_failure_in_the_precheck_gives_the_friendly_answer():
    llm = ScriptedLlm(precheck=LlmError("rate_limit", "429", retry_after=12))
    result = await run_agent("How much notice for PTO?", "E1007", llm, MCP)
    assert result.stopped == "llm_error" and result.retry_after == 12


# --- parsing the reply -----------------------------------------------------------------------


def test_parse_accepts_code_fences_and_surrounding_text():
    text = 'Sure:\n```json\n{"intent": "hr_policy", "sensitive": false, "search_query": "x"}\n```'
    check = parse(text)
    assert check.intent == "hr_policy" and check.search_query == "x" and not check.sensitive


def test_sensitive_must_be_a_real_true():
    assert not parse('{"intent": "hr_policy", "sensitive": "false", "search_query": ""}').sensitive


@pytest.mark.parametrize(
    "text",
    [
        "no json here",
        '{"intent": "maybe", "search_query": "x"}',
        '{"intent": "ambiguous", "search_query": "x"}',  # ambiguous needs a question
        "{not json}",
    ],
)
def test_parse_rejects_unusable_replies(text):
    with pytest.raises(ValueError):
        parse(text)


def test_parse_keeps_only_known_actions():
    check = parse('{"intent": "hr_policy", "search_query": "x", "actions": ["email", "dance"]}')
    assert check.actions == {"email"}
    assert parse('{"intent": "hr_policy", "search_query": "x"}').actions == set()
