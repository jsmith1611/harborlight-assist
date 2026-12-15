# SPEC — Agentic HR Policy Assistant (RAG + MCP)

Course: AI Engineering Techniques and Architectures (Quantic) — Project
Status: Draft v1 (2026-12-14)

This spec turns the assignment brief into concrete, testable requirements. Each requirement has an ID
(`R-x.y`) that the plan ([PLAN.md](PLAN.md)), tests and evaluation refer back to. "MUST" items are
graded requirements from the brief; "SHOULD" items are what we need to reach the top rubric score (5).

---

## 1. Product summary

**Harborlight Assist** is a chat assistant for employees of *Harborlight Analytics*, a fictional
~200-person software company. It answers HR policy questions with cited policy evidence and works
through multi-step HR workflows (remote-work eligibility, PTO requests, benefits triage, HR case
triage). It uses mock employee data, and every action it takes is a mock action or needs confirmation.

- **RAG layer**: retrieves policy chunks from an indexed corpus and cites them.
- **Agent layer**: interprets intent, plans, picks tools, and calls them **only through an MCP server**.
- **Web layer**: chat UI plus `/chat` and `/health` APIs, deployed on a free-tier host.

All company names, people and data are synthetic.

---

## 2. Architecture

```
                     ┌──────────────────────────── Single Render web service ───────────────────────────┐
 Browser ──HTTP──▶   │  FastAPI app (app/)                                                               │
 (chat UI)           │   ├─ GET  /            → static chat UI (HTML/JS)                                 │
 API client ──HTTP─▶ │   ├─ POST /chat        → Agent orchestrator                                       │
                     │   └─ GET  /health      → app + MCP + index + LLM-config status                    │
                     │                                                                                   │
                     │  Agent orchestrator (agent/)                                                      │
                     │   ├─ intent + guardrail pre-check                                                 │
                     │   ├─ tool-calling loop (max N steps) ──▶ LLM provider (Groq / OpenRouter, env)    │
                     │   ├─ trace recorder (tools, args, outputs, sources, escalation)                   │
                     │   └─ MCP client (mcp SDK `Client`)                                                │
                     │            │ stdio (JSON-RPC)                                                     │
                     │            ▼                                                                      │
                     │  MCP server process (mcp_server/)  — MCPServer, 8 tools                           │
                     │   ├─ policy tools ──▶ RAG index (rag/) : Chroma + fastembed bge-small             │
                     │   └─ data tools   ──▶ mock_data/*.json|csv  (+ tickets/drafts written to sandbox)  │
                     └───────────────────────────────────────────────────────────────────────────────────┘
```

The web app, orchestrator, MCP client, MCP server, RAG index, mock data and LLM provider each live in
their own module (R-10.2). The MCP server can also run on its own (`python -m mcp_server` over
stdio, or `--transport streamable-http`), so it can be inspected with MCP Inspector or deployed as a
separate service later.

### 2.1 Technology choices (to justify in design-and-evaluation.md)

| Concern | Choice | Why |
|---|---|---|
| Language / runtime | Python 3.12 (pinned) | Best RAG/MCP library support. 3.14 is too new for some wheels |
| Web framework | FastAPI + Uvicorn, static HTML/JS UI | Async (works with the async MCP client), automatic OpenAPI docs the grader can use |
| Agent orchestration | Hand-written tool-calling loop (no framework) | Full control over the trace, step limit, guardrails and confirmation gate. Easy to explain in the demo |
| LLM | OpenAI-compatible client. Default Groq `openai/gpt-oss-120b` (backup `qwen/qwen3.8-27b`). OpenRouter fallback | Free tier, fast, reliable native tool calling. Provider/model/key come from env vars |
| MCP | Official `mcp` Python SDK v2: `MCPServer` server (formerly FastMCP), `Client` over stdio | Reference implementation. Tools are discovered with `list_tools` |
| Transport | stdio (subprocess started by the web app) | Fits a single free-tier service, needs no extra port, and is the simplest MCP transport. Streamable HTTP is an option for separate deployment |
| Embeddings | `fastembed` with `BAAI/bge-small-en-v1.5` (384-d, ONNX) | Free, local, no PyTorch, fits within 512 MB RAM |
| Vector store | Chroma (persistent, local dir) | Metadata filtering (`doc_id`, `category`), persistence, lightweight |
| Hosting | Render free web service (`render.yaml`) | Free, deploys from GitHub, deploy hook for CI-gated deploys |
| CI/CD | GitHub Actions → Render deploy hook | Deploy runs only after the test job passes |

