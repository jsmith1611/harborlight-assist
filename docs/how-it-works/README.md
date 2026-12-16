# How it works

Plain-English explanations of each part of Harborlight Assist, written as each part is built.
Each page covers what the part does, why it's designed that way, where the code is, how it's tested,
and how to show it in the demo. Together they feed `design-and-evaluation.md` and the demo script.

| Step | Page | Code |
|---|---|---|
| 1 | [Parsing: three file formats, one shape](01-parsing.md) | `rag/parsers.py`, `rag/models.py` |
| 2 | [Chunking: sections into retrieval-sized pieces](02-chunking.md) | `rag/chunker.py`, `rag/tokens.py` |
| 3 | [Embedding and the vector index](03-embedding-and-index.md) | `rag/embedder.py`, `rag/index.py`, `rag/ingest.py` |
| 4 | [Retrieval: from a question to cited policy text](04-retrieval.md) | `rag/retriever.py` |
| 5 | [The MCP server: HR tools the agent discovers and calls](05-mcp-server.md) | `mcp_server/` |
| 6 | [The compliance rule engine: policy checks computed in code](06-compliance-rules.md) | `mcp_server/compliance.py`, `mcp_server/business_days.py` |
| 7 | [The MCP client: how the app connects to its tools and recovers](07-mcp-client.md) | `agent/mcp_client.py` |
| 8 | [The agent loop: the LLM decides, the tools do, the code enforces](08-agent-loop.md) | `agent/loop.py`, `agent/llm.py`, `agent/tools.py`, `agent/trace.py` |
| 9 | [The system prompt: how the agent is told to work, and what code checks](09-system-prompt.md) | `agent/prompts.py`, `agent/loop.py` |
| 10 | [Guardrails: rules checked in code](10-guardrails.md) | `agent/guardrails.py`, `agent/loop.py` |
| 11 | [The pre-check: refuse, ask, escalate, or go ahead](11-precheck.md) | `agent/precheck.py` |
| 12 | [The confirmation flow: only a person's click creates a ticket](12-confirmation-flow.md) | `agent/actions.py` |
| 13 | [When things fail, and the trace log](13-failures-and-trace-log.md) | `agent/loop.py`, `agent/tracelog.py` |
| 14 | [The web API: what the page and the grader call](14-web-api.md) | `app/main.py`, `app/sessions.py`, `app/citations.py` |
| 15 | [The chat page](15-chat-page.md) | `app/static/`, `scripts/check_contrast.py` |
| 16 | [Continuous integration](16-ci.md) | `.github/workflows/ci.yml` |
| 17 | [Deploying to Render](17-deploy.md) | `render.yaml` |
| 18 | [Evaluation](18-evaluation.md) | `evaluation/`, `scripts/latency_bench.py` |

Background facts about the fictional company are in [`../FACT_SHEET.md`](../FACT_SHEET.md).
