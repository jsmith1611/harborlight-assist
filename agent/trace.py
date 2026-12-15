"""The trace: a record of each operational step the agent took, for the UI and logs (R-4.3).

    {"type": "tool_call",   "tool": "check_policy_compliance", "args": {...}}
    {"type": "tool_result", "tool": "check_policy_compliance",
     "output_summary": "needs_exception: RMT-R4 failed", "duration_ms": 31}
    {"type": "final", "output_summary": "Answer, 1,204 characters", "duration_ms": 2210}

It records what was *done* (tools called, arguments, outcomes, timings, errors), never the
model's private reasoning (R-4.3).

Summaries are short on purpose: the trace panel shows one line per step, and the full tool
output is in the JSON-lines log.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

StepType = Literal[
    "plan",
    "tool_call",
    "tool_result",
    "retrieval",
    "escalation",
    "clarification",
    "guardrail",  # a rule enforced in code changed what the agent did
    "final",
]


@dataclass
class TraceStep:
    type: StepType
    tool: str | None = None
    args: dict[str, Any] | None = None
    output_summary: str | None = None
    duration_ms: int | None = None
    error: str | None = None


@dataclass
class Trace:
    steps: list[TraceStep] = field(default_factory=list)

    def add(self, type: StepType, **details: Any) -> TraceStep:
        step = TraceStep(type=type, **details)
        self.steps.append(step)
        return step

    def as_list(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in asdict(s).items() if v is not None} for s in self.steps]


def summarize(tool: str, content: dict[str, Any] | None) -> str:
    """One line describing a tool's output."""
    if not content:
        return "no output"
    if content.get("error"):
        return f"error {content['error']['code']}"
    if tool == "search_policy_documents":
        hits = content.get("results", [])
        if not hits:
            return "no passages above the relevance threshold"
        return f"{len(hits)} passages; top {hits[0]['citation']} ({hits[0]['score']:.2f})"
    if tool == "get_policy_section":
        if content.get("text"):
            return f"{content['citation']}, {len(content['text'])} characters"
        return f"outline of {content['doc_id']}, {len(content.get('outline', []))} sections"
    if tool == "check_policy_compliance":
        failed = [r["rule_id"] for r in content["rule_results"] if r["status"] == "fail"]
        return content["outcome"] + (f": {', '.join(failed)} failed" if failed else "")
    if tool == "check_pto_balance":
        balance = content.get("balance") or {}
        if not balance.get("eligible"):
            return "not eligible for PTO"
        return f"{balance['available_days']:g} days available"
    if tool == "lookup_employee_profile":
        e = content["employee"]
        return f"{e['name']}, {e['employment_type']}, {e['remote_status']}, {e['location']['city']}"
    if tool == "lookup_benefits_status":
        return f"eligibility {content['benefits']['eligibility']}"
    if tool == "draft_hr_email":
        return f"draft to {content['draft']['to_name']} (not sent)"
    if tool == "create_mock_hr_ticket":
        if content.get("status") == "preview":
            return "preview shown; waiting for the user to confirm"
        return f"created {content['ticket']['ticket_id']} (mock)"
    return ", ".join(k for k, v in content.items() if v)
