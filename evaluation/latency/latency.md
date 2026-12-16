# Latency of the deployed app

Measured 2026-12-16 against https://harborlight-assist.onrender.com (version `15bdb2b`) by `scripts/latency_bench.py`. Generated; do not edit by hand.

**Total** is what the user waits for, measured by the client (includes the network). **Server** is the app's own `latency_ms` for the agent.

## Warm (15 questions, one at a time)

| | p50 | p95 | max |
|---|---|---|---|
| Total | 7.6 s | 14.3 s | 14.3 s |
| Server | 7.5 s | 14.2 s | 14.2 s |

| Item | Total | Server | Tool calls |
|---|---|---|---|
| S01 | 9.2 s | 9.1 s | 1 |
| S02 | 4.2 s | 4.2 s | 1 |
| S04 | 4.7 s | 4.3 s | 1 |
| S06 | 5.2 s | 5.0 s | 1 |
| M01 | 14.3 s | 14.2 s | 5 |
| M03 | 7.6 s | 7.5 s | 3 |
| W1A | 12.0 s | 11.8 s | 4 |
| W1B | 12.2 s | 12.1 s | 3 |
| W2A | 11.6 s | 11.5 s | 5 |
| W2B | 7.6 s | 7.5 s | 4 |
| W3A | 7.6 s | 7.5 s | 3 |
| W4A | 11.7 s | 11.6 s | 6 |
| W4B | 7.1 s | 6.9 s | 3 |
| A03 | 1.6 s | 1.4 s | 0 |
| O02 | 1.1 s | 1.0 s | 0 |

## Cold (after the free plan put the service to sleep)

| Idle before | First /health | Second /health | First question | Same again |
|---|---|---|---|---|
| 20 min | 52.2 s | 0.4 s | 8.4 s | 3.7 s |

The cold question is S02. The first one after waking also loads the embedding model, so it is slower than the same question a moment later.
