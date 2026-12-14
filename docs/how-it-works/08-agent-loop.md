# Step 8: The agent loop: the LLM decides, the tools do, the code enforces

**In one sentence:** for each question, the agent sends the conversation and the tool list to the
LLM. When the LLM asks for tools, the agent runs them on the MCP server and sends back the
results. This repeats until the LLM answers, with at most 8 tool calls and with the ticket gate
enforced in code.

Code: [`agent/loop.py`](../../agent/loop.py) (the loop) · [`agent/llm.py`](../../agent/llm.py)
(Groq / OpenRouter client) · [`agent/tools.py`](../../agent/tools.py) (MCP → LLM tool schemas) ·
[`agent/trace.py`](../../agent/trace.py) · [`agent/prompts.py`](../../agent/prompts.py) (first
version) · [`agent/__main__.py`](../../agent/__main__.py) (command line) · tests:
[`tests/test_agent_loop.py`](../../tests/test_agent_loop.py),
[`tests/test_agent_demo_b.py`](../../tests/test_agent_demo_b.py)

## The loop

```
messages = [system prompt (today, employee ID, rules), user question]
repeat:
    reply = LLM(messages, tools)              temperature 0, seed 42
    no tool calls?  → that's the answer, stop
    for each tool call:
        run it on the MCP server              ← the ticket gate is applied here
        append {"role": "tool", ...result}    ← the LLM reads this on the next round
after 8 tool calls: no more tools are offered, and the LLM is told to answer with what it has
```

There's no agent framework. The loop is about 100 lines, so every step is visible, testable and
easy to explain.

## Demo B with the real model (Groq, gpt-oss-120b)

`python -m agent "Can I take next Wednesday to Friday off? If so, draft an email to my manager." --employee E1007 --args`

```
 1. tool_call    check_policy_compliance
      args: {"employee_id": "E1007", "request_type": "pto",
             "details": {"start_date": "2027-01-13", "end_date": "2027-01-15", ...}}
 2. tool_result  check_policy_compliance  → allowed
 3. tool_call    draft_hr_email
 4. tool_result  draft_hr_email  → draft to Casey Morgan (not sent)
 5. final        → answer, 1191 characters
5.5 s, 3 LLM calls, 8200 tokens
```

The model worked out that "next Wednesday to Friday" is 13–15 January from the date in the system
prompt. It used the compliance tool's numbers exactly (6.67 available, 3.67 left, 4 days of notice,
request by 7 January) and put them in the draft. Two gaps are left for step 3's prompt work: the
answer had no inline citation, and it didn't offer the ticket.

## What the code enforces, whatever the LLM does

| Rule | How |
|---|---|
| **At most 8 tool calls** (R-4.1) | A counter. Calls beyond it get "Not run: tool-call limit reached". The next LLM call is offered no tools and is told to answer and say what it couldn't check |
| **The LLM can't create a ticket** (R-4.5) | See below |
| Broken tool calls don't crash the turn | Invalid JSON or an unknown tool name gets an error message the LLM can correct. Nothing reaches the server |
| Tool failures are visible | An MCP failure becomes `{"error": ...}` for the LLM and an `error` on the trace step |
| LLM failures are friendly (R-4.4) | `LlmError(kind, retry_after)` becomes "The assistant is busy right now…" with `retry_after` for the API |

### The ticket gate, in three layers

1. **The LLM can't ask for it.** The tool schema the LLM sees has no `confirm` or
   `confirmation_token` arguments; they're removed when the MCP tools are converted. The
   tool's description is replaced too, so it says the tool *prepares a preview*.
2. **The agent forces a preview anyway.** Even if the LLM invents `confirm: true`, the loop removes
   it and sends `confirm: false`.
3. **The token never reaches the LLM.** It's cut out of the preview result and kept in
   `pending_action`. Only the app, when the user clicks Confirm, can send it back (step 4). Without
   it the server refuses to create anything.

