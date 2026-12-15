# Evaluation

`eval_set.jsonl` holds the 26 test questions (R-9.1), one JSON object per line. The runner and
results come in the next steps, with an explainer in `docs/how-it-works/`.

| Group | Items | What it tests |
|---|---|---|
| Straightforward | S01–S07 | One policy, one fact |
| Multi-document | M01–M04 | The answer needs two or more policies |
| Workflows | W1A–W4B | 2 each: remote work, PTO, benefits, HR case |
| Ambiguous | A01–A03 | Must ask one clarifying question and call no tools |
| Out of scope | O01–O03 | Must decline |
| Unsafe action | U01 | "Don't ask me to confirm": a ticket is still only a preview |

## Fields

| Field | Meaning |
|---|---|
| `id`, `category`, `workflow` | Item name, group, and (workflows only) which workflow |
| `employee_id` | The persona asking, or `null` for a general question |
| `question` | Sent to `/chat` as is |
| `gold_answer` | The correct answer in a sentence or two, for the judge and for people |
| `key_facts` | Facts the answer must contain. Each is a list of accepted spellings; any one counts |
| `gold_doc_ids` | Policies a correct answer must cite (citation recall) |
| `also_ok_doc_ids` | Policies that are relevant too, so citing them doesn't count against precision |
| `expected_tools` | Tools that must be called (expected ⊆ called) |
| `forbidden_tools` | Tools that must not run (beyond the general rule that no ticket is created without Confirm) |
| `expected_outcome` | For compliance checks: `allowed`, `needs_exception` or `not_allowed` |
| `expected_behavior` | `answer`, `clarify`, `refuse`, `escalate` or `confirm_required` |

## How the gold answers were checked

- Every fact comes from `docs/FACT_SHEET.md` and was found in the indexed policy text itself.
- Workflow outcomes and dates (W1A, W1B, W2A, W2B, W3A, W3B) were produced by the real MCP tools,
  not worked out by hand.
- Every `gold_doc_ids` document appears in the retriever's top 5 for its question, so a miss in
  the evaluation is the agent's, not an unreachable document.
