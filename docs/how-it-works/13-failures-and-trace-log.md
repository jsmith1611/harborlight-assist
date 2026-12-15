# 13. When things fail, and the trace log

**Code:** [`agent/loop.py`](../../agent/loop.py) (failure handling),
[`agent/tracelog.py`](../../agent/tracelog.py) (the log) · **Tests:**
[`tests/test_failures.py`](../../tests/test_failures.py)

## Graceful failures (SPEC R-4.4)

Every failure gets a plain answer, never a stack trace, and every case has a test:

| What fails | What the user gets | Where it's handled | Test |
|---|---|---|---|
| MCP server never connected | "The HR policy and records tools are unavailable right now…", with no LLM call | `run_agent`, before anything else | `test_a_server_that_never_connected…` |
| MCP server dies mid-question | the answer, plus a notice in code: "some HR systems could not be reached (check_pto_balance), so this answer may be incomplete" | client retries once (page 7), then the loop adds the notice | `test_a_server_that_dies_mid_question…` (real server, killed) |
| A tool returns an error (e.g. unknown employee) | the LLM gets the error and explains; **not** treated as an outage | tool → LLM | `test_an_unknown_employee_id…` (real server) |
| No employee selected | the general policy, and a request to choose a profile | own-records check (page 10) | `test_with_no_employee_selected…` |
| Too little policy evidence | "the policies don't cover this; contact People Operations" | the search returns no passages; prompt rule 7 | `test_an_empty_search…` |
| Ambiguous request | one clarifying question, no tools | pre-check (page 11) | `tests/test_precheck.py` |
| LLM error or rate limit | "busy, try again", with `retry_after` | `LlmError` (page 8), in the pre-check too | `tests/test_agent_loop.py` |

**Why the outage notice is added in code:** the LLM usually says something like "I couldn't
check your balance", but not always, and the user must know when an answer may be incomplete.
The notice is only added for *unreachable* tools (no result at all), not for tool errors such as
"employee not found", which are answers in themselves.

## The trace log (R-4.3)

One JSON line per question in `runtime/traces.jsonl`, and one per Confirm or Cancel. A real line
from Demo B (shortened):

```json
{"ts": "2026-12-14T22:41:05Z", "kind": "turn", "employee_id": "E1007",
 "question": "Can I take next Wednesday to Friday off? ...", "answer": "...",
 "stopped": "answered", "duration_ms": 13733, "llm_calls": 7, "tokens": 26412,
 "precheck": {"intent": "hr_policy", "sensitive": false, "actions": ["email"],
              "search_query": "PTO request and approval process for taking Wednesday to Friday off"},
 "citations_removed": [], "pending_action": null,
 "trace": [{"type": "plan", ...}, {"type": "tool_call", ...}, ...],
 "tool_outputs": [{"name": "search_policy_documents", "ok": true, "duration_ms": 435,
                   "content": {...}}, ...]}
```

The trace panel in the UI shows one-line summaries; the log has the full tool outputs, so when an
answer looks wrong you can see exactly what the tools returned. The evaluation reads the same
fields: latency, tokens, tools used, citations removed.

**Design points:**
- **Confirmation tokens are never written.** The agent keeps the server's full tool output, token
  included, because the Confirm button needs it. So the logger removes `confirmation_token` keys
  at any depth on the way out, and a test checks the token isn't anywhere in the file.
- **A failed write never fails an answer**: it becomes a warning in the server log.
- **One line at a time** (a lock), so two requests can't interleave half-lines.
- `TRACE_LOG` sets the file; `TRACE_LOG=""` turns logging off.
- The log is written by the caller (the command line now, the web app in Phase 5), not by
  `run_agent`, so tests and the evaluation's own runs don't fill the project's log.

**Limitation:** questions are logged as typed. Fine for a demo with mock data; a real deployment
would need a retention period and access control for this file.

## How to show it in the demo

Run a question, then open `runtime/traces.jsonl` and show its last line: the pre-check, each tool
call with its timing, and the answer. To show a failure, stop the MCP server (or run with a bad
`INDEX_DIR`) and ask again: the notice appears in the answer.