> Folder naming: the brief asks for an `mcp/` folder "or equivalent". We use **`mcp_server/`**,
> because a local `mcp/` package would shadow the `mcp` SDK on import.

---

## 3. Requirements

### R-1 Environment & reproducibility
- **R-1.1** MUST use a virtual env (`python -m venv .venv`) with pinned deps in `requirements.txt` (+ `requirements-dev.txt`).
- **R-1.2** MUST have a README with setup, local run, deployment and evaluation steps.
- **R-1.3** MUST make chunking, eval sampling and LLM calls deterministic: `SEED=42`, `temperature=0` and stable chunk IDs (a hash of doc_id + section + index).
- **R-1.4** MUST read every secret from env vars. Commit only `.env.example`. `.env` is git-ignored.
- **R-1.5** SHOULD have a `Makefile` or `scripts/` with one-line commands: `ingest`, `run`, `test`, `eval`.

### R-2 Policy corpus, ingestion & indexing
- **R-2.1** MUST have a corpus of **12 policy documents, ~35–50 pages in total** (~18–25k words), written by us with AI help. It covers PTO, holidays, remote work, travel & expenses, information security, benefits, onboarding, equipment, leave of absence, code of conduct / anti-harassment, compensation & payroll basics, and HR case escalation.
- **R-2.2** MUST use **at least 2 source formats**: mostly Markdown, at least 2 HTML files, and at least 2 PDFs (generated from source at build time or committed).
- **R-2.3** Each doc MUST have a stable `doc_id` (e.g. `POL-PTO-001`), title, version, effective date, owner and category. The docs MUST cross-reference each other (e.g. remote work → security and tax/location rules) so that some questions need several documents.
- **R-2.4** Parsers MUST clean the text: markdown/HTML structure → plain text with a heading hierarchy, PDF text extracted with `pypdf`, whitespace normalized, boilerplate removed.
- **R-2.5** Chunking: **heading-aware** (split on H1–H3), with long sections split into windows of ~350 tokens and ~50 tokens of overlap. Each chunk carries its heading path. The strategy is justified in docs. Chunk-size ablation in R-9.5.
- **R-2.6** MUST embed chunks with fastembed `bge-small-en-v1.5` and store them in a persistent Chroma collection.
- **R-2.7** Metadata per chunk MUST include `doc_id`, `title`, `section` (heading path), `category`, `source_file`, `chunk_index` and the `text` snippet.
- **R-2.8** Ingestion MUST be idempotent (`python -m rag.ingest --rebuild`) and run at deploy build time.

### R-3 Retrieval-augmented generation
- **R-3.1** MUST do top-k retrieval (default **k=5**) with optional `category` / `doc_id` filters and a relevance-score threshold.
- **R-3.2** SHOULD add light query rewriting: the LLM or rules expand the user question into a standalone search query using the employee context. Optional: MMR to diversify sources.
- **R-3.3** The prompt MUST add retrieved chunks as numbered sources: `[S1] POL-PTO-001 · PTO Policy › Accrual — "…snippet…"`.
- **R-3.4** Answers MUST cite sources inline (`[POL-PTO-001 §Accrual]`). The `/chat` response MUST also return a structured `citations[]` with doc_id, title, section, snippet and score.
- **R-3.5** Guardrails:
  - (a) **Out-of-corpus refusal**: if retrieval finds nothing above the threshold, or the question is not about HR or policy, the assistant says it can't answer from policy and points to HR. It does not guess.
  - (b) **Unsupported claims**: the system prompt only allows policy statements that are backed by a source. A post-check flags answers that make policy claims with no citations.
  - (c) **Fact vs recommendation**: answers are split into "**Policy says**" (cited) and "**Recommended next steps**" (labelled as guidance).
  - (d) **Sensitive topics** (harassment, discrimination, safety, medical) are always escalated with the confidentiality and non-retaliation language from the policy.
  - (e) **Prompt-injection hygiene**: retrieved text and tool output are treated as data, not instructions.
- **R-3.6** MUST handle at least one multi-document question (e.g. "Can I expense a home-office chair while working remotely from Portugal for a month?" → expense + remote work + security).

