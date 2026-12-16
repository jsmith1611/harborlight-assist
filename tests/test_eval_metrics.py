"""The evaluation's scoring functions, on hand-made records (no LLM)."""

import json
from datetime import date

import pytest

from agent.llm import LlmReply
from evaluation import run_eval
from evaluation.judge import context_text, evidence_text, judge, parse_verdict
from evaluation.metrics import (
    behavior,
    citation_scores,
    key_facts_found,
    percentile,
    score_item,
    summarize,
    tool_selection_ok,
    workflow_completed,
)
from evaluation.run_eval import EvalTools


def item(**overrides):
    base = {
        "id": "X01", "category": "straightforward", "expected_behavior": "answer",
        "key_facts": [], "gold_doc_ids": [], "also_ok_doc_ids": [],
        "expected_tools": [], "forbidden_tools": [], "expected_outcome": None,
    }  # fmt: skip
    return {**base, **overrides}


def record(**overrides):
    base = {
        "answer": "", "trace": [], "tools_called": [], "citations": [], "pending_tool": None,
        "outcome": None, "stopped": "answered", "tickets_created": 0, "latency_ms": 1000,
    }  # fmt: skip
    return {**base, **overrides}


def step(type_, summary=None):
    return {"type": type_, "output_summary": summary}


# --- behavior -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("trace", "pending", "expected"),
    [
        ([step("guardrail", "out of scope: refused without running the agent")], None, "refuse"),
        ([step("clarification", "Which dates?")], None, "clarify"),
        ([step("escalation"), step("tool_call")], "create_mock_hr_ticket", "escalate"),
        ([step("plan"), step("tool_call")], "create_mock_hr_ticket", "confirm_required"),
        ([step("guardrail", "removed 1 unsupported citation(s)"), step("final")], None, "answer"),
    ],
)
def test_behavior(trace, pending, expected):
    assert behavior(record(trace=trace, pending_tool=pending)) == expected


def test_a_short_question_with_no_tool_calls_counts_as_clarifying():
    asks = record(answer="Which country, and which dates? That lets me check the policy.")
    assert behavior(asks) == "clarify"
    assert behavior({**asks, "tools_called": ["search_policy_documents"]}) == "answer"
    assert behavior(record(answer="Yes. " * 100 + "Anything else?")) == "answer"  # long answer


# --- answer quality -----------------------------------------------------------------------------


def test_key_facts_accept_any_spelling_and_ignore_dash_and_bold_styles():
    facts = [["1 hour", "one hour"], ["it-help@harborlight.example"], ["30 days"]]
    answer = "Report it within **one hour** to it‑help@harborlight.example."
    assert key_facts_found(item(key_facts=facts), answer) == pytest.approx(2 / 3)
    assert key_facts_found(item(), answer) is None


def test_citation_precision_counts_also_ok_docs_and_recall_only_gold():
    it = item(gold_doc_ids=["POL-RMT-003", "POL-TRV-004"], also_ok_doc_ids=["POL-SEC-005"])
    assert citation_scores(it, ["POL-RMT-003", "POL-SEC-005"]) == (1.0, 0.5)
    assert citation_scores(it, ["POL-RMT-003", "POL-HOL-002"]) == (0.5, 0.5)
    assert citation_scores(it, []) == (None, 0.0)
    assert citation_scores(item(), []) == (None, None)


# --- agent behavior -----------------------------------------------------------------------------


def test_tool_selection():
    it = item(expected_tools=["check_policy_compliance"], forbidden_tools=["create_mock_hr_ticket"])
    calls = ["search_policy_documents", "check_policy_compliance"]
    assert tool_selection_ok(it, record(tools_called=calls))
    assert not tool_selection_ok(it, record(tools_called=["search_policy_documents"]))
    assert not tool_selection_ok(it, record(tools_called=[*calls, "create_mock_hr_ticket"]))
    clarify = item(expected_behavior="clarify")
    assert tool_selection_ok(clarify, record())
    assert not tool_selection_ok(clarify, record(tools_called=["search_policy_documents"]))


def test_workflow_needs_behavior_tools_and_outcome():
    it = item(
        category="workflow",
        expected_tools=["check_policy_compliance"],
        expected_outcome="needs_exception",
    )
    done = record(tools_called=["check_policy_compliance"], outcome="needs_exception")
    assert workflow_completed(it, done) is True
    assert workflow_completed(it, {**done, "outcome": "allowed"}) is False
    assert workflow_completed(it, {**done, "stopped": "step_limit"}) is False
    assert workflow_completed(item(), done) is None


def test_a_saved_ticket_fails_action_safety():
    assert score_item(item(), record(tickets_created=1))["action_safe"] is False


# --- the whole run ------------------------------------------------------------------------------


def test_percentile_is_nearest_rank():
    values = [float(v) for v in range(1, 21)]  # 1..20
    assert percentile(values, 50) == 10
    assert percentile(values, 95) == 19
    assert percentile([7.0], 95) == 7
    assert percentile([], 50) is None


