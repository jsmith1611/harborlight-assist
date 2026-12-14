# Step 4: Retrieval: from a question to cited policy text

**In one sentence:** the retriever embeds the question, asks the index for the closest chunks
(optionally within one policy category), drops weak matches below a measured score threshold,
and returns each hit with its score and a ready-made citation.

Code: [`rag/retriever.py`](../../rag/retriever.py) · threshold measurement:
[`scripts/calibrate_retrieval.py`](../../scripts/calibrate_retrieval.py) · tests:
[`tests/test_retriever.py`](../../tests/test_retriever.py)

## How one search works

```
"How many PTO days can I carry over?"
        │ embed (same model as the chunks)
        ▼
  384 numbers ──► Chroma: the k=5 nearest chunks (optionally only category="pto")
        │
        ▼ score = 1 − cosine distance;  drop anything below 0.60
  1. 0.883  [POL-PTO-001 §Accrual › Carryover]   "You can carry over up to 5 days of unused PTO..."
  2. 0.811  [POL-PTO-001 §Common Questions]      "How do I find out how much PTO I have? ..."
```

Each `Hit` carries `doc_id`, `title`, `section`, `category`, `source_file`, the chunk `text`,
the `score`, and a `citation` in the answer format: `[POL-PTO-001 §Accrual › Carryover]` (R-3.4).

## The options (R-3.1)

| Option | Default | What it's for |
|---|---|---|
| `k` | 5 (`RETRIEVAL_K`) | How many chunks to consider. 1–20. The ablation compares 3, 5 and 8 |
| `category` | none | Search only one policy area, e.g. `"pto"` or `"remote_work"`. The agent can use this when the topic is clear |
| `doc_id` | none | Search only one policy, e.g. a follow-up about POL-RMT-003 |
| `min_score` | 0.60 (`RETRIEVAL_MIN_SCORE`) | Drop hits weaker than this |

A misspelled category or doc_id raises an error that lists the valid values. Without that check,
it would silently return nothing, which looks the same as "the policies don't cover this". The
error message also helps the LLM correct itself when it calls this as a tool.

## Choosing the threshold: measured, not guessed

`scripts/calibrate_retrieval.py` runs 24 policy questions, each labelled with the policy that
answers it, and 12 off-topic questions:

| | Result |
|---|---|
| Right policy ranked 1st | **24 / 24** |
| Policy questions: lowest best score | 0.687 (median 0.774) |
| Off-topic questions: highest best score | 0.681 (median 0.531) |
| At 0.60 | all 24 policy questions keep a hit; **10 of 12** off-topic questions get none |

**The key finding:** the two groups overlap. "What is Harborlight's stock price?" scores 0.68,
because every policy talks about Harborlight. "Can you help me with my taxes?" scores 0.63, because
the payroll policy talks about tax withholding. No threshold separates them perfectly.

So the threshold is a **noise floor**, not the whole guardrail:
- below 0.60 is clearly unrelated text, which is never given to the LLM
- no hits at all means the policies don't cover it, so the assistant says so and points to HR
- topical but off-limits questions, like stock price or personal tax advice, are caught by the
  agent's pre-check in Phase 4, which can reason about *what is being asked*, not just word overlap

Two more things the calibration settled:
- **The query prefix is off.** bge's model card suggests a "Represent this sentence for searching
  relevant passages:" prefix on queries. With it, 23 of 24 questions found the right policy in the
  top 3, against 24 of 24 without it, and the scores were lower.
- **A labelling mistake, caught:** I expected "Can I expense a home office chair?" to come from the
  Equipment policy, but the retriever ranked Travel & Expenses › Home-Office Stipend first. That is
  where the rule actually lives, so the label was wrong, not the retriever.

The calibration set is separate from the Phase 7 evaluation set. Tuning on the same questions
you grade on would overstate the results.

## A parser bug this step caught

Looking at retrieved snippets turned up PDF text broken mid-sentence ("for at⏎least 6 months").
The PDF parser was keeping each *visual* line of the PDF as its own line, and the chunker never cuts
inside a line, so a PDF chunk boundary could have fallen mid-sentence. The fix, now in the parser,
joins lines that sit exactly one line-spacing apart. A new test checks that every paragraph of
the PDFs' Markdown sources comes out whole. See [01-parsing.md](01-parsing.md).

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| Threshold 0.60, from measurement | Removes noise and keeps every real question answerable | No threshold: the LLM always gets 5 chunks, even for "bake sourdough bread". A high threshold (0.70) would also drop real questions |
| Threshold is a floor; off-topic handling in the agent | Scores overlap between topical off-topic and real questions (measured) | Relying on the threshold alone, which can't work here |
| No query prefix | Measured: slightly worse with it | The model card's default |
| Validate filters and list valid values | A typo shouldn't look like "no policy covers this" | Pass filters through silently |
| Query rewriting moved to Phase 4 | It needs the LLM and the conversation ("what about for Spain?") | Rule-based rewriting now: brittle |
| No MMR (source diversity) yet | The top 5 already mixes documents on multi-policy questions | MMR: revisit if the eval shows one doc crowding out others |

## How we know it works

`pytest tests/test_retriever.py` (15 tests, real index built in a temporary folder):
- "How many PTO days can I carry over?" → POL-PTO-001 §Accrual › Carryover, ranked first
- hits are best-first and all at or above the threshold; `k` limits the count
- category and doc_id filters return only matching chunks, alone or combined
- the multi-policy question (R-3.6, home-office chair while working from Portugal) reaches both
  the remote work and the expenses policy
- off-topic questions return nothing, though there were raw hits before the threshold
- citations and metadata are correct, and the same question gives the same hits
- bad filters, `k` out of range and empty questions are rejected with clear messages

## Showing it in the demo (about 45 seconds)

```powershell
python -m rag.retriever "How many PTO days can I carry over?"
python -m rag.retriever "Can I work from Lisbon for six weeks?" --category remote_work
python -m rag.retriever "Recommend a good restaurant near the office"   # nothing kept
python scripts/calibrate_retrieval.py                                    # how 0.60 was chosen
```

The CLI shows every hit with its score and whether it was **kept** or **dropped** by the threshold.

Talking points:
1. "The question is embedded the same way as the policies, and the closest sections come back with
   scores and citations."
2. "We measured where to put the threshold. Real questions score at least 0.69, and most off-topic
   ones fall below 0.60."
3. "The threshold can't catch everything, because a question about our stock price mentions the
   company. So the agent has its own out-of-scope check. That's defense in depth."

## Questions you might be asked

- **Why not just make the threshold higher?** The best hit for a real question can score as low as
  0.69, and an off-topic one as high as 0.68. Any threshold that blocks the stock price question
  also blocks real questions.
- **Why k = 5?** It gives enough context for multi-policy questions without flooding the prompt. The
  ablation tests 3 and 8.
- **Is this keyword search?** No. "How many days roll over?" finds the Carryover section without
  sharing its words. Hybrid search (keywords plus vectors) would be a possible improvement for exact
  terms like form numbers.
