"""Vector index: store chunk vectors in Chroma and find the nearest ones (R-2.6).

Chroma keeps one *collection* per index. Each entry has:
- an **id**: the chunk's stable chunk_id
- an **embedding**: the 384-number vector of the chunk's embed_text (header + text)
- a **document**: the chunk's text, shown in citations
- **metadata**: doc_id, title, section, category, source_file, chunk_index, token_count (R-2.7)

We compute the vectors ourselves (rag/embedder.py) and hand them to Chroma, rather than letting
Chroma embed for us. Then there's one embedding model in the project, used the same way for
passages and questions.

The collection's own metadata records how it was built (model, chunk size, overlap, chunk
count), so a retriever can tell which settings an index was built with.
"""

from __future__ import annotations

from pathlib import Path

import chromadb
from chromadb.config import Settings

from rag.chunker import Chunk
from rag.index_info import COLLECTION, INDEX_DIR, REPO_ROOT, write_build_info

__all__ = ["COLLECTION", "INDEX_DIR", "REPO_ROOT", "build", "client", "open_collection"]


def client(path: Path = INDEX_DIR) -> chromadb.ClientAPI:
    """A Chroma client that saves to disk under `path` (git-ignored)."""
    return chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))


def build(
    chunks: list[Chunk],
    vectors: list[list[float]],
    *,
    build_info: dict,
    path: Path = INDEX_DIR,
    name: str = COLLECTION,
):
    """Replace the collection `name` with these chunks. Running it twice gives the same index."""
    if len(chunks) != len(vectors):
        raise ValueError(f"{len(chunks)} chunks but {len(vectors)} vectors")
    db = client(path)
    if name in [c.name for c in db.list_collections()]:
        db.delete_collection(name)
    collection = db.create_collection(
        name,
        configuration={"hnsw": {"space": "cosine"}},  # compare by angle between vectors
        metadata=build_info,
        embedding_function=None,  # vectors are supplied by rag/embedder.py
    )
    metadatas = []
    for c in chunks:
        m = c.metadata()
        m.pop("text")  # stored once, as the entry's document
        metadatas.append(m)
    collection.add(
        ids=[c.chunk_id for c in chunks],
        embeddings=vectors,
        documents=[c.text for c in chunks],
        metadatas=metadatas,
    )
    write_build_info(build_info, path, name)  # for GET /health, without opening Chroma
    return collection


def open_collection(path: Path = INDEX_DIR, name: str = COLLECTION):
    """The existing collection, or a clear error telling you how to build it."""
    try:
        return client(path).get_collection(name, embedding_function=None)
    except Exception as e:  # Chroma raises different types across versions
        raise RuntimeError(
            f"No index '{name}' at {path}. Build it with: python -m rag.ingest --rebuild"
        ) from e
