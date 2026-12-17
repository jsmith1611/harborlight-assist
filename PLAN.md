# PLAN — Agentic HR Policy Assistant

The build is split into phases with a checklist for each. Requirement IDs refer to [SPEC.md](SPEC.md).
Each phase ends with something that runs and has been committed. Work goes on `feature/*` branches,
and each phase is merged into `main` through a PR.

Estimated effort: ~25–35 focused hours with AI coding assistance.

**Due: Sunday 10 January 2027.** Work started Monday 14 December 2026. The target dates below leave
Sat 9 – Sun 10 Jan as buffer.

---

## Target repo layout

```
.
├── app/                    # FastAPI web app: main.py, routes, static/ (chat UI)
├── agent/                  # orchestrator, prompts, guardrails, trace, mcp_client.py, llm.py
├── mcp_server/             # MCPServer (ex-FastMCP) + tools ("mcp/ or equivalent")
├── rag/                    # parsers, chunker, embedder, index (Chroma), retriever, ingest CLI
├── corpus/                 # 12 policy docs (.md / .html / .pdf), indexed
├── docs/                   # FACT_SHEET.md (source of truth, not indexed)
├── mock_data/              # synthetic employees, PTO, benefits, offices, holidays, tickets
├── evaluation/             # eval_set.jsonl, run_eval.py, judge prompt, results/
├── tests/                  # pytest: unit, MCP, app startup, agent (fake LLM)
├── examples/               # demo_task_a.http, demo_task_b.http, curl scripts
├── scripts/                # build_pdfs.py, latency_bench.py
├── .github/workflows/ci.yml
├── render.yaml
├── requirements.txt / requirements-dev.txt
├── .env.example
├── README.md  design-and-evaluation.md  ai-tooling.md  deployed.md
└── SPEC.md  PLAN.md
```

---