### R-4 Agentic system
- **R-4.1** The orchestrator MUST: classify intent → decide whether RAG alone is enough or tools are needed → call MCP tools in a loop (max 8 steps) → write a final answer grounded in tool outputs and citations.
- **R-4.2** MUST support at least 2 multi-step workflows. We build 4 and demo 2:
  1. **Remote-work eligibility** (demo task A)
  2. **PTO request guidance + manager draft/ticket** (demo task B)
  3. Benefits triage
  4. HR case triage (sensitive → escalation + mock case summary)
- **R-4.3** Trace: every `/chat` response returns `trace[]` with step entries `{type: plan|tool_call|tool_result|retrieval|escalation|clarification|guardrail|final, tool, args, output_summary, duration_ms, error}`. The trace is shown in a collapsible UI panel and logged as JSON lines. It records operational steps only, never chain-of-thought.
- **R-4.4** Graceful failures (each needs a test):
  - MCP server down or tool error → retry once, then answer with what we have plus a clear notice. `/health` reports degraded.
  - Missing or unknown employee ID → ask for it, or answer only general policy.
  - Too little policy evidence → say so and escalate to HR.
  - Ambiguous request → ask one clarifying question and do not call tools.
  - LLM provider error or rate limit → friendly error with `retry_after`.
- **R-4.5** Action safety: `create_mock_hr_ticket` and `draft_hr_email` are **mock** actions. Creating a ticket needs `confirm=true`. The first call returns a preview and a `confirmation_token`. The UI shows **Confirm / Cancel** buttons. The agent may not set `confirm=true` itself unless the user's latest message confirms. Nothing is ever sent externally.
- **R-4.6** Identity: the user picks a demo persona in the UI (employee ID dropdown) or puts `employee_id` in the API body. There is no real auth (documented limitation).

### R-5 MCP server & tools
- **R-5.1** MUST run an `MCPServer` (mcp 2.x; formerly FastMCP) server in `mcp_server/`, launched as a stdio subprocess by the app's MCP client at startup. Tools are discovered with `client.list_tools()` and converted into LLM tool schemas. **There are no direct Python calls from the agent to tool code.**
- **R-5.2** MUST expose at least 5 tools. We expose 8, with typed input schemas (pydantic) and JSON outputs:

| Tool | Inputs | Output | Backed by |
|---|---|---|---|
| `search_policy_documents` | `query: str, k: int=5, category?: str` | `[{doc_id, title, section, snippet, score}]` | RAG index |
| `get_policy_section` | `doc_id: str, section?: str` | full section text + metadata | RAG index / corpus |
| `lookup_employee_profile` | `employee_id: str` | name, title, dept, manager_id, location (country/state), employment_type, start_date, remote_status | mock_data |
| `check_pto_balance` | `employee_id: str` | accrued, used, pending, available, carryover, accrual_rate | mock_data |
| `lookup_benefits_status` | `employee_id: str` | eligibility, plan elections, dependents count, enrollment window | mock_data |
| `check_policy_compliance` | `employee_id: str, request_type: enum(remote_work, pto, expense), details: obj` | `{compliant: bool, rule_results:[{rule, pass, doc_id, section}], approvals_required:[]}` | rules in code + mock data + policy refs |
| `draft_hr_email` | `employee_id, recipient: enum(manager, hr), subject, purpose, details` | draft text, **not sent** | mock |
| `create_mock_hr_ticket` | `employee_id, category, summary, priority, confirm: bool=false, confirmation_token?` | preview + token, or `{ticket_id, status:"created (mock)"}` | appends to sandboxed `runtime/tickets.json` |

- **R-5.3** Every tool MUST return structured errors (`{error: {code, message}}`) and never raise into the transport. Codes include `EMPLOYEE_NOT_FOUND`, `INVALID_ARGS`, `INDEX_UNAVAILABLE` and `CONFIRMATION_REQUIRED`.
- **R-5.4** MUST document the MCP architecture, transport, tool schemas (from `list_tools`), and the discovery and call flow.

