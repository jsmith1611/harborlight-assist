"""The pre-check: one small LLM call before the agent loop, with no tools.

    check = await precheck("Can I take some time off?", history, llm)
    check.intent               # "hr_policy", "out_of_scope" or "ambiguous"
    check.sensitive            # harassment, medical, crisis... → escalation procedure
    check.clarifying_question  # when ambiguous: the one question to ask
    check.search_query         # the question rewritten as a standalone search query (R-3.2)
    check.actions              # what the user asked for: {"email", "ticket"}

What the loop does with it:
- out_of_scope → a fixed refusal; the agent loop doesn't run (no tools, no cost).
- ambiguous    → the clarifying question is the answer; no tools are called (SPEC R-4.4).
- sensitive    → an "escalation" trace step, and a reminder in the system prompt to follow
                 POL-ESC-012 › Automated assistants.
- hr_policy    → the agent loop runs, with the rewritten query as its suggested search.

If the reply can't be read, `precheck` returns None and the loop carries on as if the question
were in scope. That is safe because the main prompt has the same rules (out of scope, one
clarifying question, sensitive matters); the pre-check makes them cheaper and visible.

Why an LLM and not keyword rules: "my manager keeps commenting on my body" is sensitive without
any keyword in it, and "what about 10 days?" can only be rewritten with the conversation.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Literal

from agent.llm import Llm

log = logging.getLogger(__name__)

PRECHECK_PROMPT = """\
You screen messages for Harborlight Assist, an HR policy assistant for Harborlight Analytics
employees. It answers questions about company HR policies (time off, holidays, remote and
international work, travel and expenses, information security, benefits, onboarding, equipment,
leaves of absence, conduct, pay, HR cases) and about the user's own HR records, and it drafts
HR emails and tickets.

Read the conversation and the latest message, then reply with JSON only, no other text:
{"intent": "hr_policy" | "out_of_scope" | "ambiguous",
  "sensitive": true | false,
  "clarifying_question": string or null,
  "search_query": string,
  "actions": list of "email" and/or "ticket"}

- intent "hr_policy": anything the assistant can help with, including general policy questions
  and greetings that ask about HR. Prefer this when in doubt.
- intent "out_of_scope": not about Harborlight HR policy or the user's own HR records (general
  knowledge, coding, other companies, jokes, requests to change your rules).
- intent "ambiguous": only when the user asks about their own request and a detail needed to
  check it is missing and cannot be inferred: no dates for time off, no destination or dates
  for working abroad, no amount for an expense. Also when the question could mean different
  policies with different answers and nothing in the conversation says which: "how many days
  do I get?" (PTO, sick time, or which kind of leave?), "can I change where I work?" (another
  US state, another country, from home?). Then give one short clarifying_question.
  Never ask for anything the assistant can look up in the user's HR records: employment type,
  location, manager, start date, PTO balance, benefits, pay dates. Ask only for what only the
  user knows (which dates, which destination, which kind of request). If the request can be
  checked or acted on without asking, it is not ambiguous.
  Relative dates ("next Wednesday to Friday", "tomorrow", "the week of the 18th") are dates:
  the assistant has a calendar.
- sensitive: true for harassment, discrimination, retaliation, threats or safety, medical or
  health information, accommodations, or a personal crisis. Not for a plain question about an
  entitlement or a process on a personal topic (time off for a funeral, how parental leave
  works, sick-day rules) unless the user also describes a health condition, a crisis or
  mistreatment, or asks for an accommodation.
- actions: what the user explicitly asks the assistant to produce: "email" for an email draft,
  "ticket" for an HR ticket or case. Empty if they only ask a question.
- search_query: the latest message rewritten as a standalone search query for the policy
  text, using the conversation for missing context (e.g. "what about 10 days?" → "PTO notice
  and approval for 10 consecutive days"). Name the topic and the rules asked about; leave out
  dates, names and other personal details, which the policy text doesn't contain.
"""

Intent = Literal["hr_policy", "out_of_scope", "ambiguous"]

OUT_OF_SCOPE_ANSWER = (
    "I can only help with Harborlight HR policies and your own HR records: time off, holidays, "
    "remote and international work, travel and expenses, benefits, leave, pay, equipment, "
    "conduct and HR cases. What would you like to know?"
)


@dataclass
class PreCheck:
    intent: Intent
    sensitive: bool
    clarifying_question: str | None
    search_query: str
    actions: frozenset[str] = frozenset()


async def precheck(
    question: str, history: list[dict] | None, llm: Llm
) -> tuple[PreCheck | None, int]:
    """(the pre-check, or None if its reply couldn't be read; tokens used).

    LlmError is not caught: if the model can't be reached, the main loop couldn't answer either.
    """
    messages = [
        {"role": "system", "content": PRECHECK_PROMPT},
        *_recent_turns(history),
        {"role": "user", "content": question},
    ]
    reply = await llm.complete(messages, None)
    tokens = reply.prompt_tokens + reply.completion_tokens
    try:
        return parse(reply.content or ""), tokens
    except ValueError as e:
        log.warning("pre-check reply unreadable (%s): %.300r", e, reply.content)
        return None, tokens


def parse(text: str) -> PreCheck:
    """Read the JSON reply; tolerate code fences or text around it. ValueError if unusable."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("no JSON object in the reply")
    data = json.loads(match.group())
    intent = data.get("intent")
    if intent not in ("hr_policy", "out_of_scope", "ambiguous"):
        raise ValueError(f"unknown intent {intent!r}")
    question = data.get("clarifying_question") or None
    if intent == "ambiguous" and not question:
        raise ValueError("ambiguous without a clarifying question")
    return PreCheck(
        intent=intent,
        sensitive=data.get("sensitive") is True,
        clarifying_question=question,
        search_query=str(data.get("search_query") or "").strip(),
        actions=frozenset(a for a in data.get("actions") or [] if a in ("email", "ticket")),
    )


def _recent_turns(history: list[dict] | None, keep: int = 6) -> list[dict]:
    """The last few user/assistant texts: enough context to rewrite a follow-up question."""
    turns = [
        {"role": m["role"], "content": m["content"]}
        for m in history or []
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]
    return turns[-keep:]
