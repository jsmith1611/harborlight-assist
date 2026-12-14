# Step 2 — Chunking: sections into retrieval-sized pieces

**In one sentence:** the chunker cuts each parsed section into pieces of at most 350 tokens. It
never crosses a heading and never cuts a line in half. Each piece gets a stable ID, its citation
metadata, and a short "context header" naming the policy and section it came from.

Code: [`rag/chunker.py`](../../rag/chunker.py) · token counting: [`rag/tokens.py`](../../rag/tokens.py) ·
tests: [`tests/test_chunker.py`](../../tests/test_chunker.py)

## Why chunk at all?

Retrieval finds the pieces of text most similar to the question and gives *those* to the LLM, not
whole documents. The pieces have to be:
- **small enough** to be about one thing, since a chunk mixing PTO notice rules with sick-time rules
  matches both kinds of question poorly
- **big enough** to contain a complete rule with its context
- **within the embedding model's limit.** bge-small reads at most **512 tokens**, and anything past
  that is silently cut off before embedding

## What a "token" is here

Sizes are measured in the **embedding model's own tokens**, using its tokenizer (`rag/tokens.py`).
That's more accurate than counting words: bge's vocabulary splits "PTO" into `pt` + `##o`, so word
counts under-count. Only the ~700 KB tokenizer file is downloaded, from the same source the model
comes from.

## The rules (in order)

1. **Never cross a heading.** Every chunk comes from exactly one section, so it can always be cited
   as one section (`[POL-PTO-001 §Requesting PTO › Notice and approval]`).
2. **Short sections stay whole.** If a section fits in 350 tokens, it's one chunk.
3. **Long sections become overlapping windows of whole lines.** A *line* is a paragraph, list item,
   table row or FAQ entry, as produced by the parser. Lines are packed into a window until the next
   one wouldn't fit. The next window then starts a little way back, repeating up to ~50 tokens of
   whole lines, so text near a boundary appears in context in both windows. A single line over the
   budget is split at sentence ends, and as a last resort between words.
4. **Context header.** What gets embedded is not just the text, but:
   ```
   Paid Time Off & Sick Time Policy › Accrual › Part-time employees
   Part-time employees (20 to 29 hours a week) earn PTO at the full-time rate ...
   ```
   Many policy lines don't name their topic, for example the FAQ answer "Yes, with the VPN on." The
   header tells the embedding which policy and section the text belongs to. It counts toward the
   350-token budget.
5. **Stable IDs.** `chunk_id` = doc_id + a hash of (doc_id, section, position), for example
   `POL-PTO-001-6f1d2c9a4b7e`. Re-running ingestion on the same docs gives the same IDs (R-1.3), so
   eval runs and citations stay comparable.

Each chunk stores the R-2.7 metadata: `doc_id`, `title`, `section` (heading path), `category`,
`source_file`, `chunk_index` and `text`, plus `embed_text` and `token_count`.

## What the numbers show

| Max tokens (overlap) | Chunks | Median tokens | Largest | Sections split |
|---|---|---|---|---|
| 200 (30) | 226 | 116 | 193 | 38 of 187 |
| **350 (50), the default** | **189** | **117** | **342** | **2 of 187** |
| 500 (70) | 187 | 118 | 354 | 0 of 187 |

**The key finding:** our sections are short (median about 117 tokens with the header), because the
policies are written with many headings. With heading-aware chunking, **section length, not chunk
size, decides most chunk boundaries.** At 350 tokens only 2 of 187 sections need splitting, both of
them long FAQ sections. Going from 350 to 500 changes almost nothing. Going down to 200 splits 38
sections.

This matters for the R-9.5 chunk-size ablation. Expect little difference between 350 and 500, and
any difference to come from the 200 setting. That's a result worth explaining, not a failure.

**About the overlap:** windows never cut a line, so no rule is ever split by a boundary. The overlap
is a second safety net for context. If the last line of a window is longer than the overlap budget,
there's no overlap at that boundary, which happens in the Code of Conduct FAQ. Nothing is lost,
because the whole line is in the earlier window.

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| Chunk within sections (heading-aware) | Each chunk is one citable topic. Rules from different sections never mix | Fixed-size windows over the whole document: simpler, but chunks straddle topics and can't be cited to one section |
| Pack whole lines, never cut mid-line | A rule, table row or FAQ answer stays intact | Cut at exactly N tokens: can split "3 business days" from what it applies to |
| Count tokens with the model's tokenizer | Exact, so no silent truncation at 512 | Words × 1.3 estimate: simpler but can under-count |
| Prepend a context header before embedding | Short or generic text still matches the right topic | Embed bare text: FAQ answers and table rows lose their meaning |
| Hash-based chunk IDs | Same docs give the same IDs, so runs are reproducible | Random UUIDs: change on every ingest |
| 350 / 50 defaults | From the SPEC. Leaves headroom under 512 | 500: no benefit here (see the numbers), and less precise matches |
| Ablation sizes 200 / 350 / **500** | 600 is over bge-small's 512 limit and would be truncated | 600 as originally planned |

## How we know it works

`pytest tests/test_chunker.py` (11 tests):
- **Window logic** (with a simple word counter, so it's fast and exact): windows stay within budget,
  lines are never cut, every line is covered in order, consecutive windows overlap, zero overlap
  means no repeats, and over-long lines split at sentences, then words, without losing text.
- **Real corpus, real tokenizer:** every chunk is ≤ 350 tokens; every chunk has full citation
  metadata and the context header; no chunk contains text from another section; short sections are
  exactly one chunk; IDs are unique and identical across runs; `chunk_index` counts up within each
  document; and sizes over the model limit are rejected.

## Showing it in the demo (about 30 seconds)

```powershell
python -m rag.chunker                                  # corpus statistics
python -m rag.chunker POL-PTO-001 "Part-time"          # one chunk, with its header and ID
python -m rag.chunker --max-tokens 200 --overlap 30    # how the numbers change
```

Talking points:
1. "Chunks never cross a heading, so every retrieved chunk can be cited to one section."
2. "We measure in the embedding model's own tokens, because bge-small silently truncates past 512."
3. "Each chunk is embedded with a header naming its policy and section, so even a one-line FAQ
   answer is findable."

## Questions you might be asked

- **Why 350 tokens?** It's large enough for a full rule with context, well under the 512 limit, and
  in our corpus it keeps almost every section whole. The ablation tests 200 and 500 too.
- **Doesn't the header waste tokens?** It costs about 10–15 tokens per chunk. In exchange, chunks
  that don't name their topic, such as table rows and FAQ answers, still retrieve correctly.
- **Why not semantic chunking (splitting where the meaning changes)?** The authors already marked
  where the meaning changes, with headings. Using them is free, deterministic and easy to explain.
