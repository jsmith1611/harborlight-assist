"""Guardrails: rules checked in code, whatever the LLM does.

    check_employee_scope(arguments, "E1007")  → an error message, or None if the call may run
    supported_citations(tool_results)         → the sections the tools actually returned
    check_citations(answer, supported)        → CitationCheck(answer, kept, removed)

**Employee scope.** The user picks who they are in the app (R-4.6). Tools that take an
employee_id may only be called with that ID, so a question like "what is E1004's balance?"
can't read someone else's records, whatever the prompt or an injected instruction says.

**Citations.** Every policy citation in an answer must point to a section a tool returned this
turn: a search result, a retrieved section, a compliance rule or a `policy_refs` entry. A
citation that doesn't is removed and reported in the trace, and counted by the evaluation
(citation accuracy). Citing a parent or child of a returned section is accepted: having read
"Accrual › Carryover", citing "Accrual" is fair. Format slips are repaired first; gpt-oss writes
citations as 【[POL-PTO-001 §Accrual]】.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from agent.mcp_client import ToolCallResult

CITATION = re.compile(r"\[(POL-[A-Z]{3}-\d{3}) §([^\]]+)\]")
# 【...】 holding a citation becomes the plain citation; any other 【...】 (e.g. 【tool result】)
# is not a citation of policy text and is removed.
FANCY_WITH_CITATION = re.compile(r"【\s*\[?(POL-[A-Z]{3}-\d{3} §[^\]】]+?)\]?\s*】")
FANCY_OTHER = re.compile(r"\s?【[^】]*】")
# [check_policy_compliance alternatives]: a tool name in brackets is not a policy citation.
TOOL_NAME_IN_BRACKETS = re.compile(r"\s?\[[a-z]+(?:_[a-z]+)+\b[^\]]*\](?!\()")
# Models sometimes write the IDs with look-alike hyphens: POL‑SEC‑005 (U+2011).
POLICY_ID_HYPHENS = re.compile(r"POL[‐-―−]([A-Z]{3})[‐-―−](\d{3})")
SEPARATOR = " › "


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
    text = FANCY_WITH_CITATION.sub(r" [\1]", text)
    check = CitationCheck(answer="")
    for pattern in (FANCY_OTHER, TOOL_NAME_IN_BRACKETS):
        check.removed.extend(m.group().strip() for m in pattern.finditer(text))
        text = pattern.sub("", text)

    def keep_or_remove(match: re.Match[str]) -> str:
        doc_id, section = match.group(1), match.group(2).strip()
        if _is_supported(doc_id, section, supported):
            check.kept.append(match.group())
            return match.group()
        check.removed.append(match.group())
        return ""

    text = CITATION.sub(keep_or_remove, text)
    text = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", text)  # double spaces inside a line
    check.answer = re.sub(r"[ \t]+([.,;:])", r"\1", text)  # no space left before punctuation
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
