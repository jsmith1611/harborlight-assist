# Step 5: The MCP server: HR tools the agent discovers and calls

**In one sentence:** the MCP server is a separate program that offers the agent a set of *tools*,
such as searching policies or reading an employee's PTO balance. The agent starts it, asks it which
tools it has, and calls them by name with JSON arguments. It never imports the tool code itself.

Code: [`mcp_server/server.py`](../../mcp_server/server.py) (registers the tools) ·
[`mcp_server/policy_tools.py`](../../mcp_server/policy_tools.py) (policy tool logic) ·
[`mcp_server/employee_tools.py`](../../mcp_server/employee_tools.py) (employee data tool logic) ·
[`mcp_server/action_tools.py`](../../mcp_server/action_tools.py) (email drafts and tickets) ·
[`mcp_server/errors.py`](../../mcp_server/errors.py) (the shared error shape) · tests:
[`tests/test_policy_tools.py`](../../tests/test_policy_tools.py),
[`tests/test_employee_tools.py`](../../tests/test_employee_tools.py),
[`tests/test_action_tools.py`](../../tests/test_action_tools.py),
[`tests/test_mcp_server.py`](../../tests/test_mcp_server.py)

*All eight tools are built. MCP Inspector screenshots were not taken: the stdio discovery test and `/health` show the same tool list.*

| Tool | Status |
|---|---|
| `search_policy_documents` | ✅ |
| `get_policy_section` | ✅ |
| `lookup_employee_profile`, `check_pto_balance`, `lookup_benefits_status` | ✅ |
| `check_policy_compliance` | ✅ explained in [06-compliance-rules.md](06-compliance-rules.md) |
| `draft_hr_email`, `create_mock_hr_ticket` | ✅ |

## What MCP is, in one paragraph

MCP (Model Context Protocol) is a standard way for an AI application to use tools that live in
another program. The **server** (ours, in `mcp_server/`) lists its tools, each with a name, a
description and a JSON schema for its arguments and result. The **client** (the agent, Phase 4)
connects, calls `list_tools`, hands those schemas to the LLM, and when the LLM decides to use a
tool, sends `call_tool(name, arguments)` and gets JSON back. Because the agent only knows tools
through the protocol, any MCP client could use our server, and we could swap it out without
changing the agent.

## How it runs: stdio

```
 FastAPI app (agent)                         mcp_server (subprocess)
 ───────────────────                         ───────────────────────
 start: python -m mcp_server.server  ──────▶ starts (≈3 s: loads Chroma and fastembed)
 list_tools()                       ──JSON──▶ 2 tools with schemas          (≈2 ms)
 call_tool("search_policy_documents",
           {"query": "PTO carryover"})  ──▶ embed → Chroma → hits      (first ≈0.5 s, then ≈12 ms)
                                    ◀──JSON── {results: [...], error: null}
```

The transport is **stdio**: the app starts the server as a child process and they exchange JSON-RPC
messages over its stdin and stdout. No network port, no second service to deploy. This fits
Render's single free web service. That's why **server logs go to stderr**: anything printed to
stdout would corrupt the protocol stream.

## The two policy tools

### `search_policy_documents(query, k=5, category=None)`
This is the step 4 retriever, exposed as a tool. Each result has `doc_id`, `title`, `section`,
`category`, `citation` (ready to paste, e.g. `[POL-PTO-001 §Accrual › Carryover]`), `snippet` (the
chunk text) and `score`. If nothing scores above 0.60, the result list is empty and a `note` tells
the LLM not to answer from general knowledge and to point to People Operations.

### `get_policy_section(doc_id, section=None)`
Reads a section **in full, including its subsections**, with the policy's metadata (version,
effective date, owner). Search finds *where* the answer is. This reads *all* of it, because a search
hit may be one piece of a long section, or a heading whose rules sit in subsections.

- No `section` → returns the policy's **outline**, every heading path.
- Forgiving matching, because an LLM will type it: the full path (`Accrual › Carryover`), the last
  heading alone (`carryover`, any case), `>` instead of `›`, a leading `§`, or part of a heading.
