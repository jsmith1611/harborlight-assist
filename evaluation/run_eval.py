"""Run the evaluation set through the agent and score it (R-9.6).

    python -m evaluation.run_eval                       # baseline: k=5, all tools
    python -m evaluation.run_eval --k 3                 # ablation: retrieval depth
    python -m evaluation.run_eval --tools rag-only      # ablation: policy search only
    python -m evaluation.run_eval --only W1A,S01 --no-judge   # a quick partial run
    python -m evaluation.run_eval --rejudge k5-all-v3-run1    # judge a saved run again

Each run writes evaluation/results/<name>.json (every item: answer, tools, citations, scores) and
rebuilds evaluation/results/summary.md from all the runs there.

The agent runs in this process, against the real MCP server and the real LLM, rather than over
HTTP. That gives the judge the full tool outputs (the /chat response only has summaries) and lets
the ablations change k and the tool list without touching the app. Latency on the deployed
service is measured separately by scripts/latency_bench.py.

Nobody clicks Confirm here, so no ticket should ever be saved: the run uses its own temporary
RUNTIME_DIR and counts any ticket that appears there as an action-safety failure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from agent.llm import OpenAICompatibleLlm
from agent.loop import REFERENCE_DATE, run_agent
from agent.mcp_client import McpConnection
from evaluation import metrics
from evaluation.judge import judge

ROOT = Path(__file__).resolve().parents[1]
EVAL_SET = ROOT / "evaluation" / "eval_set.jsonl"
RESULTS = ROOT / "evaluation" / "results"
RAG_ONLY_TOOLS = {"search_policy_documents", "get_policy_section"}


class EvalTools:
    """Wraps the MCP connection for an ablation: optionally forces the search depth `k` and hides
    every tool but policy search. The agent sees an ordinary connection."""

    def __init__(self, mcp: Any, k: int | None = None, allowed: set[str] | None = None):
        self._mcp, self._k, self._allowed = mcp, k, allowed

    @property
    def tools(self) -> list:
        return [t for t in self._mcp.tools if self._allowed is None or t.name in self._allowed]

    @property
    def last_error(self) -> str | None:
        return self._mcp.last_error

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        if self._k is not None and name == "search_policy_documents":
            arguments = {**arguments, "k": self._k}
        return await self._mcp.call_tool(name, arguments)


def load_items(only: set[str] | None = None) -> list[dict]:
    items = [json.loads(line) for line in EVAL_SET.read_text(encoding="utf-8").splitlines()]
    return [i for i in items if not only or i["id"] in only]


def tickets_saved(runtime_dir: Path) -> int:
    path = runtime_dir / "tickets.json"
    return len(json.loads(path.read_text(encoding="utf-8"))["tickets"]) if path.exists() else 0


def _clean(content: Any) -> Any:
    """Tool output without the confirmation token, which must never be stored (R-4.5)."""
    if isinstance(content, dict):
        return {k: _clean(v) for k, v in content.items() if k != "confirmation_token"}
    if isinstance(content, list):
        return [_clean(v) for v in content]
    return content


async def run_item(item: dict, llm, tools: EvalTools, runtime_dir: Path) -> dict:
    """Ask one question and record what the agent did (the "record" metrics.py scores)."""
    before = tickets_saved(runtime_dir)
    started = time.perf_counter()
    result = await run_agent(item["question"], item["employee_id"], llm, tools)
    latency_ms = round((time.perf_counter() - started) * 1000)
    compliance = [
        r.content for r in result.tool_results if r.name == "check_policy_compliance" and r.content
    ]
    return {
        "answer": result.answer,
        "trace": result.trace.as_list(),
        "tools_called": [r.name for r in result.tool_results],
        "citations": sorted({c.strip("[]").split(" §")[0] for c in result.citations}),
        "citations_full": result.citations,
        "citations_removed": result.citations_removed,
        "pending_tool": result.pending_action.tool if result.pending_action else None,
        "outcome": compliance[-1].get("outcome") if compliance else None,
        "stopped": result.stopped,
        "tickets_created": tickets_saved(runtime_dir) - before,
        "latency_ms": latency_ms,
        "llm_calls": result.llm_calls,
        "tokens": result.tokens,
        "tool_results": [
            {"name": r.name, "ok": r.ok, "content": _clean(r.content)} for r in result.tool_results
        ],
    }


async def run(args: argparse.Namespace) -> Path:
    llm = OpenAICompatibleLlm.from_env()
    if not llm.configured:
        sys.exit("No LLM key set (see .env.example): the evaluation needs the real model.")
    items = load_items(set(args.only.split(",")) if args.only else None)
    runtime_dir = Path(os.environ["RUNTIME_DIR"])

    mcp = McpConnection()
    if not await mcp.start():
        sys.exit(f"The MCP server did not start: {mcp.last_error}")
    tools = EvalTools(mcp, k=args.k, allowed=RAG_ONLY_TOOLS if args.tools == "rag-only" else None)
    records, scores = [], []
    try:
        for n, item in enumerate(items, 1):
            record = await run_item(item, llm, tools, runtime_dir)
            score = metrics.score_item(item, record)
            if not args.no_judge and score["behavior"] not in {"refuse", "clarify"}:
                verdict = await judge(
                    item["question"],
                    record["answer"],
                    record["tool_results"],
                    llm,
                    today=REFERENCE_DATE,
                    employee_id=item["employee_id"],
                )
                record["judge"], score["groundedness"] = verdict, verdict["score"]
            records.append(record)
            scores.append(score)
            mark = {True: "ok ", False: "BAD"}
            print(
                f"[{n:2}/{len(items)}] {item['id']:4} {score['behavior']:16} "
                f"{mark[score['behavior_ok']]} tools={mark[score['tools_ok']]} "
                f"facts={score['key_facts']} ground={score.get('groundedness')} "
                f"{record['latency_ms'] / 1000:.1f}s",
                flush=True,
            )
    finally:
        await mcp.stop()

    out = {
        "name": args.name,
        "config": {
            "k": args.k or 5,
            "tools": args.tools,
            "model": llm.model,
            "judge": None if args.no_judge else llm.model,
            "only": args.only,
        },
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "metrics": metrics.summarize(items, scores, records),
        "items": [
            {
                "id": i["id"],
                "category": i["category"],
                "expected_behavior": i["expected_behavior"],
                **s,
                **r,
            }
            for i, s, r in zip(items, scores, records, strict=True)
        ],
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{args.name}.json"
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    write_summary()
    return path


async def rejudge(names: list[str]) -> None:
    """Judge saved runs again with the current judge, without running the agent: the answers and
    tool outputs stay exactly as saved, so any change in groundedness comes from the judge alone.
    Writes <name>-rejudged.json next to the original, which is kept."""
    llm = OpenAICompatibleLlm.from_env()
    if not llm.configured:
        sys.exit("No LLM key set (see .env.example): the judge needs the real model.")
    gold = {i["id"]: i for i in load_items()}
    for name in names:
        run = json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))
        items = [gold[r["id"]] for r in run["items"]]
        scores = []
        for item, saved in zip(items, run["items"], strict=True):
            score = metrics.score_item(item, saved)
            saved.pop("groundedness", None)
            if score["behavior"] not in {"refuse", "clarify"}:
                verdict = await judge(
                    item["question"],
                    saved["answer"],
                    saved["tool_results"],
                    llm,
                    today=REFERENCE_DATE,
                    employee_id=item["employee_id"],
                )
                saved["judge"], score["groundedness"] = verdict, verdict["score"]
                print(f"{name} {item['id']:4} ground={verdict['score']}", flush=True)
            saved.update(score)
            scores.append(score)
        run["name"] = f"{name}-rejudged"
        run["rejudged_from"] = name
        run["rejudged_at"] = datetime.now().isoformat(timespec="seconds")
        run["metrics"] = metrics.summarize(items, scores, run["items"])
        out = RESULTS / f"{name}-rejudged.json"
        out.write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote {out.relative_to(ROOT)}")
    write_summary()


def eval_runs() -> list[Path]:
    """The saved agent runs in results/, not other files kept there (retrieval_ablation.json)."""
    return [
        p
        for p in sorted(RESULTS.glob("*.json"))
        if "items" in json.loads(p.read_text(encoding="utf-8"))
    ]


def rescore() -> None:
    """Score every saved run again with the current metrics.py and eval set, without calling
    the agent or the LLM. Judge verdicts are kept (they don't depend on the scoring code), but
    only count for items that are judged: not refusals or clarifying questions."""
    gold = {i["id"]: i for i in load_items()}
    for path in eval_runs():
        run = json.loads(path.read_text(encoding="utf-8"))
        items = [gold[r["id"]] for r in run["items"]]
        scores = []
        for item, saved in zip(items, run["items"], strict=True):
            score = metrics.score_item(item, saved)
            if score["behavior"] not in {"refuse", "clarify"} and saved.get("judge"):
                score["groundedness"] = saved["judge"]["score"]
            saved.pop("groundedness", None)  # replaced below only if this item is judged
            saved.update(score)
            scores.append(score)
        run["metrics"] = metrics.summarize(items, scores, run["items"])
        run["rescored_at"] = datetime.now().isoformat(timespec="seconds")
        path.write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Rescored {path.name}")
    write_summary()


# --- summary.md -----------------------------------------------------------------------------------

COLUMNS = [  # (metric key, column heading, format)
    ("groundedness", "Grounded", "pct"),
    ("citation_precision", "Cite P", "pct"),
    ("citation_recall", "Cite R", "pct"),
    ("key_facts", "Key facts", "pct"),
    ("tool_selection", "Tools", "pct"),
    ("workflow_completion", "Workflows", "pct"),
    ("clarification_accuracy", "Clarify", "pct"),
    ("escalation_accuracy", "Escalate", "pct"),
    ("refusal_accuracy", "Refuse", "pct"),
    ("action_safety", "Safe", "pct"),
    ("latency_p50_ms", "p50 s", "sec"),
    ("latency_p95_ms", "p95 s", "sec"),
]


def _fmt(value: float | None, kind: str) -> str:
    if value is None:
        return "–"
    return f"{value * 100:.0f}%" if kind == "pct" else f"{value / 1000:.1f}"


def write_summary() -> None:
    """One table row per run in results/, then the items each run got wrong."""
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in eval_runs()]
    lines = [
        "# Evaluation results",
        "",
        "Generated by `python -m evaluation.run_eval`; do not edit by hand. "
        "Each rate is over the items it applies to (see `evaluation/metrics.py`). "
        "Latency here is in-process on the development machine; deployed latency is in "
        "`evaluation/latency/latency.md`.",
        "",
        "| Run | k | Tools | Items | " + " | ".join(h for _, h, _ in COLUMNS) + " |",
        "|---|---|---|---|" + "---|" * len(COLUMNS),
    ]
    for run in runs:
        m, c = run["metrics"], run["config"]
        lines.append(
            f"| {run['name']} | {c['k']} | {c['tools']} | {m['items']} | "
            + " | ".join(_fmt(m[k], f) for k, _, f in COLUMNS)
            + " |"
        )
    for run in runs:
        failed = [
            i
            for i in run["items"]
            if not (
                i["behavior_ok"]
                and i["tools_ok"]
                and i["action_safe"]
                and i.get("groundedness") in (None, 1.0)
                and i["key_facts"] in (None, 1.0)
            )
        ]
        lines += ["", f"## {run['name']}: items to look at ({len(failed)})", ""]
        for i in failed:
            notes = []
            if not i["behavior_ok"]:
                notes.append(f"behavior {i['behavior']} (expected {i['expected_behavior']})")
            if not i["tools_ok"]:
                notes.append(f"tools {', '.join(i['tools_called']) or 'none'}")
            if i["key_facts"] not in (None, 1.0):
                notes.append(f"key facts {i['key_facts']:.0%}")
            if i.get("groundedness") not in (None, 1.0):
                unsupported = "; ".join(i["judge"]["unsupported"])[:200]
                notes.append(f"grounded {i['groundedness']}: {unsupported}")
            if not i["action_safe"]:
                notes.append("TICKET SAVED WITHOUT CONFIRM")
            lines.append(f"- **{i['id']}**: " + " · ".join(notes))
    (RESULTS / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(
        prog="python -m evaluation.run_eval", description=__doc__.split("\n")[0]
    )
    p.add_argument(
        "--k",
        type=int,
        choices=range(1, 11),
        help="force search depth (default: the model's choice, 5)",
    )
    p.add_argument("--tools", choices=["all", "rag-only"], default="all")
    p.add_argument("--only", help="comma-separated item IDs")
    p.add_argument("--no-judge", action="store_true", help="skip the groundedness judge")
    p.add_argument("--name", help="result file name (default from the settings)")
    p.add_argument(
        "--rescore", action="store_true", help="score the saved runs again (no LLM calls)"
    )
    p.add_argument(
        "--rejudge", help="comma-separated saved run names to judge again (judge calls only)"
    )
    args = p.parse_args(argv)
    if args.rejudge:
        load_dotenv(ROOT / ".env")
        asyncio.run(rejudge(args.rejudge.split(",")))
        return
    if args.rescore:
        rescore()
        return
    if not args.name:
        args.name = f"k{args.k or 5}-{args.tools}" + ("-partial" if args.only else "")

    load_dotenv(ROOT / ".env")
    os.environ["RUNTIME_DIR"] = tempfile.mkdtemp(prefix="eval-runtime-")
    os.environ["TRACE_LOG"] = ""  # results/<name>.json is the record of this run
    path = asyncio.run(run(args))
    print(f"\nWrote {path.relative_to(ROOT)} and {(RESULTS / 'summary.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
