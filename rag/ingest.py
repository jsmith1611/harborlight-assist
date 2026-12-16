"""Ingest: corpus files → parsed documents → chunks → vectors → Chroma index (R-2.8).

    python -m rag.ingest --rebuild                      # build the default index
    python -m rag.ingest                                # show what the index holds
    python -m rag.ingest --rebuild --max-tokens 200 --overlap 30 --collection policies_200
    python -m rag.ingest --rebuild --chunker fixed --collection policies_fixed   # baseline

Ingestion is idempotent: chunk IDs, chunk texts and vectors are all deterministic, and
--rebuild replaces the collection, so running it twice gives the same index. It runs at deploy
build time, so the deployed app starts with a ready index.

Without --rebuild nothing is written. That way the app or a test can never wipe the index by
accident.
"""

from __future__ import annotations

import argparse
import time
from collections import Counter
from pathlib import Path

from rag import embedder, index
from rag.chunker import DEFAULT_MAX_TOKENS, DEFAULT_OVERLAP, chunk_corpus
from rag.parsers import REPO_ROOT, parse_corpus


def ingest(
    *,
    corpus: Path = REPO_ROOT / "corpus",
    path: Path = index.INDEX_DIR,
    name: str = index.COLLECTION,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap: int = DEFAULT_OVERLAP,
    chunker: str = "heading",
):
    """Build the index from scratch and return the collection. `chunker="fixed"` builds the
    heading-blind baseline used only by the chunk-size comparison."""
    docs = parse_corpus(corpus)
    chunks = chunk_corpus(docs, chunker, max_tokens=max_tokens, overlap=overlap)
    vectors = embedder.embed_passages([c.embed_text for c in chunks])
    build_info = {
        "embed_model": embedder.MODEL_NAME,
        "max_tokens": max_tokens,
        "overlap": overlap,
        "chunker": chunker,
        "documents": len(docs),
        "chunks": len(chunks),
    }
    return index.build(chunks, vectors, build_info=build_info, path=path, name=name)


def describe(collection) -> str:
    data = collection.get(include=["metadatas"])
    per_doc = Counter(m["doc_id"] for m in data["metadatas"])
    total = collection.count()
    lines = [f"Collection '{collection.name}': {total} chunks from {len(per_doc)} docs"]
    settings = sorted(collection.metadata.items())
    lines.append("Built with: " + ", ".join(f"{k}={v}" for k, v in settings))
    lines += [f"  {doc_id:<12} {n:>3} chunks" for doc_id, n in sorted(per_doc.items())]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m rag.ingest", description=__doc__.splitlines()[0])
    p.add_argument("--rebuild", action="store_true", help="parse, chunk, embed and replace index")
    p.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    p.add_argument("--overlap", type=int, default=DEFAULT_OVERLAP)
    p.add_argument("--chunker", choices=["heading", "fixed"], default="heading")
    p.add_argument("--collection", default=index.COLLECTION)
    args = p.parse_args(argv)

    if args.rebuild:
        start = time.perf_counter()
        collection = ingest(
            name=args.collection,
            max_tokens=args.max_tokens,
            overlap=args.overlap,
            chunker=args.chunker,
        )
        print(f"Rebuilt in {time.perf_counter() - start:.1f}s at {index.INDEX_DIR}")
    else:
        try:
            collection = index.open_collection(name=args.collection)
        except RuntimeError as e:
            raise SystemExit(str(e)) from None
    print(describe(collection))


if __name__ == "__main__":
    main()
