"""Chunker: split parsed sections into retrieval-sized pieces with citation metadata.

Rules, in order:

1. **Never cross a heading.** Each chunk comes from exactly one section, so it can always be
   cited as one section, and unrelated rules never share a chunk.
2. **Short sections stay whole.** If a section fits in `max_tokens`, it is one chunk.
3. **Long sections are split into overlapping windows** of up to `max_tokens`, by whole lines.
   A line is a paragraph, list item or table row, so a window never cuts a rule in half. Each
   window after the first repeats the last ~`overlap` tokens of the window before, so a rule
   near a boundary appears in full in at least one chunk. A single line longer than the
   budget, which is rare, is split at sentence ends, and as a last resort by words.
4. **Each chunk gets a context header** before it is embedded:
       "Paid Time Off & Sick Time Policy › Accrual › Part-time employees"
   An answer such as "Yes, with the VPN on." means little alone. With the header, the embedding
   knows which policy and topic it belongs to. The header counts toward `max_tokens`.
5. **Chunk IDs are stable:** a hash of doc_id + section + position. Re-running ingestion on the
   same documents gives the same IDs (R-1.3), so results, citations and eval runs stay comparable.

`chunk_document_fixed` is a baseline for the chunk-size comparison only (Phase 7): it ignores
rules 1-4, running the whole policy together and cutting it every `max_tokens` tokens. The app
never uses it.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass

from rag.models import Document, Section
from rag.tokens import MODEL_MAX_TOKENS, count_tokens, token_spans

DEFAULT_MAX_TOKENS = 350
DEFAULT_OVERLAP = 50


@dataclass(frozen=True)
class Chunk:
    chunk_id: str  # POL-PTO-001-6f1d2c9a4b7e
    doc_id: str
    title: str
    section: str  # heading path as text: "Accrual › Part-time employees"
    category: str
    source_file: str
    chunk_index: int  # position of this chunk within its document, from 0
    text: str  # the policy text shown in citations
    embed_text: str  # context header + text: what gets embedded
    token_count: int  # tokens in embed_text

    def metadata(self) -> dict:
        """Everything except the texts, for the vector store (R-2.7)."""
        d = asdict(self)
        d.pop("embed_text")
        return d


def chunk_id(doc_id: str, section: str, position: int) -> str:
    digest = hashlib.sha1(f"{doc_id}|{section}|{position}".encode()).hexdigest()[:12]
    return f"{doc_id}-{digest}"


def context_header(doc: Document, section: Section) -> str:
    return " › ".join((doc.title, *section.heading_path))


# --- Splitting a long section into windows -------------------------------------------------
def _split_long_line(line: str, budget: int, count: Callable[[str], int]) -> list[str]:
    """A single line over budget: split at sentence ends, then by words if still too long."""
    pieces: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", line):
        if count(sentence) <= budget:
            pieces.append(sentence)
            continue
        words, current = sentence.split(), []
        for word in words:
            if current and count(" ".join([*current, word])) > budget:
                pieces.append(" ".join(current))
                current = []
            current.append(word)
        if current:
            pieces.append(" ".join(current))
    return pieces


def windows(text: str, budget: int, overlap: int, count: Callable[[str], int]) -> list[str]:
    """Pack whole lines into windows of at most `budget` tokens, overlapping by ~`overlap`."""
    units: list[str] = []
    for line in text.split("\n"):
        units.extend([line] if count(line) <= budget else _split_long_line(line, budget, count))
    sizes = [count(u) + 1 for u in units]  # +1 for the line break between units

    result, start = [], 0
    while start < len(units):
        end, used = start, 0
        while end < len(units) and used + sizes[end] <= budget:
            used += sizes[end]
            end += 1
        end = max(end, start + 1)  # always make progress
        result.append("\n".join(units[start:end]))
        if end >= len(units):
            break
        # next window starts far enough back to repeat ~`overlap` tokens of whole lines,
        # but always at least one line further on than this window started
        back, carried = end, 0
        while back - 1 > start and carried + sizes[back - 1] <= overlap:
            back -= 1
            carried += sizes[back]
        start = back
    return result


# --- Public entry points -------------------------------------------------------------------
def chunk_document(
    doc: Document,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap: int = DEFAULT_OVERLAP,
    count: Callable[[str], int] = count_tokens,
) -> list[Chunk]:
    if not 0 <= overlap < max_tokens <= MODEL_MAX_TOKENS - 2:
        raise ValueError(f"need 0 <= overlap < max_tokens <= {MODEL_MAX_TOKENS - 2}")
    chunks: list[Chunk] = []
    for section in doc.sections:
        header = context_header(doc, section)
        budget = max_tokens - count(header) - 1  # room left for policy text after the header
        for position, text in enumerate(windows(section.text, budget, overlap, count)):
            embed_text = f"{header}\n{text}"
            chunks.append(
                Chunk(
                    chunk_id=chunk_id(doc.doc_id, section.name, position),
                    doc_id=doc.doc_id,
                    title=doc.title,
                    section=section.name,
                    category=doc.category,
                    source_file=doc.source_file,
                    chunk_index=len(chunks),
                    text=text,
                    embed_text=embed_text,
                    token_count=count(embed_text),
                )
            )
    return chunks


def chunk_document_fixed(
    doc: Document, max_tokens: int = DEFAULT_MAX_TOKENS, overlap: int = DEFAULT_OVERLAP
) -> list[Chunk]:
    """Heading-blind baseline: the policy as one text (headings kept as plain lines), cut into
    windows of exactly `max_tokens` tokens, each repeating the last `overlap` tokens of the one
    before. No context header, no respect for sections, lines or sentences. A chunk is labelled
    with the section it starts in, so it can still be cited."""
    if not 0 <= overlap < max_tokens <= MODEL_MAX_TOKENS - 2:
        raise ValueError(f"need 0 <= overlap < max_tokens <= {MODEL_MAX_TOKENS - 2}")
    parts, starts, offset = [], [], 0  # starts: (character offset, section) per section
    for section in doc.sections:
        block = "\n".join((*section.heading_path[-1:], section.text))
        starts.append((offset, section))
        parts.append(block)
        offset += len(block) + 1
    text = "\n".join(parts)
    spans = token_spans(text)
    chunks: list[Chunk] = []
    for position, first in enumerate(range(0, max(len(spans), 1), max_tokens - overlap)):
        window = spans[first : first + max_tokens]
        if not window:
            break
        piece = text[window[0][0] : window[-1][1]]
        section = next(s for at, s in reversed(starts) if at <= window[0][0])
        chunks.append(
            Chunk(
                chunk_id=chunk_id(doc.doc_id, f"fixed|{section.name}", position),
                doc_id=doc.doc_id,
                title=doc.title,
                section=section.name,
                category=doc.category,
                source_file=doc.source_file,
                chunk_index=position,
                text=piece,
                embed_text=piece,
                token_count=len(window),
            )
        )
        if first + max_tokens >= len(spans):
            break
    return chunks


CHUNKERS = {"heading": chunk_document, "fixed": chunk_document_fixed}


def chunk_corpus(docs: Iterable[Document], chunker: str = "heading", **kwargs) -> list[Chunk]:
    return [c for d in docs for c in CHUNKERS[chunker](d, **kwargs)]


def main(argv: list[str]) -> None:
    """Demo helper.  python -m rag.chunker                 -> chunk statistics for the corpus
    python -m rag.chunker POL-RMT-003 "International"     -> show matching chunks in full
    Options: --max-tokens N --overlap N"""
    from collections import Counter
    from statistics import mean, median

    from rag.parsers import parse_corpus

    opts = {"max_tokens": DEFAULT_MAX_TOKENS, "overlap": DEFAULT_OVERLAP}
    args = []
    it = iter(argv)
    for a in it:
        if a in ("--max-tokens", "--overlap"):
            opts[a[2:].replace("-", "_")] = int(next(it))
        else:
            args.append(a)
    chunks = chunk_corpus(parse_corpus(), **opts)
    if not args:
        sizes = [c.token_count for c in chunks]
        per_section = Counter((c.doc_id, c.section) for c in chunks)
        split = [k for k, n in per_section.items() if n > 1]
        print(
            f"{len(chunks)} chunks from {len({c.doc_id for c in chunks})} docs  "
            f"(max_tokens={opts['max_tokens']}, overlap={opts['overlap']})"
        )
        print(
            f"tokens per chunk: min {min(sizes)}, median {median(sizes):.0f}, "
            f"mean {mean(sizes):.0f}, max {max(sizes)}"
        )
        print(f"sections split into several windows: {len(split)} of {len(per_section)}")
        return
    for c in chunks:
        if c.doc_id == args[0].upper() and (len(args) == 1 or args[1].lower() in c.section.lower()):
            print(f"== {c.chunk_id}  [{c.token_count} tokens] ==\n{c.embed_text}\n")


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
