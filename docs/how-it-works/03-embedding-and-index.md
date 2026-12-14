# Step 3: Embedding and the vector index

**In one sentence:** every chunk is turned into a list of 384 numbers (its *embedding*) by a small
local model and saved with its citation details in a Chroma database on disk, so that a question
can later be matched to the chunks closest to it in meaning.

Code: [`rag/embedder.py`](../../rag/embedder.py) (text → vectors) ·
[`rag/index.py`](../../rag/index.py) (store and look up) ·
[`rag/ingest.py`](../../rag/ingest.py) (the whole pipeline) ·
tests: [`tests/test_index.py`](../../tests/test_index.py)

## The pipeline

```
corpus/*.md|html|pdf ──parse──▶ 12 Documents ──chunk──▶ 189 Chunks ──embed──▶ 189 vectors ──▶ Chroma
       (step 1)                    (step 2)                (bge-small)                     index/chroma/
```

`python -m rag.ingest --rebuild` runs all of it in about 13 seconds and prints what it built.

## What an embedding is

An embedding model reads a piece of text and outputs a fixed-length list of numbers: 384 numbers
for bge-small. You can think of it as coordinates in a "meaning space". The model was trained so
that texts about the same thing land close together, even when they use different words. "How many
days roll over?" lands near the PTO *Carryover* section even though the question never says
"carryover".

The vectors are normalized to length 1, so closeness is measured by the **angle** between two
vectors (cosine similarity). 1.0 means the same direction and 0 means unrelated. Real matches here
score about 0.7–0.87.

## The model: bge-small-en-v1.5 via fastembed

- **Runs locally.** It needs no API key, costs nothing per call, and our documents never leave the
  machine.
- **Small:** about 65 MB, with 384 dimensions. It runs on ONNX Runtime with no PyTorch, so it fits
  Render's 512 MB free tier.
- **Deterministic:** the same text always gives the same vector, which a test checks.
- **Reads at most 512 tokens.** This is why step 2 counts tokens with this model's tokenizer.

**What gets embedded:** each chunk's `embed_text`, which is its context header plus its text. What
gets *shown* in citations is just the text.

**Questions are embedded as they are.** bge's model card suggests an instruction prefix for
short queries ("Represent this sentence for searching relevant passages: "). We measured it in
step 4: it did *not* help on our questions (23 of 24 in the top 3 instead of 24 of 24), so it is
off.

## The store: Chroma

Chroma is a vector database that runs inside our Python process and saves to a folder
(`index/chroma/`, about 2 MB, git-ignored). Each of the 189 entries holds:

| Field | Contents | Used for |
|---|---|---|
| id | the chunk's stable `chunk_id` | idempotent rebuilds, eval comparisons |
| embedding | 384 numbers | similarity search |
| document | the chunk text | citation snippet given to the LLM |
| metadata | `doc_id`, `title`, `section`, `category`, `source_file`, `chunk_index`, `token_count` | citations (R-2.7), category filter in step 4 |

The collection also records **how it was built**: the model, chunk size, overlap and counts. That
way an index built with 200-token chunks for the ablation can't be mistaken for the default one.

## Idempotent ingestion (R-2.8)

"Idempotent" means running it twice gives the same result as running it once. Here that holds
because every stage is deterministic, giving the same chunk IDs, texts and vectors, and because
`--rebuild` *replaces* the collection rather than adding to it, so you never get duplicates. A
test rebuilds the index and checks that the IDs and vectors are identical.

Without `--rebuild`, the command only *describes* the existing index. Nothing can wipe the index by
accident.

At deploy time Render runs `python -m rag.ingest --rebuild` during the build (Phase 6), so the app
starts with a ready index.

**Gotcha found while testing:** a rebuild replaces the collection, so anything still holding the
*old* collection gets "collection does not exist" errors. The app must reopen the index after a
rebuild. In practice rebuilds happen only at build time, before the app starts.

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| bge-small via fastembed | Free, local, small, deterministic, good retrieval quality for its size | OpenAI or other hosted embeddings: a cost per call, an extra key, data leaves the machine. sentence-transformers: pulls in PyTorch, too big for 512 MB |
| Chroma, saved to disk | Runs in-process, so there's no server to host. Stores metadata alongside vectors | FAISS: vectors only, so metadata would need a second store (kept as the fallback if memory is tight). pgvector or Pinecone: a hosted service to run |
| We compute vectors, not Chroma | One embedding model, used the same way for passages and questions | Chroma's built-in embedder: a different default model, and it downloads it silently |
| Cosine similarity | Matches how bge was trained | Euclidean (L2), Chroma's default |
| `--rebuild` replaces the whole collection | Simple and certainly consistent. 13 s is cheap | Incremental updates: only worth it for a large or changing corpus |
| Build info in collection metadata | Ablation indexes are self-describing | A separate manifest file |

## How we know it works

`pytest tests/test_index.py` (9 tests) builds a real index in a temporary folder and checks:
- vectors have 384 dimensions and length 1, and the same text gives the same vector
- one entry per chunk, with matching IDs
- each entry's text and metadata exactly match its chunk
- the build settings are recorded
- a rebuild gives identical IDs and vectors
- "How many PTO days can I carry over?" finds POL-PTO-001 in the top 3
- mismatched inputs are rejected, and a missing index gives an error that says how to build it

## Showing it in the demo (about 30 seconds)

```powershell
python -m rag.ingest --rebuild     # parse → chunk → embed → store, with counts per document
python -m rag.ingest               # what the index holds and how it was built
```

Talking points:
1. "Each chunk becomes 384 numbers that capture its meaning. A local model does it in seconds, so
   there are no API costs and no data leaves the machine."
2. "Chroma stores those vectors with the citation metadata, so every search result already knows
   which policy and section it came from."
3. "Ingestion is idempotent and runs at deploy time."

## Questions you might be asked

- **Why not a bigger or better embedding model?** The corpus is small, and the spot checks already
  put the right section first. A bigger model would need more memory than the free tier allows.
  bge-small is a standard strong baseline.
- **What's in the 384 numbers?** Nothing a person can read individually. Only the direction
  matters: similar meaning, similar direction.
- **What happens if a policy changes?** Edit the source file and rerun `--rebuild`. Unchanged
  chunks keep their IDs.