## Phase 0 — Setup (½ day) · R-1
- [x] Write the spec and plan, initialize the git repo, create the private GitHub repo
- [x] Install **Python 3.12** (the only interpreter on this machine is 3.14, which some wheels don't support yet): `winget install Python.Python.3.12`
- [x] `py -3.12 -m venv .venv`, add `requirements.txt` (fastapi, uvicorn, mcp, openai, chromadb, fastembed, pypdf, beautifulsoup4, markdown-it-py, pydantic, python-dotenv, httpx) and `requirements-dev.txt` (pytest, pytest-asyncio, ruff, reportlab)
- [x] `.env.example`, `.gitignore`, `pyproject.toml` (ruff + pytest config)
- [ ] `Makefile`/`scripts/` shortcuts (moved to when `ingest`/`run`/`eval` exist)
- [x] Get a free **Groq** API key (fallback: OpenRouter free models). Check that tool calling works with a 10-line script
- [x] Start `ai-tooling.md` notes (keep adding to it in every phase)

## Phase 1 — Corpus & mock data (1 day) · R-2.1–2.3, §4
- [x] Choose the company facts first in a "fact sheet" (`docs/FACT_SHEET.md`) (PTO accrual tiers, notice periods, remote-abroad limit of 30 days, expense caps, etc.) so all 12 docs stay consistent and the gold answers can be checked
- [x] Write 12 policy docs (~1,500–2,000 words each) with `doc_id` front-matter and cross-references. At least 2 HTML and at least 2 PDF (`scripts/build_pdfs.py` with reportlab from markdown)
- [x] Write the mock data files with deliberate edge-case personas (contractor, low PTO, probation, non-approved country)
- [x] Review: no real people or companies, every file marked synthetic (checked 2026-12-14: markers in every file, only `harborlight.example` addresses and a 555 number, web search found no real "Harborlight Analytics")

## Phase 2 — RAG pipeline (1–1.5 days) · R-2.4–2.8, R-3.1–3.4
- [x] Parsers: `md`, `html` (BeautifulSoup), `pdf` (pypdf) → `Document{doc_id, title, sections[]}`
- [x] Heading-aware chunker with a token window and overlap. Deterministic chunk IDs
- [x] fastembed embedder + Chroma persistent index. `python -m rag.ingest --rebuild` prints doc and chunk counts
- [x] Retriever: top-k, category and doc_id filters, score threshold (0.60, calibrated by `scripts/calibrate_retrieval.py`). Query rewrite moves to Phase 4: it needs the LLM and the employee's context
- [x] Unit tests: parsers, chunker determinism, retrieval sanity (a "PTO carryover" query returns POL-PTO-001 in the top 3)

## Phase 3 — MCP server (1 day) · R-5
- [x] `MCPServer` (mcp 2.x) in `mcp_server/server.py` with the 8 tools, pydantic input models and structured errors
- [x] `check_policy_compliance` rule engine: each rule links to a doc_id and section (16 rules, both demo outcomes match the fact sheet)
- [x] Confirmation-token flow for `create_mock_hr_ticket`. Writes only to `runtime/` (single-use, 10-minute tokens bound to the previewed fields)
- [ ] Test with **MCP Inspector** (`npx @modelcontextprotocol/inspector`) and save screenshots for the docs
- [x] pytest: stdio discovery lists 8 tools, a tool call on E1001, error cases (unknown employee, missing confirm)

## Phase 4 — Agent orchestrator (1.5–2 days) · R-3.5, R-4
- [x] `mcp_client.py`: a long-lived stdio `mcp.Client` started in the FastAPI lifespan, plus a reconnect supervisor (on `MCPError` "Connection closed", -32000) and a health check via `list_tools(cache_mode="bypass")` (protocol 2026-07-28 removed `ping`). Proven in `scripts/spikes/mcp_stdio/`. Done as `agent/mcp_client.py` (supervisor task; wiring into the lifespan comes with `app/main.py`)
- [x] Convert MCP `list_tools` schemas → OpenAI tool schemas (discovered at runtime, not hard-coded)
- [x] Tool-calling loop: max 8 steps, temperature 0, per-tool timeout, retry once
- [x] **Decision (14 Dec): OpenRouter for every LLM call.** Groq's free tier (8,000 tokens/min, 100 requests/day, measured) allows about 25 questions a day; the eval needs well over 100. OpenRouter free models allow 20 requests/min and, after a one-time $10 credit purchase, 1,000 requests/day, so each call stays free. The brief allows OpenRouter and free providers. Groq stays available through `LLM_PROVIDER=groq`. Explain the $10 in `design-and-evaluation.md`
- [x] Pick the free model (14 Dec): **Nemotron 3 Ultra** (`nvidia/nemotron-3-ultra-550b-a55b:free`). GLM 5.3 and Gemma 4 31B were refused with "rate-limited upstream, shared pool" (their hosts were overloaded for all free users). Nemotron got Demo A and B right, with citations, in 23–25 s (Groq gpt-oss-120b: 5.5 s). Retest GLM 5.3 as the second choice. Watch latency: it goes into the eval's p50/p95
- [x] **Model switch (14 Dec): `openai/gpt-oss-120b` (paid) on OpenRouter.** Demo B in 10.7 s against 43–58 s on Nemotron, for $0.0014 a question (measured). Whole project estimated under $1; the key's credit limit is $3 so a mistake can't cost more. Nemotron stays the free fallback (one line in `.env`). gpt-oss writes citations in 【】 brackets and once cited a tool instead of a section: the citation post-check must handle both
- [x] System prompt (`agent/prompts.py`, explainer 09) plus a retrieve-before-answering check in the loop: grounding rules, citation format, "Policy says / Recommended next steps" layout, how to handle sensitive topics, injection hygiene
- [x] Guardrails in code (`agent/guardrails.py`, explainer 10): own-employee-ID check, citation post-check (format repair, unsupported citations removed and counted), confirmation gate (done in step 2)
- [x] Pre-check (`agent/precheck.py`, explainer 11): one tool-less LLM call → out of scope (refused in code), ambiguous (one question, no tools), sensitive (escalation, wins over the rest), plus the query rewrite. Contact-details check added to the guardrails after a made-up Ethics Line number
- [x] Query rewrite (R-3.2), done in the pre-check: turn the user's question into a standalone search query using the conversation and employee context, before calling the retriever (moved from Phase 2). Off-topic detection lives in the pre-check: the retriever's 0.60 threshold is only a noise floor
- [x] Confirmation flow (`agent/actions.py`, explainer 12): pending actions keyed by a random action_id, single use, own employee, 600 s; only the Confirm path sends confirm=true (stricter than R-4.5: a chat "yes" makes a new preview). CLI asks y/N. Plus: requested-actions check (model wrote email and ticket itself) and weekday computed in compliance deadlines
- [ ] Pin one OpenRouter host (`provider.order`, no fallbacks) if run-to-run variation hurts the demo or the eval: hosts don't all honour the seed
- [x] Trace recorder → response `trace[]` and JSON-lines log (`agent/tracelog.py`, explainer 13; tokens never logged)
- [x] Tests with a scripted fake LLM: workflow B sequence (real server, through Confirm), MCP down (never connected; killed mid-question), unknown and missing employee ID, empty search, ambiguous request (`tests/test_failures.py`, `tests/test_precheck.py`). Workflow A runs live; its scripted test comes with the eval's gold sequences

## Phase 5 — Web app & UI (1 day) · R-6
- [x] `/chat`, `/health`, `/demo-tasks`, `/employees`, `/actions/{id}/confirm|cancel`, sessions, citations with snippets (`app/`, explainer 14). Calendar added to the system prompt after a live weekday mistake
- [x] Static UI (vanilla HTML/JS, no build step): `app/static/`, explainer 15
- [x] UI: persona dropdown, Demo A and Demo B buttons, message list, citations with snippets, collapsible trace (tool, args, output, duration), Confirm/Cancel for pending actions
- [x] Contrast check by calculation (AA, 20 pairs, light and dark; `scripts/check_contrast.py`, also a test) and keyboard navigation (checked in Chrome)
- [x] `examples/demo.http` and `examples/demo.sh` for both demo tasks (run live)
- [x] App startup test (`/health` returns 200, MCP connected, 8 tools, index stats) and Demo B over HTTP through Confirm (`tests/test_app.py`)

## Phase 6 — CI/CD & deployment (½–1 day) · R-7, R-8
- [x] `.github/workflows/ci.yml` (explainer 16): lint → import check → pytest (includes MCP tests) → `deploy` job (`needs: test`, only on main) → curl `RENDER_DEPLOY_HOOK_URL`
- [x] `render.yaml` (explainer 17; model cache kept in the project folder): build = `pip install -r requirements.txt && python -m rag.ingest --rebuild`, start = `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check path `/health`, autoDeploy off
- [x] Create the Render service, set env vars and secrets, add the deploy hook to GitHub secrets
- [x] Check memory stays under 512 MB (450 MB peak, reported by `/health`). Time the cold start and write it down in `deployed.md`

## Phase 7 — Evaluation (1–1.5 days) · R-9
- [x] Write the 26-item `eval_set.jsonl` (gold checked against the policy text, the real tools and the retriever; `tests/test_eval_set.py`) with gold answers, gold doc_ids, expected tools and expected behavior
- [x] `run_eval.py` (in-process with the real MCP server, so the judge sees full tool outputs and ablations can change k and tools; deployed latency via the bench): runs against local or deployed `/chat`, collects traces, computes metrics, LLM-as-judge for groundedness (fixed prompt, temp 0, seed)
- [x] Hand spot-check of about 5 items (`evaluation/hand_check.md`: agreed 3 of 5; judge too strict on the other 2). Record where the judge and the human disagree
- [x] Ablations: k = 3/5/8, chunk size 200/350/500 (600 exceeds the 512-token model limit) plus a heading-blind fixed-window baseline, tools on vs off (RAG-only). Chunk size compared on retrieval alone (`evaluation/retrieval_ablation.py`): no measurable difference between sizes; the baseline ranks worse (MRR 0.87 vs 1.00)
- [x] `scripts/latency_bench.py`: 15 queries, warm p50/p95 (7.6 s / 14.3 s on the final version; 8.4 s / 14.2 s before the groundedness work), plus cold runs after the service has been idle >15 min (47.3 s and 52.2 s to wake). Results in `evaluation/latency/latency.md`
- [x] Results table → `evaluation/results/summary.md`. Fix the worst failures and run again (record before and after). Explained in explainer 18

## Phase 8 — Docs & submission prep (1 day) · R-10
- [x] `README.md`: intro, architecture summary, setup, local run, deploy, eval, deployed URL
- [x] `design-and-evaluation.md`: all sections from R-10.2 plus a traceability table (requirement → code, test, eval)
- [x] `ai-tooling.md`: tools used (Claude Code, etc.), workflow, what worked and what didn't, how output was checked
- [x] `deployed.md`: URL, `/health` URL, cold-start notes
- [x] Share the repo with **`quantic-grader`** (`gh api -X PUT repos/jsmith1611/<repo>/collaborators/quantic-grader`)

## Phase 9 — Demo video (½ day) · R-10.5
Script (~9 min):
1. (0:00) Intro on camera and show government ID
2. (0:45) Architecture diagram: web → orchestrator → MCP client → stdio → MCP server → RAG and mock data. LLM provider
3. (2:00) Wake the deployed app: `/health` shows MCP connected and 8 tools. Mention cold start
4. (2:45) **Demo A** (remote work, Lisbon): go through each trace step: tool name, args, output, citations, final answer
5. (5:00) **Demo B** (PTO): balance check, compliance, draft, ticket preview → Confirm → mock ticket ID
6. (7:00) Quick guardrail examples: out-of-scope refusal and an ambiguous question that gets a clarifying question
7. (7:45) CI/CD run in GitHub Actions (tests → deploy gate)
8. (8:30) Eval results table and ablation findings. Wrap-up
- [ ] Do a dry run the day before. Warm up the service right before recording

---

## Milestones
| # | Milestone | Target | Done when |
|---|---|---|---|
| M1 | Data ready | Fri 18 Dec | Corpus and mock data committed, fact sheet consistent |
| M2 | RAG works locally | Mon 21 Dec | `ingest` + retrieval tests pass |
| M3 | MCP works | Wed 23 Dec | Inspector shows 8 tools, MCP tests pass |
| M4 | Agent end-to-end locally | Wed 30 Dec | Demo A and B succeed in the UI |
| M5 | Deployed | Sat 2 Jan | Render URL live, CI gated deploy green |
| M6 | Evaluated | Tue 5 Jan | Results and ablations in docs |
| M7 | Submitted | Fri 8 Jan (docs Thu 7, video Fri 8) | Docs complete, grader added, video uploaded |

## Risks & mitigations
| Risk | Mitigation |
|---|---|
| Render 512 MB RAM limit | fastembed (ONNX) rather than torch, small model, one worker. Fallback: FAISS in place of Chroma |
| Free-tier LLM rate limits during eval | OpenRouter with the one-time $10 credit (1,000 requests/day), throttle to under 20 requests/min, cache judge results |
| A free OpenRouter model is withdrawn | The model is one env var (`LLM_MODEL`); keep a tested second choice |
| LLM skips tools or makes up citations | Strict system prompt, citation post-check, tool-required intents, fake-LLM tests for the control flow |
| stdio subprocess dies on host | Supervisor that reconnects, `/health` shows degraded, graceful fallback message |
| Cold start during demo/grading | Warm-up step in the demo and documented in deployed.md. Optional external uptime ping |
| Project folder is under `AppData\Local\Temp` | Push often. Move the working copy somewhere durable (e.g. `~/Projects`) |
