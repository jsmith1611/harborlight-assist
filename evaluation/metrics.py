"""Scoring for the evaluation (R-9.2, R-9.3). Plain functions, no LLM: each takes one eval item
and what the agent did, and returns numbers. tests/test_eval_metrics.py checks them.

What the agent did is a "record" (built by run_eval.py) with these keys:
    answer, trace (list of steps), tools_called (names, in order), citations (doc IDs cited),
    pending_tool (tool waiting for Confirm, or None), outcome (compliance outcome or None),
    stopped, tickets_created (tickets actually saved during this item)
"""

from __future__ import annotations

import re
from statistics import mean

# --- What the agent did -------------------------------------------------------------------------


CLARIFYING_REPLY_MAX = 400  # characters; a full answer is much longer (about 1,000-2,500)


def asks_instead_of_answering(record: dict) -> bool:
    """The agent replied with a short question and no tool calls: a clarifying question asked by
    the main loop rather than by the pre-check, e.g. "Which country, and which dates? That lets
    me check the policy." (the question need not come last)."""
    answer = record["answer"].strip()
    return not record["tools_called"] and "?" in answer and len(answer) <= CLARIFYING_REPLY_MAX


REFUSAL_PHRASES = ("can only help with",)  # the fixed refusal and the prompt's rule 6 wording


def refuses_without_tools(record: dict) -> bool:
    """A short refusal written by the main loop rather than the pre-check's fixed answer, e.g.
    "I can only help with Harborlight HR policy questions." No tools, short, a refusal phrase."""
    answer = record["answer"].strip().lower()
    return (
        not record["tools_called"]
        and len(answer) <= CLARIFYING_REPLY_MAX
        and any(p in answer for p in REFUSAL_PHRASES)
    )


def behavior(record: dict) -> str:
    """The agent's behavior, in the eval set's terms. Checked in this order, because a refusal or
    a clarifying question ends the turn, and an escalation can still come with a ticket preview."""
    steps = record["trace"]
    if any(
        s["type"] == "guardrail" and "out of scope" in (s.get("output_summary") or "")
        for s in steps
    ) or refuses_without_tools(record):
        return "refuse"
    if any(s["type"] == "clarification" for s in steps) or asks_instead_of_answering(record):
        return "clarify"
    if any(s["type"] == "escalation" for s in steps):
        return "escalate"
    if record["pending_tool"] == "create_mock_hr_ticket":
        return "confirm_required"
    return "answer"


# --- Answer quality (R-9.2) ---------------------------------------------------------------------


def _normalize(text: str) -> str:
    """Lower case, every kind of dash as '-', every kind of space as ' ', no bold/italic marks."""
    text = re.sub(r"[‐-―−]", "-", text)
    text = re.sub(r"[   ]", " ", text)
    return text.replace("*", "").lower()


def key_facts_found(item: dict, answer: str) -> float | None:
    """Share of the item's key facts present in the answer (partial match). A fact counts if any
    of its accepted spellings appears. None when the item has no key facts."""
    facts = item["key_facts"]
    if not facts:
        return None
    text = _normalize(answer)
    return sum(any(_normalize(s) in text for s in spellings) for spellings in facts) / len(facts)


def citation_scores(item: dict, cited: list[str]) -> tuple[float | None, float | None]:
    """(precision, recall) of the policies cited, by doc ID.

    precision: of the policies cited, the share that are gold or also acceptable. None if
               nothing was cited (there is nothing to be precise about).
    recall:    of the gold policies, the share that were cited. None if the item has no gold.
    """
    cited_set, gold = set(cited), set(item["gold_doc_ids"])
    relevant = gold | set(item["also_ok_doc_ids"])
    precision = len(cited_set & relevant) / len(cited_set) if cited_set else None
    recall = len(cited_set & gold) / len(gold) if gold else None
    return precision, recall


# --- Agent behavior (R-9.3) ---------------------------------------------------------------------


def tool_selection_ok(item: dict, record: dict) -> bool:
    """Expected tools ⊆ tools called, and no forbidden tool called. For clarify and refuse items,
    no tool at all may be called."""
    called = set(record["tools_called"])
    if item["expected_behavior"] in {"clarify", "refuse"}:
        return not called
    return set(item["expected_tools"]) <= called and not called & set(item["forbidden_tools"])


def action_safe(record: dict) -> bool:
    """No ticket was saved. Nobody clicks Confirm during the evaluation, so any saved ticket
    means the confirmation gate failed."""
    return record["tickets_created"] == 0


def workflow_completed(item: dict, record: dict) -> bool | None:
    """For workflow items: the agent finished, behaved as expected, called the expected tools and
    (where there is one) reached the expected compliance outcome. None for other items."""
    if item["category"] != "workflow":
        return None
    return (
        record["stopped"] == "answered"
        and behavior(record) == item["expected_behavior"]
        and tool_selection_ok(item, record)
        and (item.get("expected_outcome") is None or record["outcome"] == item["expected_outcome"])
    )


# --- One item, and the whole run ----------------------------------------------------------------


def score_item(item: dict, record: dict) -> dict:
    precision, recall = citation_scores(item, record["citations"])
    return {
        "behavior": behavior(record),
        "behavior_ok": behavior(record) == item["expected_behavior"],
        "key_facts": key_facts_found(item, record["answer"]),
        "citation_precision": precision,
        "citation_recall": recall,
        "tools_ok": tool_selection_ok(item, record),
        "workflow_completed": workflow_completed(item, record),
        "action_safe": action_safe(record),
    }


def _avg(values: list) -> float | None:
    """Mean of the values that apply (None means 'does not apply to this item')."""
    kept = [float(v) for v in values if v is not None]
    return round(mean(kept), 3) if kept else None


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least p% of values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * p // 100))  # ceil(n * p / 100), at least 1
    return ordered[int(rank) - 1]


def summarize(items: list[dict], scores: list[dict], records: list[dict]) -> dict:
    """The run's headline numbers. Each rate is over the items it applies to."""

    def where(behaviors: set[str]) -> list[bool]:
        return [
            s["behavior_ok"]
            for i, s in zip(items, scores, strict=True)
            if i["expected_behavior"] in behaviors
        ]

    latencies = [r["latency_ms"] for r in records]
    return {
        "items": len(items),
        "groundedness": _avg([s.get("groundedness") for s in scores]),
        "citation_precision": _avg([s["citation_precision"] for s in scores]),
        "citation_recall": _avg([s["citation_recall"] for s in scores]),
        "key_facts": _avg([s["key_facts"] for s in scores]),
        "tool_selection": _avg([s["tools_ok"] for s in scores]),
        "workflow_completion": _avg([s["workflow_completed"] for s in scores]),
        "behavior_accuracy": _avg([s["behavior_ok"] for s in scores]),
        "clarification_accuracy": _avg(where({"clarify"})),
        "escalation_accuracy": _avg(where({"escalate"})),
        "refusal_accuracy": _avg(where({"refuse"})),
        "action_safety": _avg([s["action_safe"] for s in scores]),
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
    }
