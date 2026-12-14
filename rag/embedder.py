"""Embedder: turn text into vectors with bge-small-en-v1.5 (R-2.6).

An embedding is a list of 384 numbers that places a piece of text in "meaning space": texts
about similar things get vectors that point in similar directions. Retrieval embeds the question
the same way and looks for the chunks whose vectors point closest to it.

The model runs locally through fastembed (ONNX Runtime, no PyTorch), so it needs no API key,
costs nothing per call, and fits in Render's 512 MB. The ~67 MB model is downloaded on first
use and cached.

Vectors come back normalized to length 1, so cosine similarity is just their dot product.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from functools import lru_cache

from fastembed import TextEmbedding

MODEL_NAME = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
DIMENSIONS = 384

# bge's model card suggests putting "Represent this sentence for searching relevant passages: "
# in front of short queries. Measured on our questions (scripts/calibrate_retrieval.py) it did not
# help: 23/24 instead of 24/24 in the top 3, with lower scores. So queries are embedded as-is.
QUERY_PREFIX = ""


@lru_cache(maxsize=1)
def _model() -> TextEmbedding:
    return TextEmbedding(MODEL_NAME)


def embed_passages(texts: Sequence[str]) -> list[list[float]]:
    """Embed chunks for the index. Same text in, same vector out (deterministic)."""
    return [v.tolist() for v in _model().embed(list(texts))]


def embed_query(question: str) -> list[float]:
    """Embed a user question for searching the index."""
    return next(iter(_model().embed([QUERY_PREFIX + question]))).tolist()
