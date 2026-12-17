# Deployed app

| | |
|---|---|
| **App** | https://harborlight-assist.onrender.com |
| **Health** | https://harborlight-assist.onrender.com/health |
| **API docs** | https://harborlight-assist.onrender.com/docs (every endpoint, with request and response shapes) |
| **Host** | Render, one free web service, built from [`render.yaml`](render.yaml) |
| **Deploys** | Only from CI: after the tests pass on `main`, the `deploy` job calls Render's deploy hook ([explainer 16](docs/how-it-works/16-ci.md), [explainer 17](docs/how-it-works/17-deploy.md)) |

All data is synthetic. Tickets and emails are mock: nothing is sent and no real HR system is
contacted. The mock data resets when the service restarts, so Demo B's ticket is HR-1006 again.

## Cold start: open /health first

The free plan stops the service after about 15 minutes without traffic. Measured on
15 December 2026, after 21 minutes idle:

| Request | Time |
|---|---|
| First `/health` (wakes the service: container start, app start, MCP server start) | **51.3 s** |
| Second `/health` | 0.2 s |
| First question (also loads the embedding model) | 8.5 s |
| Same question again | 4.4 s |

So before a demo, open the health link and wait for `"status":"ok"`, then open the app.

Two more cold starts, timed by `scripts/latency_bench.py` after 20 minutes idle, took 47.3 s
(15 December) and 52.2 s (16 December) to wake. Warm, the latest run of the same script measured
p50 7.6 s and p95 14.3 s over 15 questions: see
[`evaluation/latency/latency.md`](evaluation/latency/latency.md).

## Health check

`/health` reports the MCP connection and its 8 tools, the index (189 chunks from 12 documents),
the LLM configuration, the container's memory and the deployed commit (`version`).
`status` is `ok` only when all of them are in place; otherwise it is `degraded` and says what is
missing. A healthy response, shortened:

```json
{"status": "ok",
 "mcp": {"connected": true, "tools": ["check_policy_compliance", "check_pto_balance", "...8 in all"], "last_error": null},
 "index": {"chunks": 189, "docs": 12, "embed_model": "BAAI/bge-small-en-v1.5"},
 "llm": {"provider": "openrouter", "model": "openai/gpt-oss-120b", "configured": true},
 "memory": {"current_mb": 265, "peak_mb": 269, "limit_mb": 512},
 "version": "2194a00"}
```

## Which version is live

`version` is the first 7 characters of the commit Render built (`RENDER_GIT_COMMIT`). Compare it
with the latest merge on `main` (`git log -1 --format=%h origin/main`).

Render runs **one deploy at a time** and queues the rest, keeping the old version serving until
the new one passes its health check. A deploy usually takes about 2 minutes, but one took 16
minutes on 16 December, and the next merge waited behind it. So right after a merge, `/health`
can show the previous commit for a while. That is normal. A deploy that failed would show in
the service's **Events** tab in Render, and the old version would stay live.

## Check it yourself

```bash
curl https://harborlight-assist.onrender.com/health              # wake it first; wait for "status": "ok"
./examples/demo.sh https://harborlight-assist.onrender.com       # Demo A, Demo B and Confirm, with curl
python scripts/latency_bench.py                                  # warm p50/p95 over 15 questions
```

[`examples/demo.http`](examples/demo.http) does the same from VS Code's REST Client.

## Measured on the live service

Deployed version `e430065`, 15 December 2026. Times are end to end, from a client. After
these checks, the evaluation led to prompt fixes in the agent (see
[design-and-evaluation.md §9.3](design-and-evaluation.md#93-results)), so answers may now be
worded differently. The current warm latency, measured on `15bdb2b` with the final prompt, is
in [`evaluation/latency/latency.md`](evaluation/latency/latency.md): p50 7.6 s, p95 14.3 s.

| Check | Result |
|---|---|
| Demo A (E1004, Lisbon 1 Feb–14 Mar 2027) | needs an exception; 14.3 s and 18.0 s on two runs |
| Demo B (E1007, Wed 13–Fri 15 Jan 2027, email and ticket) | allowed, all 5 tools; 17.4 s, 14.1 s, 10.3 s, 8.8 s |
| Confirm on Demo B's preview | Mock ticket HR-1006 created |
| Other questions (warm) | 4.4–8.8 s |
| CI deploy hook, merge to live | 139 s from the hook call to the new version answering |

## Memory

The free plan allows 512 MB for the whole container. The free plan has no memory graph, so
`/health` reports the container's own figures ([`app/memory.py`](app/memory.py)).

| Point | Memory |
|---|---|
| Just after deploy (before any question) | 266 MB |
| After the two demos and two more Demo B runs | 449 MB (peak 450 MB) |
| After three more questions | 449 MB (peak 450 MB): stable |

The jump comes from loading the embedding model and Chroma's working set on the first search.
It then stays flat. The margin is about 60 MB. The figure is the container total Render checks,
which also counts some file cache the system can give back under pressure. If it ever ran out,
Render would restart the service; the first thing to try would be limiting ONNX Runtime's
threads in the embedder.
