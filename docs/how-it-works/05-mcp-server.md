# Step 5: The MCP server: HR tools the agent discovers and calls

**In one sentence:** the MCP server is a separate program that offers the agent a set of *tools*,
such as searching policies or reading an employee's PTO balance. The agent starts it, asks it which
tools it has, and calls them by name with JSON arguments. It never imports the tool code itself.

Code: [`mcp_server/server.py`](../../mcp_server/server.py) (registers the tools) ·
[`mcp_server/policy_tools.py`](../../mcp_server/policy_tools.py) (policy tool logic) ·
[`mcp_server/errors.py`](../../mcp_server/errors.py) (the shared error shape) · tests:
[`tests/test_policy_tools.py`](../../tests/test_policy_tools.py),
[`tests/test_mcp_server.py`](../../tests/test_mcp_server.py)

*This page grows as Phase 3 adds tools. So far: the two policy tools.*

| Tool | Status |
|---|---|
| `search_policy_documents` | ✅ this step |
| `get_policy_section` | ✅ this step |
| `lookup_employee_profile`, `check_pto_balance`, `lookup_benefits_status` | next |
| `check_policy_compliance` | later in Phase 3 |
| `draft_hr_email`, `create_mock_hr_ticket` | later in Phase 3 |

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
| stdio transport | One Render service, no port or auth to manage, proven in the spike | Streamable HTTP: needs a second service or port. Kept as an option (`MCP_TRANSPORT=http`) |
| Thin `server.py`, logic in `*_tools.py` | Logic is tested directly and fast. The server file reads like a table of contents | Logic inside the tool functions |
| Errors returned as data | The LLM can read and recover. Exceptions arrive as a generic "Error executing tool" | Raising exceptions |
| Index and corpus loaded on first use | The server answers `list_tools` immediately. Building the index later makes the next call work | Load at startup: slower start, and a missing index would crash it |
| `get_policy_section` includes subsections | One call gets a complete topic, which matters with an 8-step limit | Own text only: the agent needs several calls |
| Outline when no section is given | Lets the LLM explore a policy's structure | Return the whole policy: too long for the prompt |

## How we know it works

- `tests/test_policy_tools.py` (17 tests, direct calls): cited search results, empty results with
  the "not covered" note, invalid category, missing index, schema categories equal the index's, the
  outline including bare parent headings, five lookup styles, subsections included, ambiguous,
  unknown section, unknown policy, and the matching-rule order.
- `tests/test_mcp_server.py` (2 tests): **starts the real server over stdio**, discovers exactly
  the expected tools, checks the schemas, output schema and read-only hint, makes a real search, gets
  a domain error as data, has a schema-breaking call rejected while the session survives, and proves
  the never-raise rule.

## Showing it in the demo

MCP Inspector is a browser UI for any MCP server. It's planned for the end of Phase 3, with
screenshots for the docs:

```powershell
npx @modelcontextprotocol/inspector .venv\Scripts\python.exe -m mcp_server.server
```

Talking points:
1. "The agent never imports tool code. It starts this server, asks which tools exist, and calls
   them by name. That's MCP."
2. "Every tool returns errors as data with a code and a helpful message, so the model can recover.
   A bug can't crash the connection."
3. "Search finds where the answer is. get_policy_section reads the whole rule."

## Notes for Phase 4

- **Pass environment variables explicitly.** The stdio client gives the server only a small default
  environment, so the app must pass `INDEX_DIR`, `REFERENCE_DATE` and similar settings in
  `StdioServerParameters(env=...)`. The tests do this.
- **Warm up:** the first search costs about 0.5 s while the model loads. The app can make one search
  at startup so the first user doesn't wait.
