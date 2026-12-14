"""Retriever: top-k search with filters and a score threshold (step 4)."""

import pytest

from rag.retriever import MIN_SCORE, Retriever


@pytest.fixture
def retriever(index_path):
    return Retriever(path=index_path, name="test")


def test_carryover_question_finds_the_pto_policy(retriever):
    hits = retriever.search("How many PTO days can I carry over?")
    assert "POL-PTO-001" in [h.doc_id for h in hits[:3]]
    assert hits[0].section == "Accrual › Carryover"


def test_hits_are_best_first_and_above_the_threshold(retriever):
    hits = retriever.search("How much notice do I need before taking PTO?")
    scores = [h.score for h in hits]
    assert scores == sorted(scores, reverse=True)
    assert all(MIN_SCORE <= s <= 1 for s in scores)


def test_k_limits_the_number_of_hits(retriever):
    assert len(retriever.search("What is the hotel limit per night?", k=2)) == 2
    assert len(retriever.search_all("What is the hotel limit per night?", k=8)) == 8


def test_category_filter(retriever):
    hits = retriever.search("How long is parental leave?", category="leave", k=5)
    assert hits and {h.category for h in hits} == {"leave"}


def test_doc_id_filter_combined_with_category(retriever):
    hits = retriever.search("laptop", category="security", doc_id="POL-SEC-005", min_score=0)
    assert hits and {h.doc_id for h in hits} == {"POL-SEC-005"}


def test_multi_document_question_reaches_both_policies(retriever):
    """R-3.6: needs the remote work policy and the expenses policy."""
    hits = retriever.search(
        "Can I expense a home-office chair while working remotely from Portugal for a month?"
    )
    assert {"POL-RMT-003", "POL-TRV-004"} <= {h.doc_id for h in hits}


@pytest.mark.parametrize(
    "question", ["How do I bake sourdough bread?", "What is the capital of France?"]
)
def test_off_topic_question_returns_nothing(retriever, question):
    assert retriever.search(question) == []
    assert retriever.search_all(question)  # there were hits; the threshold removed them


def test_hit_carries_citation_and_metadata(retriever):
    hit = retriever.search("How many PTO days can I carry over?")[0]
    assert hit.citation == "[POL-PTO-001 §Accrual › Carryover]"
    assert (
        hit.title
        and hit.source_file == "corpus/POL-PTO-001-paid-time-off.md"
        and hit.category == "pto"
    )
    assert "carry" in hit.text.lower()


def test_search_is_deterministic(retriever):
    q = "Do I need the VPN on hotel wifi?"
    assert retriever.search(q) == retriever.search(q)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"category": "vacation"}, "unknown category"),
        ({"doc_id": "POL-XYZ-999"}, "unknown doc_id"),
        ({"k": 0}, "k must be"),
        ({"k": 21}, "k must be"),
    ],
)
def test_bad_arguments_are_rejected_with_a_clear_message(retriever, kwargs, message):
    with pytest.raises(ValueError, match=message):
        retriever.search("PTO", **kwargs)


def test_empty_question_is_rejected(retriever):
    with pytest.raises(ValueError, match="empty"):
        retriever.search("   ")
