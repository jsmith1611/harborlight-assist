"""Embedder, Chroma index and ingest pipeline (step 3).

One real index is built into a temporary folder for the whole module (~15 s): real corpus,
real chunker, real embedding model. Nothing touches the project's own index/ folder.
"""

import math

import pytest

from rag import embedder, index
from rag.chunker import chunk_corpus
from rag.ingest import ingest
from rag.parsers import parse_corpus


@pytest.fixture(scope="module")
def chunks():
    return chunk_corpus(parse_corpus())


@pytest.fixture(scope="module")
def index_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("index")
    ingest(path=path, name="test")
    return path


@pytest.fixture
def collection(index_path):
    # Opened fresh in every test: a rebuild replaces the collection, and Chroma treats
    # handles opened before it as pointing at a collection that no longer exists.
    return index.open_collection(path=index_path, name="test")


def test_vectors_have_384_dimensions_and_unit_length():
    vectors = embedder.embed_passages(["Employees accrue PTO monthly.", "Use the VPN."])
    assert all(len(v) == embedder.DIMENSIONS for v in vectors)
    assert all(math.isclose(math.hypot(*v), 1.0, abs_tol=1e-5) for v in vectors)


def test_embedding_is_deterministic():
    text = "Up to 5 days of unused PTO carry over into the next year."
    assert embedder.embed_passages([text]) == embedder.embed_passages([text])


def test_index_has_one_entry_per_chunk_with_its_id(collection, chunks):
    stored = collection.get()
    assert collection.count() == len(chunks)
    assert sorted(stored["ids"]) == sorted(c.chunk_id for c in chunks)


def test_entries_carry_text_and_citation_metadata(collection, chunks):
    by_id = {c.chunk_id: c for c in chunks}
    stored = collection.get(include=["documents", "metadatas"])
    for chunk_id, text, meta in zip(
        stored["ids"], stored["documents"], stored["metadatas"], strict=True
    ):
        chunk = by_id[chunk_id]
        assert text == chunk.text  # the citation snippet, without the context header
        expected = chunk.metadata()
        expected.pop("text")
        assert meta == expected  # doc_id, title, section, category, source_file, chunk_index...


def test_collection_records_how_it_was_built(collection, chunks):
    assert collection.metadata["embed_model"] == embedder.MODEL_NAME
    assert collection.metadata["max_tokens"] == 350
    assert collection.metadata["overlap"] == 50
    assert collection.metadata["documents"] == 12
    assert collection.metadata["chunks"] == len(chunks)


def test_rebuild_is_idempotent(index_path, collection):
    before = collection.get(include=["embeddings"])
    second = ingest(path=index_path, name="test")  # same folder and name: replaces it
    after = second.get(include=["embeddings"])
    assert second.count() == len(before["ids"])
    assert before["ids"] == after["ids"]
    assert (before["embeddings"] == after["embeddings"]).all()


def test_a_carryover_question_finds_the_pto_policy(collection):
    hits = collection.query(
        query_embeddings=[embedder.embed_query("How many PTO days can I carry over?")],
        n_results=3,
    )
    assert "POL-PTO-001" in [m["doc_id"] for m in hits["metadatas"][0]]


def test_build_rejects_mismatched_vectors(tmp_path, chunks):
    with pytest.raises(ValueError, match="vectors"):
        index.build(chunks[:2], [[0.0] * 384], build_info={}, path=tmp_path)


def test_missing_index_explains_how_to_build_it(tmp_path):
    with pytest.raises(RuntimeError, match="rag.ingest --rebuild"):
        index.open_collection(path=tmp_path, name="missing")