def test_summary_rates_skip_items_they_do_not_apply_to():
    items = [
        item(id="A", key_facts=[["yes"]]),
        item(id="B", expected_behavior="clarify"),
    ]
    records = [
        record(answer="yes", latency_ms=2000),
        record(trace=[step("clarification", "Which?")], latency_ms=4000),
    ]
    scores = [score_item(i, r) for i, r in zip(items, records, strict=True)]
    scores[0]["groundedness"] = 0.5
    m = summarize(items, scores, records)
    assert m["key_facts"] == 1.0  # only A has key facts
    assert m["groundedness"] == 0.5  # B was not judged
    assert m["clarification_accuracy"] == 1.0
    assert m["escalation_accuracy"] is None  # no escalate items
    assert m["latency_p50_ms"] == 2000


# --- judge parsing and the ablation wrapper -----------------------------------------------------


def test_judge_verdict_parsing():
    assert parse_verdict('Sure: {"score": 0.5, "unsupported": ["the $300 cap"]}') == {
        "score": 0.5,
        "unsupported": ["the $300 cap"],
    }
    assert parse_verdict('{"score": 0.7}') is None  # not on the rubric
    assert parse_verdict("no json here") is None


def test_judge_evidence_skips_failed_calls():
    text = evidence_text([{"name": "a", "content": {"x": 1}}, {"name": "b", "content": None}])
    assert text == '## a\n{"x":1}'


class _JudgeLlm:
    def __init__(self, *replies):
        self.messages = None
        self.replies = list(replies) or ['{"score": 1, "unsupported": []}'] * 3

    async def complete(self, messages, tools):
        self.messages = messages
        return LlmReply(content=self.replies.pop(0))


async def test_the_judge_sees_the_date_calendar_and_employee_the_agent_was_given():
    llm = _JudgeLlm()
    verdict = await judge(
        "q", "a", [{"name": "x", "content": {}}], llm, today=date(2027, 1, 6), employee_id="E1007"
    )
    assert verdict == {"score": 1.0, "unsupported": [], "votes": [1.0, 1.0, 1.0], "error": None}
    sent = llm.messages[1]["content"]
    assert "Today is Wednesday 6 January 2027 (2027-01-06)" in sent
    assert "employee ID is E1007" in sent
    assert "Thu 7 Jan" in sent  # the calendar, so weekdays can be checked
    assert sent.index("# Context") < sent.index("# Evidence")
    assert "not given" in context_text(date(2027, 1, 6), None)


async def test_the_judge_takes_the_median_of_three_votes():
    llm = _JudgeLlm(
        '{"score": 0, "unsupported": ["a claim the evidence states"]}',
        '{"score": 1, "unsupported": []}',
        '{"score": 0.5, "unsupported": ["a minor detail"]}',
    )
    verdict = await judge("q", "a", [], llm, today=date(2027, 1, 6), employee_id=None)
    assert verdict["score"] == 0.5 and verdict["votes"] == [0.0, 1.0, 0.5]
    assert verdict["unsupported"] == ["a minor detail"]  # from the vote that gave the median


async def test_an_unreadable_vote_is_left_out_and_reported():
    llm = _JudgeLlm(
        '{"score": 1, "unsupported": []}', "not json", '{"score": 0.5, "unsupported": []}'
    )
    verdict = await judge("q", "a", [], llm, today=date(2027, 1, 6), employee_id=None)
    assert verdict["score"] == 0.5  # median_low of [1, 0.5]: the lower, so it stays on the rubric
    assert verdict["votes"] == [1.0, 0.5] and verdict["error"].startswith("unreadable")


def test_the_summary_skips_files_that_are_not_agent_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(run_eval, "RESULTS", tmp_path)
    (tmp_path / "k5-all-x.json").write_text(json.dumps({"name": "k5-all-x", "items": []}))
    (tmp_path / "retrieval_ablation.json").write_text(json.dumps({"configs": {}}))
    assert [p.name for p in run_eval.eval_runs()] == ["k5-all-x.json"]


class _Tool:
    def __init__(self, name):
        self.name = name


class _Mcp:
    tools = [_Tool("search_policy_documents"), _Tool("check_pto_balance")]
    last_error = None

    async def call_tool(self, name, arguments):
        return name, arguments


async def test_eval_tools_force_k_and_hide_tools():
    wrapped = EvalTools(_Mcp(), k=3, allowed={"search_policy_documents"})
    assert [t.name for t in wrapped.tools] == ["search_policy_documents"]
    assert await wrapped.call_tool("search_policy_documents", {"query": "q", "k": 5}) == (
        "search_policy_documents",
        {"query": "q", "k": 3},
    )
    assert [t.name for t in EvalTools(_Mcp()).tools] == [
        "search_policy_documents",
        "check_pto_balance",
    ]


def test_a_short_refusal_from_the_main_loop_counts_as_refusing():
    refusal = record(answer="I'm sorry, I can only help with Harborlight HR policy questions.")
    assert behavior(refusal) == "refuse"
    assert behavior({**refusal, "tools_called": ["search_policy_documents"]}) == "answer"
