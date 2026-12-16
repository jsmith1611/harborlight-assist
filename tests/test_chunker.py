"""Chunker tests: windows respect the budget, keep whole lines, overlap, and IDs are stable."""

import pytest

from rag.chunker import (
    DEFAULT_MAX_TOKENS,
    chunk_corpus,
    chunk_document,
    chunk_document_fixed,
    windows,
)
from rag.models import Document, Section
from rag.parsers import parse_corpus
from rag.tokens import count_tokens, token_spans


def words(text: str) -> int:
    """Simple stand-in token counter for the window tests: one token per word."""
    return len(text.split())


# --- Window packing (fake counter: exact and fast) -----------------------------------------
LINES = [f"line{i:02d} " + " ".join(["word"] * 9) for i in range(30)]  # 30 lines x 10 words


def test_windows_respect_budget_and_keep_whole_lines():
    result = windows("\n".join(LINES), budget=50, overlap=15, count=words)
    assert len(result) > 1
    for w in result:
        assert words(w) + w.count("\n") + 1 <= 50  # +1 per line break, as packed
        assert all(line in LINES for line in w.split("\n"))  # no line is ever cut


def test_windows_cover_everything_in_order_with_overlap():
    result = windows("\n".join(LINES), budget=50, overlap=15, count=words)
    seen = [line for w in result for line in w.split("\n")]
    assert sorted(set(seen)) == LINES  # every line appears
    for a, b in zip(result, result[1:], strict=False):
        assert a.split("\n")[-1] == b.split("\n")[0]  # next window repeats the last line


def test_zero_overlap_means_no_repeated_lines():
    result = windows("\n".join(LINES), budget=50, overlap=0, count=words)
    seen = [line for w in result for line in w.split("\n")]
    assert seen == LINES


def test_a_line_longer_than_the_budget_is_split_at_sentences_then_words():
    long_line = "First sentence is here. " + " ".join(["filler"] * 40) + ". Last one."
    result = windows(long_line, budget=12, overlap=0, count=words)
    assert all(words(w) <= 12 for w in result)
    assert result[0] == "First sentence is here."
    assert " ".join(result).split() == long_line.split()  # nothing lost or reordered


# --- Real corpus, real tokenizer ------------------------------------------------------------
@pytest.fixture(scope="module")
def docs():
    return parse_corpus()


@pytest.fixture(scope="module")
def chunks(docs):
    return chunk_corpus(docs)


def test_every_chunk_fits_the_budget(chunks):
    for c in chunks:
        assert c.token_count <= DEFAULT_MAX_TOKENS, c.chunk_id
        assert c.token_count == count_tokens(c.embed_text)


def test_chunks_carry_citation_metadata_and_context_header(chunks):
    for c in chunks:
        meta = c.metadata()
        for field in (
            "doc_id",
            "title",
            "section",
            "category",
            "source_file",
            "chunk_index",
            "text",
        ):
            assert meta[field] != "" and meta[field] is not None, (c.chunk_id, field)
        assert c.embed_text == f"{c.title} › {c.section}\n{c.text}"


def test_chunks_never_cross_sections(docs, chunks):
    by_section = {(d.doc_id, s.name): s.text for d in docs for s in d.sections}
    for c in chunks:
        section_text = by_section[(c.doc_id, c.section)]
        assert all(line in section_text for line in c.text.split("\n")), c.chunk_id


def test_short_sections_become_exactly_one_chunk(docs, chunks):
    pto = next(d for d in docs if d.doc_id == "POL-PTO-001")
    part_time = next(s for s in pto.sections if s.name == "Accrual › Part-time employees")
    matching = [c for c in chunks if c.doc_id == "POL-PTO-001" and c.section == part_time.name]
    assert len(matching) == 1 and matching[0].text == part_time.text


def test_chunk_ids_are_unique_and_stable(docs, chunks):
    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids))
    assert ids == [c.chunk_id for c in chunk_corpus(docs)]  # same input, same IDs
    assert all(c.chunk_id.startswith(c.doc_id + "-") for c in chunks)


def test_chunk_index_counts_up_within_each_document(chunks):
    for doc_id in {c.doc_id for c in chunks}:
        idx = [c.chunk_index for c in chunks if c.doc_id == doc_id]
        assert idx == list(range(len(idx)))


def test_sizes_over_the_model_limit_are_rejected():
    doc = Document(
        "POL-X-1", "T", "1", "2027-01-01", "o", "c", "f", "markdown", [Section(("S",), "x")]
    )
    with pytest.raises(ValueError):
        chunk_document(doc, max_tokens=600)  # bge-small reads at most 512 tokens
    with pytest.raises(ValueError):
        chunk_document(doc, max_tokens=100, overlap=100)


# --- Heading-blind baseline (chunk-size comparison only) -----------------------------------
def test_fixed_baseline_cuts_exact_windows_with_overlap(docs):
    doc = next(d for d in docs if d.doc_id == "POL-PTO-001")
    fixed = chunk_document_fixed(doc, max_tokens=120, overlap=20)
    assert len(fixed) > 3
    assert all(c.token_count == 120 for c in fixed[:-1])  # only the last window is shorter
    assert all(c.embed_text == c.text for c in fixed)  # no context header
    for before, after in zip(fixed, fixed[1:], strict=False):
        spans = token_spans(before.text)
        tail = before.text[spans[-20][0] :]
        assert after.text.startswith(tail)  # the last 20 tokens repeat


def test_fixed_baseline_crosses_sections_and_ids_are_stable(docs):
    fixed = chunk_corpus(docs, "fixed")
    ids = [c.chunk_id for c in fixed]
    assert len(ids) == len(set(ids)) and ids == [c.chunk_id for c in chunk_corpus(docs, "fixed")]
    sections = {(d.doc_id, s.name): s.text for d in docs for s in d.sections}
    assert any(c.text.strip() not in sections[(c.doc_id, c.section)] for c in fixed)
    assert all((c.doc_id, c.section) in sections for c in fixed)  # still citable
