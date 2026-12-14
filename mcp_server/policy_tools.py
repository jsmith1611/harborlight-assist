"""Policy tools: search the index, and read a whole policy section.

    search_policy_documents  question → the best-matching chunks, with scores and citations
    get_policy_section       doc_id (+ section) → the full text under that heading

Search finds *where* the answer is; get_policy_section reads *all* of it. A chunk can be one
piece of a long section, or a parent heading whose details sit in subsections, so the agent
can follow a search hit with a full read when it needs the complete rule.

The logic lives here, apart from server.py, so tests can call it directly without starting an
MCP server.
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from mcp_server.errors import ErrorCode, ToolResult
from rag import index
from rag.models import Document
from rag.parsers import REPO_ROOT, parse_corpus
from rag.retriever import Retriever

# The 12 policy categories, in the order of the fact sheet. Listed in the tool schema so the LLM
# sees the valid values; a test checks they match the index.
Category = Literal[
    "pto",
    "holidays",
    "remote_work",
    "expenses",
    "security",
    "benefits",
    "onboarding",
    "equipment",
    "leave",
    "conduct",
    "payroll",
    "hr_cases",
]

NO_MATCH_NOTE = (
    "No policy text matched well enough. Do not answer from general knowledge: say the "
    "policies don't cover this and suggest contacting People Operations (POL-ESC-012)."
)


class PolicyHit(BaseModel):
    doc_id: str
    title: str
    section: str
    category: str
    citation: str  # "[POL-PTO-001 §Accrual › Carryover]", ready to paste into an answer
    snippet: str  # the chunk's full text
    score: float


class SearchResult(ToolResult):
    query: str = ""
    results: list[PolicyHit] = []
    note: str | None = None  # guidance when nothing matched


class SectionResult(ToolResult):
    doc_id: str = ""
    title: str = ""
    version: str = ""
    effective_date: str = ""
    owner: str = ""
    category: str = ""
    source_file: str = ""
    section: str | None = None  # null when only the outline was asked for
    citation: str | None = None
    text: str | None = None  # the section and all its subsections
    subsections: list[str] = []
    outline: list[str] = []  # every section in the document, when no section was given


class PolicyTools:
    def __init__(
        self,
        index_path: Path = index.INDEX_DIR,
        collection: str = index.COLLECTION,
        corpus: Path = REPO_ROOT / "corpus",
    ):
        self.index_path, self.collection, self.corpus = index_path, collection, corpus

    # Loaded on first use, so the server starts (and answers list_tools) quickly. If the index
    # is missing, the error is not cached: building it later makes the next call work.
    @cached_property
    def retriever(self) -> Retriever:
        return Retriever(path=self.index_path, name=self.collection)

    @cached_property
    def documents(self) -> dict[str, Document]:
        return {d.doc_id: d for d in parse_corpus(self.corpus)}

    def search(self, query: str, k: int = 5, category: str | None = None) -> SearchResult:
        try:
            retriever = self.retriever
        except RuntimeError as e:
            return SearchResult.failed(ErrorCode.INDEX_UNAVAILABLE, str(e))
        try:
            hits = retriever.search(query, k, category=category)
        except ValueError as e:  # empty query, k out of range, unknown category
            return SearchResult.failed(ErrorCode.INVALID_ARGS, str(e))
        return SearchResult(
            query=query,
            results=[
                PolicyHit(
                    doc_id=h.doc_id,
                    title=h.title,
                    section=h.section,
                    category=h.category,
                    citation=h.citation,
                    snippet=h.text,
                    score=h.score,
                )
                for h in hits
            ],
            note=None if hits else NO_MATCH_NOTE,
        )

    def get_section(self, doc_id: str, section: str | None = None) -> SectionResult:
        doc = self.documents.get(doc_id.strip().upper())
        if doc is None:
            return SectionResult.failed(
                ErrorCode.DOC_NOT_FOUND,
                f"No policy {doc_id!r}. Known doc_ids: {sorted(self.documents)}",
            )
        names = headings(doc)
        about = SectionResult(
            doc_id=doc.doc_id,
            title=doc.title,
            version=doc.version,
            effective_date=doc.effective_date,
            owner=doc.owner,
            category=doc.category,
            source_file=doc.source_file,
        )
        if not section or not section.strip():
            return about.model_copy(update={"outline": names})

        matches = find_sections(names, section)
        if not matches:
            return SectionResult.failed(
                ErrorCode.SECTION_NOT_FOUND,
                f"{doc.doc_id} has no section matching {section!r}. Sections: {names}",
            )
        if len(matches) > 1:
            return SectionResult.failed(
                ErrorCode.SECTION_AMBIGUOUS,
                f"{section!r} matches several sections of {doc.doc_id}; pick one: {matches}",
            )
        name = matches[0]
        inside = [s for s in doc.sections if s.name == name or s.name.startswith(name + " › ")]
        # The section's own text (if it has any before its first subheading), then each
        # subsection under its heading path.
        parts = [s.text if s.name == name else f"{s.name}\n{s.text}" for s in inside]
        return about.model_copy(
            update={
                "section": name,
                "citation": f"[{doc.doc_id} §{name}]",
                "text": "\n\n".join(p for p in parts if p.strip()),
                "subsections": [s.name for s in inside if s.name != name],
            }
        )


def headings(doc: Document) -> list[str]:
    """Every heading path in the document, in order, including parent headings that have no
    text of their own (e.g. "Where You Can Work in the US", which goes straight to an H3)."""
    names: list[str] = []
    for s in doc.sections:
        for depth in range(1, len(s.heading_path) + 1):
            name = " › ".join(s.heading_path[:depth])
            if name not in names:
                names.append(name)
    return names


def find_sections(names: list[str], query: str) -> list[str]:
    """Section names matching `query`, most specific rule first:
    the full heading path, then the last heading alone, then any part of the path.
    If one match contains all the others (a heading and its subsections), it alone is returned.
    Case-insensitive; "§" and ">" (for "›") are accepted, since an LLM may type them."""
    q = " ".join(query.replace("§", "").replace(">", "›").split()).lower()
    for rule in (
        lambda n: n.lower() == q,
        lambda n: n.split(" › ")[-1].lower() == q,
        lambda n: q in n.lower(),
    ):
        found = [n for n in names if rule(n)]
        if len(found) > 1:
            # "International" matches a heading and everything under it: that heading is meant.
            parents = [p for p in found if all(n == p or n.startswith(p + " › ") for n in found)]
            found = parents or found
        if found:
            return found
    return []
