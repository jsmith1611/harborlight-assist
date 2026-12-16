# Latency of the deployed app

Measured 2026-12-15 against https://harborlight-assist.onrender.com (version `7210b8c`) by `scripts/latency_bench.py`. Generated; do not edit by hand.

**Total** is what the user waits for, measured by the client (includes the network). **Server** is the app's own `latency_ms` for the agent.

## Warm (15 questions, one at a time)

| | p50 | p95 | max |
|---|---|---|---|
| Total | 8.4 s | 14.2 s | 14.2 s |
| Server | 8.1 s | 14.1 s | 14.1 s |

| Item | Total | Server | Tool calls |
|---|---|---|---|
| S01 | 8.4 s | 8.1 s | 1 |
| S02 | 3.2 s | 3.1 s | 1 |
| S04 | 3.8 s | 3.6 s | 1 |
| S06 | 12.0 s | 11.9 s | 1 |
| M01 | 6.2 s | 6.1 s | 1 |
| M03 | 4.3 s | 4.3 s | 2 |
| W1A | 10.7 s | 10.6 s | 4 |
| W1B | 14.1 s | 14.0 s | 4 |
| W2A | 14.2 s | 14.1 s | 5 |
| W2B | 9.5 s | 9.3 s | 3 |
| W3A | 5.5 s | 5.4 s | 3 |
| W4A | 10.7 s | 10.3 s | 5 |
| W4B | 9.1 s | 9.0 s | 4 |
| A03 | 5.9 s | 5.8 s | 3 |
| O02 | 0.8 s | 0.7 s | 0 |

## Cold (after the free plan put the service to sleep)

| Idle before | First /health | Second /health | First question | Same again |
|---|---|---|---|---|
| 20 min | 47.3 s | 0.1 s | 9.9 s | 4.6 s |

The cold question is S02. The first one after waking also loads the embedding model, so it is slower than the same question a moment later.