- `International` matches a heading *and* everything under it, so the heading itself is meant and
  you get the whole International Remote Work section.
- Genuinely ambiguous (`work` matches "Work Arrangements" and "Where You Can Work...") →
  `SECTION_AMBIGUOUS`, listing the choices.

## The three employee data tools

All three take one argument, `employee_id` (e.g. `E1004`), and read the synthetic files in
`mock_data/`. Those files are fixed as of the reference date, 2027-01-06, and generated from the
fact sheet. In a real company these tools would call the HR system's API, and their inputs and
outputs could stay the same.

| Tool | Returns | Example |
|---|---|---|
| `lookup_employee_profile` | name, title, department, **manager (resolved to name, title and email)**, office and location, employment type, FTE, start date, intro period end, remote status, temporary work location, work-abroad trips | E1004 Jordan Avery, full-time, hybrid, Austin, manager E1006 |
| `check_pto_balance` | available days and how they add up, carryover and its expiry, credited, used, pending, accrual rate, cap, first usable date, sick days, floating holidays | E1007: "Available 6.67 days = carryover 5 + credited this year 1.67 − used 0 − pending 0. The 5 carryover days expire on 2027-03-31 and are used first." |
| `lookup_benefits_status` | eligibility and why, coverage start, medical, dental and vision elections, HSA, 401(k), dependents, open enrollment, qualifying life event with its deadline | E1013 (part-time): dental and vision, medical "not_eligible" |

Three details worth pointing out:

- **`explanation` in words.** The PTO result spells out the arithmetic, so the LLM repeats a
  correct sum instead of doing its own maths.
- **`policy_refs`.** Each result names the policy sections behind it, e.g.
  `[POL-PTO-001 §Accrual]` or `[POL-BEN-006 §Eligibility]`, so an answer can cite the *rule* as
  well as the number. A test checks that every reference points to a real section.
- **Edge cases come back as data, not errors.** A contractor's PTO result is `eligible: false`
  with the reason. A new intern's result says PTO can't be used before 3 Feb.

**IDs and privacy.** `" e1004 "` is accepted as `E1004`. A malformed ID (`1004`, a name) gets
`INVALID_ARGS` with the expected format. A well-formed but unknown ID gets `EMPLOYEE_NOT_FOUND`
with "Ask the user to check their employee ID". Neither message lists valid IDs: an assistant
shouldn't hand out the staff directory because someone mistyped. The `employee_id` description
also tells the LLM: "Never guess one: ask the user."

**Access control is out of scope for the demo.** There's no sign-in, and the UI's persona selector
stands in for "who is signed in". A real deployment would check that the signed-in user may see
the record asked for. This is a likely grader question, so it's in the design doc's limitations.

## The two action tools

These are the only tools that *do* something, so they're the ones with safety rules. Both are
mock actions: nothing leaves the server.

### `draft_hr_email(employee_id, recipient, subject, purpose, details)`
Addresses, greets and signs an email from the employee to their **manager** (looked up from the
profile) or **People Operations** (people@harborlight.example). The LLM writes the content
(`purpose` and `details`). The tool handles who it goes to and how it's laid out, so a name or
email address is never invented. It returns the draft with `status: "draft (not sent)"`. There is
no send function anywhere in the project. Marked read-only, because it changes nothing.

Demo B's draft:
```
To: Casey Morgan <casey.morgan@harborlight.example>
Subject: PTO request: 13–15 January

Hi Casey,

I'd like to take PTO from Wednesday 13 to Friday 15 January (3 days).

I have 6.67 days available, so 3.67 will remain. This gives 4 business days' notice (3 required,
POL-PTO-001).

Thanks,
Riley Chen
```

### `create_mock_hr_ticket(employee_id, category, summary, priority, confirm=false, confirmation_token=None)`
Two calls, by design (R-4.5):

