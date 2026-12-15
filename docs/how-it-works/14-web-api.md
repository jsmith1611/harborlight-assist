# 14. The web API: what the page and the grader call

**Code:** [`app/main.py`](../../app/main.py), [`app/sessions.py`](../../app/sessions.py),
[`app/citations.py`](../../app/citations.py), [`rag/index_info.py`](../../rag/index_info.py) ·
**Tests:** [`tests/test_app.py`](../../tests/test_app.py)

```
uvicorn app.main:app --port 8000
```

| Endpoint | What it does |
|---|---|
| `GET /health` | `{status, mcp: {connected, tools}, index: {chunks, docs}, llm: {provider, model, configured}, memory, version}` (`memory`: see explainer 17). Always 200; `status` is `degraded` if any part is missing |
| `GET /employees` | the demo personas for the picker (ID, name, title) |
| `GET /demo-tasks` | Demo A (E1004, Lisbon) and Demo B (E1007, PTO with email and ticket), ready to send |
| `POST /chat` | `{message, employee_id?, session_id?}` → `{answer, citations[], trace[], pending_action?, escalated, latency_ms, session_id, stopped, retry_after}` |
| `POST /actions/{id}/confirm` | the Confirm button: `{employee_id}` → `{status: created, ticket}`, or 404 |
| `POST /actions/{id}/cancel` | the Cancel button |

## Startup (the lifespan)

When uvicorn starts the app, it starts the MCP server as a subprocess and connects (page 7),
builds the LLM client from the environment, and creates the in-memory stores for pending
actions and conversations. If the MCP server can't start, the app starts anyway: `/health` says
`degraded`, and `/chat` answers that the tools are unavailable (page 13). On shutdown it stops
the MCP server, so no process is left behind.

## Design points

- **Confirm is an endpoint, not a chat flag.** The spec first had a `confirm_token` on `/chat`.
  Confirming isn't something you say, it's a button, and the browser must never hold the server's
  token. So `/chat` returns an `action_id`, and only `POST /actions/{id}/confirm` creates the
  ticket (page 12). SPEC R-6.2 is updated to match.
- **Conversations** (`app/sessions.py`): `/chat` returns a `session_id`; sending it back makes
  the recent messages (last 10, text only) the agent's history, so "what about 10 days?" works.
  A session belongs to one employee: switching persona starts a new conversation, so one
  person's answers never become another's context. Idle sessions expire after an hour.
- **Citations with snippets** (`app/citations.py`): each citation kept in the answer, paired
  with the text the tool returned for it, so the page can show the policy text next to the claim.
- **`/health` doesn't open the index.** Ingestion writes `policies.build_info.json` next to the
  index; `/health` reads that. Opening Chroma in the web app too would load the index twice in
  Render's 512 MB.
- **Input limits:** messages 1–2,000 characters; employee IDs must look like `E1234`; anything
  else is a 422 before the agent runs.
- **Errors:** an unexpected exception becomes a 500 with a plain message; the details go to the
  server log, not the user.
- **Every question and every Confirm/Cancel is logged** to the trace log (page 13).

## Found while testing it live

Demo B over HTTP once checked **11–13 January** instead of 13–15: the model decided 11 January
2027 was a Wednesday (it's a Monday), so the compliance check said "needs exception", and the
email and ticket followed. It was the second weekday mistake (after "Saturday 7 January"), so
the system prompt now includes a **calendar**: this week and the next three, Monday to Sunday,
one week per line, and the rule "next Wednesday = the Wednesday in the next calendar week".
About 150 tokens. After that, Demo B checked 13–15 January and was allowed.

## How to show it in the demo

Open `/health` first (it also wakes the service after a cold start). Then `/docs` shows every
endpoint with its request and response shapes, and `examples/` has ready-made requests.
