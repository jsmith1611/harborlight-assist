"""Retriever: question in, the best-matching policy chunks out, with scores and citations (R-3.1).

    retriever = Retriever()
    hits = retriever.search("How many PTO days can I carry over?")
    hits[0].citation  ->  "[POL-PTO-001 §Accrual › Carryover]"
    hits[0].score     ->  0.87

How a search works:
1. Embed the question with the same model used for the chunks (rag/embedder.py).
2. Ask Chroma for the `k` chunks whose vectors are closest (cosine), optionally only within one
   `category` (e.g. "pto") or one `doc_id`.
3. Turn Chroma's distance into a similarity score: score = 1 - distance, where 1.0 means the
   same direction.
4. **Drop hits below `min_score`.** They are noise, and handing them to the LLM invites it to
   stretch an unrelated policy into an answer. If nothing is left, the caller knows the
   policies don't cover the question and should say so (R-3.5a).

About the 0.60 threshold (measured by scripts/calibrate_retrieval.py): for real policy
questions the best hit scored 0.69 or more; 10 of 12 off-topic questions scored below 0.60.
A threshold can't catch everything: all 12 policies are about the same company, so "What is
Harborlight's stock price?" still scores 0.68. Recognizing off-topic questions is also the
agent's job (Phase 4). The threshold is a noise floor, not the whole guardrail.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from rag import embedder, index

DEFAULT_K = int(os.getenv("RETRIEVAL_K", "5"))
MIN_SCORE = float(os.getenv("RETRIEVAL_MIN_SCORE", "0.60"))
MAX_K = 20


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    category: str
    source_file: str
    chunk_index: int
    text: str
    score: float  # cosine similarity, -1 to 1; real matches here are about 0.65 to 0.9

    @property
    def citation(self) -> str:
        """Inline citation form used in answers (R-3.4)."""
        return f"[{self.doc_id} §{self.section}]"


class Retriever:
    def __init__(self, path: Path = index.INDEX_DIR, name: str = index.COLLECTION):
        self.collection = index.open_collection(path=path, name=name)
        stored = self.collection.get(include=["metadatas"])["metadatas"]
        # Known values, so a bad filter fails loudly instead of silently returning nothing.
        self.categories = sorted({m["category"] for m in stored})
        self.doc_ids = sorted({m["doc_id"] for m in stored})

    def search(
        self,
        question: str,
        k: int = DEFAULT_K,
        *,
        category: str | None = None,
        doc_id: str | None = None,
        min_score: float = MIN_SCORE,
    ) -> list[Hit]:
        """Up to `k` hits scoring at least `min_score`, best first. May be empty."""
        return [
            h
            for h in self.search_all(question, k, category=category, doc_id=doc_id)
            if h.score >= min_score
        ]

    def search_all(
        self,
        question: str,
        k: int = DEFAULT_K,
        *,
        category: str | None = None,
        doc_id: str | None = None,
    ) -> list[Hit]:
        """The top `k` hits with no threshold applied (for calibration and the demo CLI)."""
        question = question.strip()
        if not question:
            raise ValueError("question is empty")
        if not 1 <= k <= MAX_K:
            raise ValueError(f"k must be between 1 and {MAX_K}, got {k}")
        result = self.collection.query(
            query_embeddings=[embedder.embed_query(question)],
            n_results=k,
            where=self._filter(category, doc_id),
            include=["documents", "metadatas", "distances"],
        )
        return [
            Hit(
                chunk_id=chunk_id,
                doc_id=meta["doc_id"],
                title=meta["title"],
                section=meta["section"],
                category=meta["category"],
                source_file=meta["source_file"],
                chunk_index=meta["chunk_index"],
                text=text,
                score=round(1 - distance, 4),
            )
            for chunk_id, text, meta, distance in zip(
                result["ids"][0],
                result["documents"][0],
                result["metadatas"][0],
                result["distances"][0],
                strict=True,
            )
        ]

    def _filter(self, category: str | None, doc_id: str | None) -> dict | None:
        conditions = []
        if category is not None:
            if category not in self.categories:
                raise ValueError(f"unknown category {category!r}; known: {self.categories}")
            conditions.append({"category": category})
        if doc_id is not None:
            if doc_id not in self.doc_ids:
                raise ValueError(f"unknown doc_id {doc_id!r}; known: {self.doc_ids}")
            conditions.append({"doc_id": doc_id})
        if not conditions:
            return None
        return conditions[0] if len(conditions) == 1 else {"$and": conditions}


def main(argv: list[str] | None = None) -> None:
    import argparse

    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252 (no "›")
    p = argparse.ArgumentParser(prog="python -m rag.retriever", description="Search the index.")
    p.add_argument("question")
    p.add_argument("--k", type=int, default=DEFAULT_K)
    p.add_argument("--category")
    p.add_argument("--doc-id")
    p.add_argument("--min-score", type=float, default=MIN_SCORE)
    args = p.parse_args(argv)

    try:
        hits = Retriever().search_all(
            args.question, args.k, category=args.category, doc_id=args.doc_id
        )
    except (RuntimeError, ValueError) as e:
        raise SystemExit(str(e)) from None
    kept = [h for h in hits if h.score >= args.min_score]
    print(f"{len(kept)} of {len(hits)} hits at or above {args.min_score:.2f}\n")
    for rank, h in enumerate(hits, 1):
        mark = "kept   " if h.score >= args.min_score else "dropped"
        print(f"{rank}. {h.score:.3f} {mark} {h.citation}")
        snippet = h.text if len(h.text) <= 220 else h.text[:217] + "..."
        print(f"   {snippet}\n")
    if not kept:
        print("Nothing relevant: the assistant should say the policies don't cover this.")


if __name__ == "__main__":
    main()