A test has the LLM send `confirm=true` with a guessed token. The server receives a preview request,
and the real token appears nowhere in what the LLM is sent.

## From MCP tools to LLM tools

`to_llm_tools` turns each discovered MCP tool into the OpenAI function format Groq expects (name,
description, JSON-schema parameters). Nothing is hard-coded: a new server tool appears to the LLM
automatically. On the way it:
- inlines `$ref`s (the compliance `details` model), because not every provider resolves them
- drops schema `title`s, which only repeat names, to save tokens. Arguments *named* `title` are
  kept; that was a bug in the first version, caught and tested
- hides the app-only ticket arguments (above)

All 8 tools together are about **3,100 tokens**, sent with every LLM call.

## Groq free-tier limits: a constraint for the demo and the eval

Measured from Groq's response headers: **8,000 tokens per minute and 100 requests per day**, the
same for every free model. One question costs about 8,000 tokens over 3–4 LLM calls, because the
tool list is resent each time. So:
- roughly **one question per minute**. Running Demo A straight after Demo B hit the limit, and
  the agent replied "busy, try again" as designed
- roughly **25–30 questions a day**, while the 26-item eval plus the four comparison runs need
  well over 100

**Decision: OpenRouter for every call.** Its free models allow 20 requests a minute and, after a
one-time purchase of $10 of credit, 1,000 requests a day, while each call stays free. The brief
names OpenRouter as an allowed provider. Nothing in the agent changed except the defaults:
`LLM_PROVIDER` picks the base URL and key, and `LLM_MODEL` picks the model, so going back to Groq
is a change to `.env`. Two OpenRouter details the client handles: a failed request still counts
toward the daily limit, and a free model's host can fail upstream and answer with no choices, which
the client turns into the usual "unavailable" error.

## The trace (R-4.3)

Each step records `type`, `tool`, `args`, a one-line `output_summary`, `duration_ms` and `error`.
These are operational facts, never the model's private reasoning. The summaries are written per
tool, e.g. `needs_exception: RMT-R4 failed`, `6.67 days available`,
`5 passages; top [POL-PTO-001 §Accrual › Carryover] (0.88)`.

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| Hand-written loop, no framework | Every step visible and testable; the trace and gate are ours | LangChain or similar: more hidden behaviour, harder to explain |
| Tools discovered at runtime | R-5.1; the server is the single source of tool definitions | Tool list written in the agent |
| Gate in code, three layers | The LLM can't be talked into confirming | A prompt rule only: prompts can be overridden by clever input |
| Limit counts tool calls (8) | Bounds cost and time per question | Counting LLM rounds: one round can request many tools |
| Scripted fake LLM in tests | Fast, free, deterministic. The real model is checked by hand and in the eval | Tests against Groq: slow, rate-limited, nondeterministic |
| temperature 0, seed 42 | Repeatable answers for the eval (R-1.3) | Default sampling |

## How we know it works

- `tests/test_agent_loop.py` (12 tests, scripted LLM and fake MCP):
  - an answer with no tools; a tool result fed back with the trace in order
  - several tool calls in one reply, each answered by ID
  - invalid JSON and an unknown tool answered with errors and never sent to the server
  - the 8-call limit, both across rounds and within one reply
  - the ticket gate; MCP and LLM failures
  - history and token counting; schema conversion, including the `title` case and the real
    server's tools with the confirmation arguments hidden
- `tests/test_agent_demo_b.py`: Demo B's gold sequence (compliance → balance → email → ticket
  preview) with a scripted LLM against the **real MCP server**. All tools succeed, the preview is
  pending, and no ticket file is written.

## Showing it in the demo

Before the UI exists, the command line shows the whole loop:
```powershell
python -m agent "Can I take next Wednesday to Friday off?" --employee E1007 --args
```
Talking point: *"The model chooses the tools and their arguments. Here it turned 'next Wednesday to
Friday' into 13–15 January. The code runs them, enforces the 8-call limit, and makes sure the model
can never create a ticket by itself."*
