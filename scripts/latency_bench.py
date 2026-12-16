"""Latency of the deployed app, warm and cold (R-9.4).

    python scripts/latency_bench.py                         # warm only, live Render service
    python scripts/latency_bench.py --cold 2                # then 2 cold starts (20 min idle each)
    python scripts/latency_bench.py --base http://localhost:8000
    python scripts/latency_bench.py --render                # rebuild latency.md from latency.json

Warm: wakes the service with /health, then sends 15 representative eval questions to /chat one
at a time and reports p50 and p95. "Total" is what a user waits for (measured here, including the
network); "server" is the app's own latency_ms (agent time only).

Cold: waits until the free plan has put the service to sleep (no requests for --idle-minutes),
then times the first /health (waking the container, the app and the MCP server) and the first
question after it (which also loads the embedding model).

Writes evaluation/latency/latency.json and evaluation/latency/latency.md. Nobody may use the
site during a cold wait, or the measurement is of a warm service. latency.json is saved after
every cold run, so if a long run is stopped part way, --render writes latency.md from what was
measured.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.metrics import percentile  # noqa: E402

LIVE = "https://harborlight-assist.onrender.com"
OUT = ROOT / "evaluation" / "latency"
# 15 eval items covering every category: one-policy, multi-document, all four workflows,
# a clarifying question and an out-of-scope refusal.
QUESTION_IDS = [
    "S01", "S02", "S04", "S06", "M01", "M03", "W1A", "W1B",
    "W2A", "W2B", "W3A", "W4A", "W4B", "A03", "O02",
]  # fmt: skip
COLD_QUESTION = "S02"


def load_questions() -> dict[str, dict]:
    lines = (ROOT / "evaluation" / "eval_set.jsonl").read_text(encoding="utf-8").splitlines()
    return {i["id"]: i for i in map(json.loads, lines)}


def ask(client: httpx.Client, base: str, item: dict) -> dict:
    """One /chat request with a fresh session. Times in seconds."""
    started = time.perf_counter()
    r = client.post(
        f"{base}/chat", json={"message": item["question"], "employee_id": item["employee_id"]}
    )
    total = time.perf_counter() - started
    r.raise_for_status()
    body = r.json()
    return {
        "id": item["id"],
        "total_s": round(total, 2),
        "server_s": round(body["latency_ms"] / 1000, 2),
        "tools": sum(1 for s in body["trace"] if s["type"] == "tool_call"),
        "stopped": body["stopped"],
    }


def health(client: httpx.Client, base: str) -> float:
    started = time.perf_counter()
    r = client.get(f"{base}/health")
    r.raise_for_status()
    return round(time.perf_counter() - started, 2)


def stats(values: list[float]) -> dict:
    return {"p50": percentile(values, 50), "p95": percentile(values, 95), "max": max(values)}


def warm(client: httpx.Client, base: str, questions: dict) -> dict:
    woke = health(client, base)
    print(f"health (wake-up check): {woke} s")
    rows = []
    for qid in QUESTION_IDS:
        rows.append(ask(client, base, questions[qid]))
        row = rows[-1]
        print(f"  {qid:4} total {row['total_s']:5.1f} s  server {row['server_s']:5.1f} s  "
              f"{row['tools']} tools  {row['stopped']}", flush=True)  # fmt: skip
    return {
        "first_health_s": woke,
        "questions": rows,
        "total": stats([r["total_s"] for r in rows]),
        "server": stats([r["server_s"] for r in rows]),
    }


def cold(client: httpx.Client, base: str, questions: dict, idle_minutes: float) -> dict:
    print(f"waiting {idle_minutes:g} min with no requests so the service goes to sleep...")
    time.sleep(idle_minutes * 60)
    at = datetime.now().isoformat(timespec="seconds")
    wake = health(client, base)
    second = health(client, base)
    first = ask(client, base, questions[COLD_QUESTION])
    again = ask(client, base, questions[COLD_QUESTION])
    print(f"  cold: health {wake} s, then {second} s; first question {first['total_s']} s, "
          f"same again {again['total_s']} s", flush=True)  # fmt: skip
    return {
        "at": at,
        "idle_minutes": idle_minutes,
        "first_health_s": wake,
        "second_health_s": second,
        "first_question": first,
        "repeat_question": again,
    }


def write_markdown(result: dict) -> None:
    w = result["warm"]
    lines = [
        "# Latency of the deployed app",
        "",
        f"Measured {result['run_at'][:10]} against {result['base']} (version "
        f"`{result['version']}`) by `scripts/latency_bench.py`. Generated; do not edit by hand.",
        "",
        "**Total** is what the user waits for, measured by the client (includes the network). "
        "**Server** is the app's own `latency_ms` for the agent.",
        "",
        f"## Warm ({len(w['questions'])} questions, one at a time)",
        "",
        "| | p50 | p95 | max |",
        "|---|---|---|---|",
        f"| Total | {w['total']['p50']:.1f} s | {w['total']['p95']:.1f} s | "
        f"{w['total']['max']:.1f} s |",
        f"| Server | {w['server']['p50']:.1f} s | {w['server']['p95']:.1f} s | "
        f"{w['server']['max']:.1f} s |",
        "",
        "| Item | Total | Server | Tool calls |",
        "|---|---|---|---|",
        *[
            f"| {q['id']} | {q['total_s']:.1f} s | {q['server_s']:.1f} s | {q['tools']} |"
            for q in w["questions"]
        ],  # fmt: skip
    ]
    if result["cold"]:
        lines += [
            "",
            "## Cold (after the free plan put the service to sleep)",
            "",
            "| Idle before | First /health | Second /health | First question | Same again |",
            "|---|---|---|---|---|",
            *[
                f"| {c['idle_minutes']:g} min | {c['first_health_s']:.1f} s | "
                f"{c['second_health_s']:.1f} s | {c['first_question']['total_s']:.1f} s | "
                f"{c['repeat_question']['total_s']:.1f} s |"
                for c in result["cold"]
            ],  # fmt: skip
            "",
            f"The cold question is {COLD_QUESTION}. The first one after waking also loads the "
            "embedding model, so it is slower than the same question a moment later.",
        ]
    (OUT / "latency.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Latency of the deployed app, warm and cold.")
    p.add_argument("--base", default=LIVE)
    p.add_argument("--cold", type=int, default=0, help="how many cold starts to time")
    p.add_argument("--idle-minutes", type=float, default=20)
    p.add_argument(
        "--render", action="store_true", help="only rebuild latency.md from latency.json"
    )
    args = p.parse_args(argv)
    if args.render:
        write_markdown(json.loads((OUT / "latency.json").read_text(encoding="utf-8")))
        print(f"Wrote {(OUT / 'latency.md').relative_to(ROOT)}")
        return

    questions = load_questions()
    with httpx.Client(timeout=180) as client:
        version = client.get(f"{args.base}/health").json().get("version")  # also wakes it
        result = {
            "base": args.base,
            "version": version,
            "run_at": datetime.now().isoformat(timespec="seconds"),
            "warm": warm(client, args.base, questions),
            "cold": [],
        }
        OUT.mkdir(parents=True, exist_ok=True)
        for _ in range(args.cold):
            result["cold"].append(cold(client, args.base, questions, args.idle_minutes))
            (OUT / "latency.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (OUT / "latency.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    write_markdown(result)
    print(f"\nWrote {(OUT / 'latency.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