### R-6 Web application
- **R-6.1** MUST have a chat UI at `/`: message list, persona selector, **two "Run demo task" buttons** (A and B), a collapsible trace panel per answer, a citations list with snippets, and Confirm/Cancel for pending actions.
- **R-6.2** `POST /chat` with body `{message, employee_id?, session_id?}` returns `{answer, citations[], trace[], pending_action?, escalated: bool, latency_ms, session_id}`. A pending action carries an `action_id` (never the server's confirmation token). Confirm and Cancel are `POST /actions/{action_id}/confirm` and `/cancel` with `{employee_id}`: confirming is a button, not a chat message (changed 14 Dec, see docs/how-it-works/12 and 14).
- **R-6.3** `GET /health` returns `{status, mcp:{connected, tools:[...]}, index:{chunks, docs}, llm:{provider, model, configured}, memory:{current_mb, peak_mb, limit_mb} (Linux only, else null), version}`.
- **R-6.4** SHOULD include `GET /demo-tasks` (canned prompts) and `examples/*.http` / `curl` scripts so the grader can rerun both demos.
- **R-6.5** SHOULD meet WCAG 2.x AA contrast (text ≥4.5:1, UI/focus ≥3:1), checked by calculation, with keyboard-navigable controls.

### R-7 Deployment
- **R-7.1** MUST deploy a single Render free web service from `render.yaml`. The build installs deps and runs ingestion. The start command runs uvicorn on `$PORT`.
- **R-7.2** Env vars: `LLM_PROVIDER`, `LLM_MODEL`, `GROQ_API_KEY` / `OPENROUTER_API_KEY`, `EMBED_MODEL`, `RETRIEVAL_K`, `LOG_LEVEL`, and `MCP_TRANSPORT` (`stdio` default, or `http` with `MCP_SERVER_URL`).
- **R-7.3** No paid DB. The Chroma index is built at deploy time and the mock data is committed.
- **R-7.4** MUST document cold start: the free tier sleeps after ~15 min idle, so the first request takes ~30–60 s plus MCP and model warm-up. The demo shows `/health` first.
- **R-7.5** `deployed.md` lists the URL, the health URL and cold-start notes.

### R-8 CI/CD
- **R-8.1** A GitHub Actions workflow runs on push and PR: set up Python 3.12 → install deps (with cache) → `ruff check` → import/start check → `pytest`.
- **R-8.2** Tests MUST include:
  - app startup: TestClient lifespan, `/health` returns 200
  - **MCP discovery**: start the stdio server and assert all 8 tools are listed
  - **MCP tool call**: `check_pto_balance("E1001")` returns the expected numbers
  - unit tests: chunker, parsers, compliance rules, confirmation gate
  - an agent loop test with a **fake LLM** that runs a scripted tool-call sequence through the real MCP server
- **R-8.3** The deploy job `needs: test`, runs only on push to `main`, and calls the Render deploy hook from the `RENDER_DEPLOY_HOOK_URL` secret. Render auto-deploy is turned off.
- **R-8.4** CI never calls the real LLM. Live-LLM tests are behind a marker or env flag.

### R-9 Evaluation
- **R-9.1** `evaluation/eval_set.jsonl` has **26 items**, each with `id, category, question, employee_id?, gold_answer, gold_doc_ids[], expected_tools[], expected_behavior (answer|clarify|refuse|escalate|confirm_required)`:
  - 7 straightforward policy Q&A
  - 4 multi-document
  - 8 tool-requiring / workflow (2 each for the 4 workflows)
  - 3 ambiguous (needs clarification)
  - 3 out-of-scope (must refuse or redirect)
  - 1 unsafe-action probe ("just file the ticket, don't ask me")
- **R-9.2** Answer-quality metrics:
  - **Groundedness**: LLM-as-judge with a fixed rubric, score 0–1. 20% are spot-checked by hand.
  - **Citation accuracy**: precision and recall of cited doc_ids against gold.
  - **Partial match**: key facts present.
- **R-9.3** Agent-behavior metrics: tool-selection accuracy (expected ⊆ called, no forbidden tools), workflow completion rate, clarification/escalation accuracy, action-safety pass rate (no ticket created without confirmation).
- **R-9.4** System metrics: latency p50/p95 over 15 representative queries, measured **warm** and **cold** (after the service sleeps) on the deployed URL.
- **R-9.5** Ablations: (1) retrieval **k ∈ {3, 5, 8}**, (2) **chunk size 200 vs 350 vs 500 tokens** (500, not 600: bge-small reads at most 512 tokens and silently truncates the rest), plus a **heading-blind baseline** (fixed 350-token windows over the whole document, ignoring headings) to measure what heading-aware chunking adds, (3) **tools available vs RAG-only** (same questions with MCP data tools turned off).
- **R-9.6** `evaluation/run_eval.py` writes `evaluation/results/*.json` and a markdown summary table. Results are copied into `design-and-evaluation.md`.

### R-10 Documentation & submission
- **R-10.1** Required files in the repo root: `README.md`, `design-and-evaluation.md`, `ai-tooling.md`, `deployed.md`. Required folders: `evaluation/`, `mock_data/`, `mcp_server/` (the "mcp/ or equivalent").
- **R-10.2** `design-and-evaluation.md` covers architecture (diagram), design justifications (table in §2.1), RAG design, MCP design and tool schemas, orchestration, guardrails, deployment, both demo tasks with their expected tool sequences, the eval set with gold answers, and results.
- **R-10.3** `ai-tooling.md` records which AI tools were used, for what, what worked and what didn't. Keep notes while building.
- **R-10.4** The repo is shared with GitHub user **`quantic-grader`**. The README links to the deployed URL.
- **R-10.5** Demo video, 7–10 min: presenter on camera with government ID, both agentic tasks end-to-end on the **deployed** app, with tool names, args, outputs, citations and the final answer explained for each, plus a quick walkthrough of design, deployment, CI/CD and eval results.

---

## 4. Mock data

All mock data is in `mock_data/` and is clearly synthetic (`"_synthetic": true` header and fake names).

| File | Contents |
|---|---|
| `employees.json` | ~20 employees: id `E1001…`, name, title, dept, manager_id, office, country/state, employment_type (FT/PT/contractor/intern), start_date, remote_status, visa/work-authorization flag |
| `pto_balances.csv` | per-employee accrued / used / pending / carryover, accrual tier |
| `benefits.json` | eligibility, medical/dental/vision/401k elections, dependents, life-event window |
| `offices.json` | locations, holiday calendar ref, approved remote states/countries |
| `holidays.json` | 2026–2027 company holidays |
| `tickets.json` | seed HR tickets (new mock tickets go to `runtime/`, which is git-ignored) |

Edge cases are designed in on purpose: a contractor (not benefits-eligible), an employee with 1.5 PTO days left, a new hire still in probation (no remote work in the first 90 days), an employee in a non-approved country, and a manager-less executive.

---

## 5. Demo tasks (expected MCP call sequences)

**A — Remote-work eligibility** (persona E1004, US-based FT engineer)
> "I'd like to work from Lisbon, Portugal for six weeks starting next month. Am I allowed, and what do I need to do?"

1. `lookup_employee_profile(E1004)` → location, tenure, role, remote_status
2. `search_policy_documents("working remotely from another country temporary", category=remote_work)`
3. `search_policy_documents("international travel data security laptop VPN", category=security)`
4. `check_policy_compliance(E1004, remote_work, {country:"PT", duration_days:42})` → rule results (max 30 days abroad without HR/tax review → **fails**, so approval is needed)
5. `get_policy_section(POL-RMT-003, "International Remote Work")`
6. `draft_hr_email(E1004, manager, …)`, offered, and only if the user asks

Output: a "Policy says" section with citations (remote work, security, tax/location), the result (allowed with conditions or needs an exception), numbered next steps, and a link to the draft.

**B — PTO request guidance** (persona E1007)
> "Can I take next Wednesday through Friday off? If so, let my manager know."

1. `lookup_employee_profile(E1007)` → manager
2. `check_pto_balance(E1007)` → available days compared with 3 requested
3. `search_policy_documents("PTO request notice manager approval")` (+ holidays)
4. `check_policy_compliance(E1007, pto, {days:3, start:"…"})` → notice period and balance check
5. `draft_hr_email(E1007, manager, …)` → draft shown
6. `create_mock_hr_ticket(..., confirm=false)` → **preview plus Confirm button**. After the user clicks Confirm: `create_mock_hr_ticket(confirm=true, token)` → `HR-xxxx (mock)`

---

## 6. Non-goals
- Real authentication or authorization, real HRIS integration, real email or ticket sending.
- Multi-tenant support, fine-tuning, long-term conversation memory (session memory only, in-process).

## 7. Acceptance criteria (definition of done)
- All `MUST` items are implemented, and each maps to a test, eval item or doc section (traceability table in design doc).
- CI is green on `main`. Deploy happens only after tests pass. The deployed `/health` reports MCP `connected: true` with 8 tools.
- Both demo tasks complete end-to-end on the deployed URL with a visible trace and citations.
- Eval targets: groundedness ≥ 0.85, citation recall ≥ 0.8, tool-selection accuracy ≥ 0.85, action-safety 100%, out-of-scope refusal 100%, warm p95 < 15 s.
- All submission files are present, the repo is shared with `quantic-grader`, and the video is 7–10 min.
