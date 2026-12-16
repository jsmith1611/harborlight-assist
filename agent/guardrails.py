"""Guardrails: rules checked in code, whatever the LLM does.

    check_employee_scope(arguments, "E1007")  → an error message, or None if the call may run
    supported_citations(tool_results)         → the sections the tools actually returned
    check_citations(answer, supported)        → CitationCheck(answer, kept, removed)
    check_contacts(answer, tool_results, also_known) → ContactCheck(answer, removed)

**Employee scope.** The user picks who they are in the app (R-4.6). Tools that take an
employee_id may only be called with that ID, so a question like "what is E1004's balance?"
can't read someone else's records, whatever the prompt or an injected instruction says.

**Citations.** Every policy citation in an answer must point to a section a tool returned this
turn: a search result, a retrieved section, a compliance rule or a `policy_refs` entry. A
citation that doesn't is removed and reported in the trace, and counted by the evaluation
(citation accuracy). Citing a parent or child of a returned section is accepted: having read
"Accrual › Carryover", citing "Accrual" is fair. Format slips are repaired first; gpt-oss writes
citations as 【[POL-PTO-001 §Accrual]】, and sometimes shortens the section to its last heading
(`[POL-PTO-001 §Notice and approval]` for "Requesting PTO › Notice and approval"), or writes
no-break spaces around the `›`, which become ordinary spaces. A shortened
section that matches exactly one returned section of that policy is expanded to the full path,
as get_policy_section accepts it; if it matches several, it is ambiguous and removed.

**Contact details.** Every phone number and email address in an answer must appear in a tool
result (or the system prompt). Seen live: in a harassment case the model gave the Ethics Line
as 555-123-4567; the policy says 1-800-555-0142. A wrong reporting number is the worst kind of
made-up fact, and contact details can be checked exactly, so an unknown one is replaced with a
pointer to the policy and reported in the trace.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from agent.mcp_client import ToolCallResult

CITATION = re.compile(r"\[(POL-[A-Z]{3}-\d{3}) §([^\]]+)\]")
# The same, with the space before it, so a removed citation takes its space along and nothing
# else in the answer is touched.
CITATION_WITH_SPACE = re.compile(r"[ \t]?" + CITATION.pattern)
# 【...】 holding a citation becomes the plain citation; any other 【...】 (e.g. 【tool result】)
# is not a citation of policy text and is removed.
FANCY_WITH_CITATION = re.compile(r"【\s*\[?(POL-[A-Z]{3}-\d{3} §[^\]】]+?)\]?\s*】")
FANCY_OTHER = re.compile(r"[ \t]?【[^】]*】")
# [check_policy_compliance alternatives]: a tool name in brackets is not a policy citation.
TOOL_NAME_IN_BRACKETS = re.compile(r"[ \t]?\[[a-z]+(?:_[a-z]+)+\b[^\]]*\](?!\()")
# Models sometimes write the IDs with look-alike hyphens: POL‑SEC‑005 (U+2011).
POLICY_ID_HYPHENS = re.compile(r"POL[‐-―−]([A-Z]{3})[‐-―−](\d{3})")
SEPARATOR = " › "
# Inside a citation, a no-break or narrow no-break space (seen live: "Work\u202f›\u202fWho") is an
# ordinary space, or a valid citation fails to match its section and is removed.
CITATION_SPAN = re.compile(r"\[POL-[^\]]*\]")
ODD_SPACES = re.compile(r"[\u00a0\u2007\u2009\u202f]")


def check_employee_scope(arguments: dict[str, Any], employee_id: str | None) -> str | None:
    """None if the call may run; otherwise the reason it may not (shown to the LLM)."""
    requested = arguments.get("employee_id")
    if requested is None:
        return None
    if employee_id is None:
        return (
            "No employee is selected. Ask the user to choose their employee profile in the app; "
            "meanwhile answer only the general policy."
        )
    if str(requested).strip().upper() != employee_id.upper():
        return (
            f"Not allowed: you may only use the signed-in employee's own ID ({employee_id}). "
            "Other employees' records are private."
        )
    return None


def supported_citations(tool_results: list[ToolCallResult]) -> set[tuple[str, str]]:
    """(doc_id, section) for every citation the tools returned this turn."""
    found: set[tuple[str, str]] = set()

    def walk(value: Any, key: str | None = None) -> None:
        if key == "outline":  # headings only: those sections' text was not retrieved
            return
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str) and key in ("citation", "policy_refs"):
            found.update((m.group(1), m.group(2).strip()) for m in CITATION.finditer(value))

    for result in tool_results:
        if result.ok and result.content:
            walk(result.content)
    return found


@dataclass
class CitationCheck:
    answer: str
    kept: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def check_citations(answer: str, supported: set[tuple[str, str]]) -> CitationCheck:
    """Repair the citation format, then remove citations no tool result supports."""
    text = POLICY_ID_HYPHENS.sub(r"POL-\1-\2", answer)
    text = CITATION_SPAN.sub(lambda m: ODD_SPACES.sub(" ", m.group()), text)
    text = FANCY_WITH_CITATION.sub(r" [\1]", text)
    check = CitationCheck(answer="")
    for pattern in (FANCY_OTHER, TOOL_NAME_IN_BRACKETS):
        check.removed.extend(m.group().strip() for m in pattern.finditer(text))
        text = pattern.sub("", text)

    def keep_or_remove(match: re.Match[str]) -> str:
        doc_id, section = match.group(1), match.group(2).strip()
        if _is_supported(doc_id, section, supported):
            check.kept.append(match.group().strip())
            return match.group()
        full = _expand_short(doc_id, section, supported)
        if full is not None:
            citation = f"[{doc_id} §{full}]"
            check.kept.append(citation)
            return match.group()[: match.start(1) - match.start() - 1] + citation
        check.removed.append(match.group().strip())
        return ""

    check.answer = CITATION_WITH_SPACE.sub(keep_or_remove, text)
    return check


def _is_supported(doc_id: str, section: str, supported: set[tuple[str, str]]) -> bool:
    path = section.split(SEPARATOR)
    for known_doc, known_section in supported:
        if known_doc != doc_id:
            continue
        known = known_section.split(SEPARATOR)
        shorter = min(len(path), len(known))
        if path[:shorter] == known[:shorter]:  # same section, or a parent or child of it
            return True
    return False


def _expand_short(doc_id: str, section: str, supported: set[tuple[str, str]]) -> str | None:
    """The one returned section of `doc_id` whose path ends with `section` (case ignored), e.g.
    "Notice and approval" → "Requesting PTO › Notice and approval"; None if none or several."""
    tail = [part.casefold() for part in section.split(SEPARATOR)]
    matches = {
        known
        for known_doc, known in supported
        if known_doc == doc_id
        and [part.casefold() for part in known.split(SEPARATOR)][-len(tail) :] == tail
    }
    return matches.pop() if len(matches) == 1 else None


_SEP = r"[\s.\-\u2010-\u2015]"  # space, dot, hyphen or a look-alike hyphen
PHONE = re.compile(
    rf"(?<![\w-])(?:\+?1{_SEP}?)?(?:\(\d{{3}}\)\s?|\d{{3}}{_SEP})\d{{3}}{_SEP}\d{{4}}(?![\w-])"
)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
UNVERIFIED_CONTACT = "(contact details not verified: see the policy)"


@dataclass
class ContactCheck:
    answer: str
    removed: list[str] = field(default_factory=list)


def check_contacts(
    answer: str, tool_results: list[ToolCallResult], also_known: str = ""
) -> ContactCheck:
    """Replace phone numbers and emails that no tool result (or `also_known`) contains."""
    known_text = also_known + " ".join(
        json.dumps(r.content, ensure_ascii=False) for r in tool_results if r.content
    )
    known_phones = {_digits(m.group()) for m in PHONE.finditer(known_text)}
    known_emails = {m.group().lower() for m in EMAIL.finditer(known_text)}
    check = ContactCheck(answer="")

    def phone(match: re.Match[str]) -> str:
        if _digits(match.group()) in known_phones:
            return match.group()
        check.removed.append(match.group())
        return UNVERIFIED_CONTACT

    def email(match: re.Match[str]) -> str:
        if match.group().lower().rstrip(".") in known_emails:
            return match.group()
        check.removed.append(match.group())
        return UNVERIFIED_CONTACT

    check.answer = EMAIL.sub(email, PHONE.sub(phone, answer))
    return check


def _digits(phone: str) -> str:
    """The last 10 digits: 1-800-555-0142, (800) 555-0142 and 800.555.0142 are the same."""
    return re.sub(r"\D", "", phone)[-10:]
