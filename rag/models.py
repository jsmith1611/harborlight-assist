"""The common shape every parser produces, whatever the source format.

A Document is the policy's metadata plus an ordered list of Sections. A Section is the text
under one heading, together with its heading path, e.g. ("Accrual", "Part-time employees").
The chunker (next step) only ever sees this shape, so it doesn't care whether a policy came
from Markdown, HTML or PDF.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Section:
    heading_path: tuple[str, ...]  # ("International Remote Work", "Examples"): H2, then H3
    text: str  # plain text under that heading, up to the next heading of any level

    @property
    def name(self) -> str:
        """Human-readable section label used in citations: 'Accrual › Part-time employees'."""
        return " › ".join(self.heading_path)


@dataclass
class Document:
    doc_id: str  # POL-PTO-001
    title: str
    version: str
    effective_date: str  # ISO date
    owner: str
    category: str  # retrieval filter value, e.g. "pto", "remote_work"
    source_file: str  # path relative to the repo, e.g. corpus/POL-PTO-001-paid-time-off.md
    source_format: str  # "markdown" | "html" | "pdf"
    sections: list[Section] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return sum(len(s.text.split()) for s in self.sections)