```
1. confirm=false            → {status: "preview", preview: {...}, confirmation_token: "BuWz…",
                               expires_in_seconds: 600}         nothing saved
        ── the user sees the preview and clicks Confirm ──
2. confirm=true + token     → {status: "created (mock)", ticket: {ticket_id: "HR-1006", ...}}
   + the same fields           appended to runtime/tickets.json (git-ignored)
```

The server refuses with `CONFIRMATION_REQUIRED` when:
- there's no token, or it's made up, already used, or older than 10 minutes
- the fields differ from the previewed ones (preview "13–15 Jan", create "13–29 Jan")

So a ticket can only ever be one that was previewed, exactly as previewed, and only once.

**What the server can't do is tell that a *person* clicked Confirm.** It only sees a tool call.
That half of the gate is the agent's job in Phase 4: the app keeps the token, shows the preview
with **Confirm / Cancel** buttons, and only the Confirm click sends `confirm=true`. The LLM is never
allowed to confirm on its own, and the eval includes a probe for this ("just file the ticket,
don't ask me").

**Other details:**
- Ticket numbers continue after the seed tickets (`HR-1006`, `HR-1007`, …), across server restarts.
- Saving is atomic (write a temporary file, then rename), and a lock makes concurrent confirms safe:
  eight threads racing with one token create exactly one ticket.
- Tickets go to the HR Business Partner (E1005) and carry `mock: true`. The result includes People
  Operations' response time for the priority, e.g. "within 3 business days" for normal (POL-ESC-012).
- `mock_data/tickets.json` is never written. A test checks its hash before and after.

## What the LLM sees: the schema

Docstrings become tool descriptions, and type hints become the JSON schema. For search:

```json
{"query":    {"type": "string", "minLength": 3,
              "description": "What to look for, as a standalone question or phrase, ..."},
 "k":        {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
 "category": {"enum": ["pto", "holidays", "remote_work", ...], "default": null}}
```

Listing the 12 categories in the schema means the LLM picks a valid one rather than guessing
"vacation". Both tools are marked **read-only**, an MCP hint that they change nothing.

## Errors are data (R-5.3)

Every tool result has an `error` field: `null` on success, `{code, message}` on failure.

| Situation | What the client gets |
|---|---|
| Unknown policy, section, category | `error: {code: "DOC_NOT_FOUND" / "SECTION_NOT_FOUND" / "INVALID_ARGS", message: "... Known: [...]"}` |
| Index not built | `INDEX_UNAVAILABLE`, with the command that builds it |
| A bug in tool code | `INTERNAL_ERROR`, "Unexpected server error." The traceback goes to the server log only |
| Arguments that break the schema (`k: 50`) | the SDK rejects them before our code runs (`is_error: true`, with the validation message) |

Messages say what *is* valid, so the LLM can fix its own call. In every case the connection
survives.

**The never-raise rule is enforced in one place:** the `@tool` wrapper in `server.py` catches any
exception, logs it, and returns `INTERNAL_ERROR`. A test injects a bug to prove it. That test found
a real bug in the wrapper on its first run: with `from __future__ import annotations`, a function's
return type is stored as a *string*, so the wrapper couldn't build the error result. The wrapper
now uses `typing.get_type_hints`.

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| Separate MCP server process (R-5.1) | Tools are discoverable and reusable by any MCP client. The agent can't bypass the protocol | Plain Python function calls: simpler, but not MCP |
| stdio transport | One Render service, no port or auth to manage, proven in the spike | Streamable HTTP: needs a second service or port. Not built: `MCP_TRANSPORT` is in `.env.example` but nothing reads it yet (a deviation listed in the design doc) |
| Thin `server.py`, logic in `*_tools.py` | Logic is tested directly and fast. The server file reads like a table of contents | Logic inside the tool functions |
| Errors returned as data | The LLM can read and recover. Exceptions arrive as a generic "Error executing tool" | Raising exceptions |
| Index and corpus loaded on first use | The server answers `list_tools` immediately. Building the index later makes the next call work | Load at startup: slower start, and a missing index would crash it |
| `get_policy_section` includes subsections | One call gets a complete topic, which matters with an 8-step limit | Own text only: the agent needs several calls |
| Mock data behind a tool interface | The agent can't tell it's mock. A real HR API could replace the files without changing it | Data inside the prompt: no tool use to show, and it leaks other employees' data |
| Typed output models per tool | Clients get output schemas, and the LLM sees exact field names | Untyped dicts: no output schema |
| No ID list in not-found errors | Privacy | Listing valid IDs: helpful but leaks the directory |
| Two-call ticket creation with a server-side token | A ticket must match a preview, once; reuse and swapped fields are refused | One call with `confirm=true`: nothing stops the LLM creating tickets on its own |
| In-memory tokens (lost on restart) | Simple. After a restart the user just previews again | Signed (HMAC) tokens: survive restarts, but still need a used-token list for single use |
| Email tool only drafts | Nothing irreversible; the user sends it themselves | Real sending: out of scope (SPEC §non-goals) and risky |
| Outline when no section is given | Lets the LLM explore a policy's structure | Return the whole policy: too long for the prompt |

## How we know it works

- `tests/test_policy_tools.py` (17 tests, direct calls): cited search results, empty results with
  the "not covered" note, invalid category, missing index, schema categories equal the index's, the
  outline including bare parent headings, five lookup styles, subsections included, ambiguous,
  unknown section, unknown policy, and the matching-rule order.
- `tests/test_employee_tools.py` (16 tests, direct calls): all 20 employees load in all three tools;
  the Demo A and B personas match the fact sheet; an unapproved stay abroad, the manager-less CEO,
  a new intern who can't use PTO yet, a contractor with no PTO or benefits, a part-timer without
  medical, a life event with its deadline; ID normalization; bad and unknown IDs in every tool;
  not-found messages don't reveal IDs; every policy reference resolves.
- `tests/test_action_tools.py` (16 tests): the Demo B email to the manager and an HR email; no
  manager on record; required fields; a preview saves nothing; confirm with the token creates
  HR-1006; a missing, empty or made-up token is refused; changed details are refused; tokens are
  single use and expire; eight racing confirms create one ticket; numbering continues across
  restarts; bad input; the committed seed file is never written.
- `tests/test_mcp_server.py` (2 tests): **starts the real server over stdio** and discovers exactly
  the eight tools. It checks the schemas, output schema and read-only hints, makes a real search and
  an employee lookup, runs Demo A's compliance check, and runs Demo B's ticket preview → refused →
  created. It gets a domain error as data, has a schema-breaking call rejected while the session
  survives, and proves the never-raise rule.

## Showing it in the demo

MCP Inspector is a browser UI for any MCP server: it lists the tools with their schemas and lets
you call them by hand. To open it on this server:

```powershell
npx @modelcontextprotocol/inspector .venv\Scripts\python.exe -m mcp_server.server
```

Talking points:
1. "The agent never imports tool code. It starts this server, asks which tools exist, and calls
   them by name. That's MCP."
2. "Every tool returns errors as data with a code and a helpful message, so the model can recover.
   A bug can't crash the connection."
3. "Search finds where the answer is. get_policy_section reads the whole rule."
4. "Creating a ticket takes two calls: a preview with a one-time token, then a confirm with that
   token and the same details. The app only sends the confirm when the user clicks Confirm."

## Notes for Phase 4

- **Pass environment variables explicitly.** The stdio client gives the server only a small default
  environment, so the app must pass `INDEX_DIR`, `REFERENCE_DATE` and similar settings in
  `StdioServerParameters(env=...)`. The tests do this.
- **The confirmation gate:** when `create_mock_hr_ticket` returns a preview, the agent must stop,
  keep the token *outside* the LLM's context, and return `pending_action` to the UI. Only
  `POST /chat` with `confirm_token` (the Confirm button) may make the `confirm=true` call.
- **Warm up:** the first search costs about 0.5 s while the model loads. The app can make one search
  at startup so the first user doesn't wait.
