"""Groundedness judge (R-9.2): an LLM checks whether an answer's claims are backed by the evidence
the agent actually had (its tool results), with a fixed rubric at temperature 0 and seed 42.

The judge sees the evidence, not the gold answer: groundedness asks "is every claim supported by
what was retrieved?", not "is it the right answer?" (key facts and citations measure that).
A hand check of 5 items records where a person disagrees with the judge (summary.md).
"""

from __future__ import annotations

import json
import re

from agent.llm import Llm, LlmError

JUDGE_PROMPT = """You check whether an HR assistant's answer is grounded in its evidence.

The evidence is the JSON the assistant's tools returned: policy passages, employee data and
computed compliance results. It is the only source of truth. Do not use your own knowledge.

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

EVIDENCE_LIMIT = 24000  # characters; enough for 8 tool results, keeps the judge call cheap


def evidence_text(tool_results: list[dict]) -> str:
    """The tool outputs as compact JSON, in call order, cut to EVIDENCE_LIMIT."""
    parts = [
        f"## {r['name']}\n{json.dumps(r['content'], ensure_ascii=False, separators=(',', ':'))}"
        for r in tool_results
        if r.get("content") is not None
    ]
    return "\n\n".join(parts)[:EVIDENCE_LIMIT] or "(no tool results)"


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


async def judge(question: str, answer: str, tool_results: list[dict], llm: Llm) -> dict:
    """One verdict: {"score": 0|0.5|1 or None, "unsupported": [...], "error": str|None}."""
    messages = [
        {"role": "system", "content": JUDGE_PROMPT},
        {
            "role": "user",
            "content": f"# Question\n{question}\n\n# Answer\n{answer}\n\n"
            f"# Evidence\n{evidence_text(tool_results)}",
        },
    ]
    try:
        reply = await llm.complete(messages, None)
    except LlmError as e:
        return {"score": None, "unsupported": [], "error": e.message}
    verdict = parse_verdict(reply.content)
    if verdict is None:
        return {"score": None, "unsupported": [], "error": f"unreadable: {reply.content!r:.200}"}
    return {**verdict, "error": None}
