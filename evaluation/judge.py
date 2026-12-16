"""Groundedness judge (R-9.2): an LLM checks whether an answer's claims are backed by the evidence
the agent actually had (its tool results), with a fixed rubric at temperature 0 and seed 42.

The judge sees the evidence, not the gold answer: groundedness asks "is every claim supported by
what was retrieved?", not "is it the right answer?" (key facts and citations measure that).
A hand check of 5 items records where a person disagrees with the judge (summary.md).

The judge also gets the context the assistant was given in its system prompt: today's date, the
calendar and the user's employee ID. Without it, "you are asking on Wednesday 6 January" counted
as unsupported although the assistant was told exactly that (found 16 Dec, see
docs/how-it-works/18-evaluation.md).

Each answer is judged VOTES times and the median score counts. One call alone proved noisy:
re-judging identical answers flipped 14 of about 70 verdicts both ways, including a 0 for a claim
the evidence states three times (OpenRouter's hosts don't all honour the seed). The median of
three cancels out a single bad call; the votes are kept, so disagreement can be measured.
"""

from __future__ import annotations

import json
import re
from datetime import date
from statistics import median_low

from agent.llm import Llm, LlmError
from agent.prompts import calendar, long_date

JUDGE_PROMPT = """You check whether an HR assistant's answer is grounded in its evidence.

The evidence is the context the assistant was given (today's date, a calendar and the user's
employee ID) and the JSON its tools returned: policy passages, employee data and computed
compliance results. It is the only source of truth. Do not use your own knowledge. A date or
weekday that appears in the context or the evidence is supported.

List every factual claim in the answer about Harborlight policy, the employee's data, numbers,
dates, deadlines, eligibility, approvals or contacts. For each, decide whether the evidence
supports it. These are not claims: greetings, offers of further help, labelled recommendations
that follow from supported facts, and restating the user's own question.

Score:
- 1   every claim is supported
- 0.5 the main conclusion is supported, but one or more minor details are not
- 0   the main conclusion, or a key number, date, eligibility or outcome, is unsupported or
      contradicted by the evidence

Reply with JSON only, no other text:
{"score": 1 | 0.5 | 0, "unsupported": ["each unsupported claim, quoted or paraphrased"]}"""

VOTES = 3
EVIDENCE_LIMIT = 24000  # characters; enough for 8 tool results, keeps the judge call cheap


def evidence_text(tool_results: list[dict]) -> str:
    """The tool outputs as compact JSON, in call order, cut to EVIDENCE_LIMIT."""
    parts = [
        f"## {r['name']}\n{json.dumps(r['content'], ensure_ascii=False, separators=(',', ':'))}"
        for r in tool_results
        if r.get("content") is not None
    ]
    return "\n\n".join(parts)[:EVIDENCE_LIMIT] or "(no tool results)"


def context_text(today: date, employee_id: str | None) -> str:
    """The facts the assistant's system prompt gave it, in the same form."""
    return (
        f"Today is {long_date(today)} ({today.isoformat()}). "
        f"The user's employee ID is {employee_id or 'not given'}.\n"
        f"Calendar (one week per line, Monday to Sunday):\n{calendar(today)}"
    )


def parse_verdict(text: str | None) -> dict | None:
    """{"score", "unsupported"} from the judge's reply, or None if it can't be read."""
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    score = data.get("score")
    if score not in (0, 0.5, 1):
        return None
    unsupported = data.get("unsupported") or []
    return {"score": float(score), "unsupported": [str(u) for u in unsupported]}


async def judge(
    question: str,
    answer: str,
    tool_results: list[dict],
    llm: Llm,
    *,
    today: date,
    employee_id: str | None,
    votes: int = VOTES,
) -> dict:
    """The median of `votes` judge calls:
    {"score": 0|0.5|1 or None, "unsupported": [...], "votes": [...], "error": str|None}.
    `unsupported` comes from a vote that gave the median score."""
    messages = [
        {"role": "system", "content": JUDGE_PROMPT},
        {
            "role": "user",
            "content": f"# Question\n{question}\n\n# Answer\n{answer}\n\n"
            f"# Context the assistant was given\n{context_text(today, employee_id)}\n\n"
            f"# Evidence\n{evidence_text(tool_results)}",
        },
    ]
    verdicts, errors = [], []
    for _ in range(votes):
        try:
            reply = await llm.complete(messages, None)
        except LlmError as e:
            errors.append(e.message)
            continue
        verdict = parse_verdict(reply.content)
        if verdict is None:
            errors.append(f"unreadable: {reply.content!r:.200}")
        else:
            verdicts.append(verdict)
    if not verdicts:
        return {"score": None, "unsupported": [], "votes": [], "error": "; ".join(errors)}
    score = median_low([v["score"] for v in verdicts])  # stays on the rubric (0, 0.5, 1)
    chosen = next(v for v in verdicts if v["score"] == score)
    return {
        "score": score,
        "unsupported": chosen["unsupported"],
        "votes": [v["score"] for v in verdicts],
        "error": "; ".join(errors) or None,
    }
