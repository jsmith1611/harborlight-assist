"""Count tokens exactly as the embedding model sees them.

Chunk sizes are measured in the embedding model's own tokens (bge-small-en-v1.5 uses a WordPiece
vocabulary: "PTO" is two tokens, "pt" and "##o"). Counting words instead would under-count, and
the model silently cuts off anything past 512 tokens, so an under-counted chunk could lose its
end without anyone noticing.

Only the tokenizer file (~700 KB) is downloaded here, from the same Hugging Face repository
fastembed loads the model from, and it is cached locally after the first run.
"""

from __future__ import annotations

import os
from functools import lru_cache

from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

# fastembed's ONNX build of BAAI/bge-small-en-v1.5 (see rag/embedder.py)
TOKENIZER_REPO = os.getenv("EMBED_TOKENIZER_REPO", "Qdrant/bge-small-en-v1.5-onnx-Q")
MODEL_MAX_TOKENS = 512  # bge-small's hard input limit, including [CLS] and [SEP]


@lru_cache(maxsize=1)
def _tokenizer() -> Tokenizer:
    tok = Tokenizer.from_file(hf_hub_download(TOKENIZER_REPO, "tokenizer.json"))
    tok.no_truncation()  # we want the true length, not a length capped at 512
    tok.no_padding()
    return tok


def token_spans(text: str) -> list[tuple[int, int]]:
    """Character (start, end) of each model token in `text`, for cutting text at token borders."""
    return list(_tokenizer().encode(text, add_special_tokens=False).offsets)


def count_tokens(text: str) -> int:
    """Number of model tokens in `text`, not counting the [CLS]/[SEP] markers."""
    return len(_tokenizer().encode(text, add_special_tokens=False).ids)
