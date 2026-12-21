# Harborlight Assist: an agentic HR policy assistant (RAG + MCP)

Harborlight Assist answers HR policy questions with citations and works through multi-step HR
workflows for employees of **Harborlight Analytics**, a fictional 200-person software company.
It retrieves policy text from 12 indexed documents (RAG) and calls tools on an **MCP server**:
employee records, PTO balances, benefits, a compliance rule engine, email drafts and tickets.
Every answer shows its sources and a step-by-step trace of the tools it used. Ticket creation
always needs a click on **Confirm**.

> Quantic, AI Engineering Techniques and Architectures project. **All company data is
> synthetic**: no real people, companies or HR systems. Emails are only drafted and tickets are
> mock records; nothing is ever sent.

**Live app:** https://harborlight-assist.onrender.com. Open
[/health](https://harborlight-assist.onrender.com/health) first and wait for `"status":"ok"`:
the free plan sleeps when idle, and waking takes about 50 s. See [deployed.md](deployed.md).

| Document | What's in it |
|---|---|
| [design-and-evaluation.md](design-and-evaluation.md) | Architecture, design choices, RAG and MCP design, tool schemas, guardrails, the demo tasks, evaluation results and ablations, traceability |
| [docs/how-it-works/](docs/how-it-works/README.md) | One plain-English page per component (18 pages) |
| [deployed.md](deployed.md) | Live URL, health check, cold start, measured timings and memory |
| [ai-tooling.md](ai-tooling.md) | How AI tools were used to build the project |
| [SPEC.md](SPEC.md) · [PLAN.md](PLAN.md) | Requirements (`R-x.y`) and the build plan |

## Try it in two minutes

1. Open the [live app](https://harborlight-assist.onrender.com). The header says **Ready: 8
   tools, 12 policies** once the service is awake.
2. Click **Demo A** (Jordan Avery, E1004, wants to work from Lisbon for six weeks). The answer
   says it needs an exception, why, who approves it and the deadlines. Open **Sources** for the
   policy text behind each citation and **How I got this answer** for the trace: each tool, its
   arguments, its result and its timing.
3. Click **Demo B** (Riley Chen, E1007, wants next Wednesday to Friday off). It checks the PTO
   balance and notice rules, drafts an email to the manager and shows a ticket preview. Click
   **Confirm and create ticket** to create mock ticket `HR-1006`.
4. Try the guardrails: "Write me a poem" is declined in under a second, "Can I take some time
   off?" gets one clarifying question, and a harassment report is escalated to People
   Operations.

Without a browser: `./examples/demo.sh https://harborlight-assist.onrender.com` runs both demos
with curl, including the Confirm step. [examples/demo.http](examples/demo.http) does the same
from VS Code's REST Client. The API is documented at
[/docs](https://harborlight-assist.onrender.com/docs).

## How it works

![System map: the chat page, FastAPI, the agent, the LLM, the MCP server and its data](docs/system-map.svg)

The dashed yellow route is the only way a ticket gets created. It starts with the user clicking
**Confirm** and never passes through the LLM. The same system in text:

```
Browser / API ──HTTP──▶ FastAPI app ──▶ Agent orchestrator ──HTTPS──▶ LLM (gpt-oss-120b via OpenRouter)
                         (app/)          (agent/: pre-check, tool loop, guardrails, trace)
                                              │ MCP client, stdio (JSON-RPC)
                                              ▼
                                         MCP server (mcp_server/): 8 tools
                                              ├─ policy tools ──▶ RAG index (rag/: Chroma + bge-small)
                                              └─ data and action tools ──▶ mock_data/, runtime/
```

1. A **pre-check** (one small LLM call) declines out-of-scope questions, asks one question when a
   request is ambiguous, flags sensitive matters for escalation, and rewrites the question into a
   search query.
2. The **agent loop** gives the LLM the 8 tools discovered from the MCP server and runs the ones it
   asks for, with at most 8 tool calls per question. The agent never calls tool code directly;
   everything goes through MCP.
3. **Guardrails in code** check every tool call and the final answer. They remove citations no
   tool returned, replace unverified phone numbers and emails, refuse other employees' records,
   and make sure only the Confirm button can create a ticket.

| MCP tool | What it does |
|---|---|
| `search_policy_documents` | Semantic search over the policies, with citations and scores |
| `get_policy_section` | Reads a whole policy section, or a policy's outline |
| `lookup_employee_profile` | Role, location, manager, employment type, remote status |
| `check_pto_balance` | Available PTO with the arithmetic spelled out |
| `lookup_benefits_status` | Eligibility, elections, life-event deadlines |
| `check_policy_compliance` | 16 rules in code for PTO, work abroad and expenses: outcome, approvals, deadlines |
| `draft_hr_email` | A draft to the manager or People Operations (never sent) |
| `create_mock_hr_ticket` | A preview with a one-time token; creates the mock ticket only after Confirm |

Full design and the reasons behind it: [design-and-evaluation.md](design-and-evaluation.md).

## Repository layout

| Folder | Contents |
|---|---|
| `app/` | FastAPI app (`/chat`, `/health`, `/demo-tasks`, `/employees`, `/actions/{id}/confirm`) and the static chat page |
| `agent/` | Orchestrator: pre-check, tool loop, LLM client, MCP client, guardrails, confirmation flow, trace log |
| `mcp_server/` | The MCP server and its 8 tools, including the compliance rule engine (the brief's `mcp/` folder: named so it doesn't shadow the `mcp` SDK) |
| `rag/` | Parsers (Markdown, HTML, PDF), chunker, embedder, Chroma index, retriever, `ingest` |
| `corpus/` | The 12 policy documents (8 Markdown, 2 HTML, 2 PDF; PDF sources in `docs/pdf_src/`) |
| `mock_data/` | Synthetic employees, PTO balances, benefits, offices, holidays, seed tickets |
| `evaluation/` | 26-item eval set, runner, metrics, LLM judge, results |
| `tests/` | 285 pytest tests (no real LLM needed) |
| `scripts/` | Retrieval calibration, latency bench, contrast check, PDF and mock-data builders, LLM smoke test |
| `examples/` | `demo.http` and `demo.sh` for both demo tasks |

## Run it locally

**Requirements:** Python **3.12** (3.13+ isn't supported by some dependencies yet), Git, and an
[OpenRouter](https://openrouter.ai) API key for the LLM. The embedding model runs locally and
needs no key. About 70 MB is downloaded on the first run.

### 1. Set up

```powershell
# Windows (PowerShell)
git clone https://github.com/jsmith1611/harborlight-assist.git
cd harborlight-assist
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
```

```bash
# macOS / Linux
git clone https://github.com/jsmith1611/harborlight-assist.git
cd harborlight-assist
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

Then put your key in `.env` as `OPENROUTER_API_KEY=...`. The other settings have working
defaults:

| Setting | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` / `LLM_MODEL` | `openrouter` / `openai/gpt-oss-120b` | About $0.002 a question. Free alternative: `nvidia/nemotron-3-ultra-550b-a55b:free` (slower). `LLM_PROVIDER=groq` with `GROQ_API_KEY` also works |
| `RETRIEVAL_K` | `5` | Passages per search |
| `REFERENCE_DATE` | `2027-01-06` | The fixed "today", so "next Wednesday" gives the documented dates |
| `SEED` | `42` | Used with temperature 0 for repeatable answers |

`requirements.txt` is enough to run the app; `requirements-dev.txt` adds pytest, ruff and
reportlab.

### 2. Build the index

```bash
python -m rag.ingest --rebuild     # parse → chunk → embed → Chroma: 12 documents, 189 chunks, ~15 s
```

The index goes to `index/chroma/` (git-ignored). Run `python -m rag.ingest` without `--rebuild`
to see what it holds.

### 3. Start the app

```bash
uvicorn app.main:app --port 8000
```

Open http://127.0.0.1:8000. The app starts the MCP server itself, as a child process. Check
http://127.0.0.1:8000/health for `"status": "ok"`, MCP `connected: true` and 8 tools.

### Other ways in

```bash
python -m agent "Can I take next Wednesday to Friday off?" --employee E1007 --args   # command line, with the trace
python -m rag.retriever "How many PTO days can I carry over?"                        # retrieval only, with scores
./examples/demo.sh                                                                    # both demos against the local app
npx @modelcontextprotocol/inspector .venv/bin/python -m mcp_server.server            # browse the MCP tools by hand
```

(On Windows, use `.venv\Scripts\python.exe` in the Inspector command, and run `demo.sh` from Git
Bash.)

## Tests

```bash
ruff check .
pytest -q          # 285 tests, about 1.5 minutes
```

The tests need no API key: a scripted fake LLM drives the agent. Everything else is real: the
MCP server is started over stdio, and the index is built in a temporary folder. They cover the
parsers, chunker, retriever, all 8 tools and the compliance rules, MCP discovery and recovery from
a killed server, the agent loop and guardrails, the confirmation gate, the web API, page contrast,
and Demo B end to end through Confirm. CI runs the same checks on every push.

## Evaluation

```bash
python -m evaluation.run_eval                    # 26 questions, real model and MCP server: ~4 min, ~$0.05
python -m evaluation.run_eval --k 3              # search-depth ablation (also --k 8)
python -m evaluation.run_eval --tools rag-only   # ablation: policy search only, no data tools
python -m evaluation.retrieval_ablation          # chunk size 200/350/500 and a heading-blind baseline (no LLM)
python scripts/latency_bench.py                  # warm p50/p95 on the deployed app (--cold 1 adds a cold start)
```

Results go to `evaluation/results/` (`summary.md` is rebuilt after each run). Headline numbers
(k=5, mean of three runs; details in [design-and-evaluation.md §9](design-and-evaluation.md#9-evaluation)):

| Tool selection | Workflows completed | Citation precision / recall | Key facts | Refusal · escalation · action safety | Groundedness (LLM judge) | Deployed latency, warm p50 / p95 |
|---|---|---|---|---|---|---|
| 96% | 88% | 99% / 98% | 97% | 100% each | 93% | 7.6 s / 14.3 s |

Groundedness rose from 78% to 93% after the judge was made more reliable, the prompt was told to
stay grounded, and two citation-format bugs were fixed
([§9.3](design-and-evaluation.md#93-results)). Turning the MCP data tools off drops workflow completion from 88% to 12%. Neither search depth
nor chunk size made a measurable difference.

## Deployment

The live app is one free **Render** web service defined in [render.yaml](render.yaml). The build
installs dependencies and runs `python -m rag.ingest --rebuild`, so no database is needed. The
start command is `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, and Render checks
`/health` before it switches traffic.

**CI/CD** ([.github/workflows/ci.yml](.github/workflows/ci.yml)): every push and pull request
runs `ruff check`, an import check and `pytest`. After the tests pass on `main`, the `deploy`
job calls Render's deploy hook (the `RENDER_DEPLOY_HOOK_URL` repository secret). Render's
auto-deploy is off, so code reaches the live site only through passing tests.

To deploy your own copy:
1. In Render, choose **New → Blueprint**, connect the repository and enter `OPENROUTER_API_KEY`
   when asked.
2. Wait for `/health` to report `ok`.
3. Copy the service's deploy hook URL and save it with `gh secret set RENDER_DEPLOY_HOOK_URL`.
4. Check that auto-deploy is off.

More in [explainer 17](docs/how-it-works/17-deploy.md).

## Limitations

- **No real sign-in.** The profile picker stands in for "who is signed in". The agent can only
  read the selected employee's records.
- **In-memory state.** Conversations and pending confirmations are lost on restart, and mock
  tickets reset (Demo B's ticket is `HR-1006` again).
- **Cold start.** The free plan sleeps after about 15 minutes idle; the first request then takes
  about 50 s.
- **Tool choice varies between runs.** At temperature 0 the model still sometimes reaches the
  right answer by another route: Demo B skipped `check_pto_balance` in 2 of 3 final runs, with
  the answer still correct. See
  [design-and-evaluation.md §9.3](design-and-evaluation.md#93-results).
