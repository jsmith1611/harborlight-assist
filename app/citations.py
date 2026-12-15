"""The citations list under an answer: each kept citation, with the policy text it points to.

The answer cites sections like [POL-PTO-001 §Requesting PTO › Notice and approval]. The UI
shows each one with a snippet, so the reader can check the claim without opening the document
(R-6.1). The snippet comes from what the tools actually returned this turn: a search result's
text, or a retrieved section. A citation backed only by a compliance rule has no text of its
own, so its snippet is empty.
"""

from __future__ import annotations

from typing import Any

from agent.guardrails import CITATION, SEPARATOR
from agent.mcp_client import ToolCallResult

SNIPPET_CHARS = 400


def citations_with_snippets(
    cited: list[str], tool_results: list[ToolCallResult]
) -> list[dict[str, Any]]:
    texts = _texts_by_citation(tool_results)
    items = []
    for citation in cited:
        match = CITATION.fullmatch(citation)
        if not match:
            continue
        doc_id, section = match.group(1), match.group(2).strip()
        text = texts.get(citation) or _related_text(doc_id, section, texts)
        items.append(
            {"citation": citation, "doc_id": doc_id, "section": section, "snippet": _cut(text)}
        )
    return items


def _texts_by_citation(tool_results: list[ToolCallResult]) -> dict[str, str]:
    """citation → the longest text any tool returned for it."""
    found: dict[str, str] = {}

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            citation, text = value.get("citation"), value.get("snippet") or value.get("text")
            is_text = isinstance(citation, str) and isinstance(text, str)
            if is_text and len(text) > len(found.get(citation, "")):
                found[citation] = text
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    for result in tool_results:
        if result.ok and result.content:
            walk(result.content)
    return found


def _related_text(doc_id: str, section: str, texts: dict[str, str]) -> str:
    """A parent or child section's text, for a citation the citation check accepted that way."""
    path = section.split(SEPARATOR)
    for citation, text in texts.items():
        match = CITATION.fullmatch(citation)
        if match and match.group(1) == doc_id:
            other = match.group(2).strip().split(SEPARATOR)
            shorter = min(len(path), len(other))
            if path[:shorter] == other[:shorter]:
                return text
    return ""


def _cut(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= SNIPPET_CHARS:
        return text
    return text[:SNIPPET_CHARS].rsplit(" ", 1)[0] + " …"
