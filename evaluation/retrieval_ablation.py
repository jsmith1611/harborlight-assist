"""Chunk-size comparison, retrieval only (R-9 ablation): no LLM, deterministic, free.

    python -m evaluation.retrieval_ablation            # build the 4 indexes, compare, write results
    python -m evaluation.retrieval_ablation --reuse    # compare using indexes already built

Chunk size changes only what the retriever returns, so this measures the retriever directly
instead of running the whole agent, whose run-to-run variation (two identical k=5 runs differed
by 25 points on workflows) would hide a small retrieval effect.

Four indexes, built into index/ablation/ (the app's own index is not touched):

    heading-200   heading-aware chunker, max 200 tokens, overlap 30
    heading-350   the app's setting: max 350, overlap 50
    heading-500   max 500, overlap 70 (600 would exceed the model's 512-token input)
    fixed-350     heading-blind baseline: the policy run together and cut every 350 tokens,
                  overlap 50, no context header (rag/chunker.py: chunk_document_fixed)

Two query sets, each searched with k=5 and the app's 0.60 threshold:

    questions     the eval questions as written (items that must cite a policy)
    agent         the searches the agent actually sent in the three k5-all-v3 runs, with their
                  category filters (the agent rewrites questions before searching)

For agent searches an item's hits are the union over all its searches in one run, averaged over
the three runs. Plus the calibration set from scripts/calibrate_retrieval.py, to check the 0.60
threshold still separates policy questions from off-topic ones at each chunk size.

Writes evaluation/results/retrieval_ablation.json and retrieval_ablation.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rag.ingest import ingest  # noqa: E402
from rag.retriever import MIN_SCORE, Retriever  # noqa: E402
from scripts.calibrate_retrieval import OFF_TOPIC_QUESTIONS, POLICY_QUESTIONS  # noqa: E402

INDEX_PATH = ROOT / "index" / "ablation"
RESULTS = ROOT / "evaluation" / "results"
AGENT_RUNS = [RESULTS / f"k5-all-v3-run{i}.json" for i in (1, 2, 3)]
K = 5
CONFIGS = {  # name: (chunker, max_tokens, overlap)
    "heading-200": ("heading", 200, 30),
    "heading-350": ("heading", 350, 50),
    "heading-500": ("heading", 500, 70),
    "fixed-350": ("fixed", 350, 50),
}


def load_items() -> list[dict]:
    lines = (ROOT / "evaluation" / "eval_set.jsonl").read_text(encoding="utf-8").splitlines()
    return [item for item in map(json.loads, filter(None, lines)) if item["gold_doc_ids"]]


def agent_searches(items: list[dict]) -> list[dict[str, list[dict]]]:
    """Per saved run: item id -> the search_policy_documents args the agent sent."""
    wanted = {i["id"] for i in items}
    runs = []
    for path in AGENT_RUNS:
        run: dict[str, list[dict]] = {}
        for saved in json.loads(path.read_text(encoding="utf-8"))["items"]:
            calls = [
                t["args"]
                for t in saved["trace"]
                if t["type"] == "tool_call" and t.get("tool") == "search_policy_documents"
            ]
            if saved["id"] in wanted and calls:
                run[saved["id"]] = calls
        runs.append(run)
    return runs


def score_hits(item: dict, kept: list, every: list) -> dict:
    """kept: hits over the threshold; every: the same search without it (for rank)."""
    gold = set(item["gold_doc_ids"])
    ok = gold | set(item["also_ok_doc_ids"])
    found = {h.doc_id for h in kept} & gold
    rank = next((n for n, h in enumerate(every, 1) if h.doc_id in gold), None)
    return {
        "recall": len(found) / len(gold),
        "all_found": found == gold,
        "rr": 1 / rank if rank else 0.0,
        "precision": sum(h.doc_id in ok for h in kept) / len(kept) if kept else 0.0,
        "distinct_docs": len({h.doc_id for h in kept}),
        "dropped": len(every) - len(kept),
        "missed": sorted(gold - found),
    }


def search(retriever: Retriever, args: dict) -> tuple[list, list]:
    every = retriever.search_all(args["query"], K, category=args.get("category"))
    return [h for h in every if h.score >= MIN_SCORE], every


def union(results: list[tuple[list, list]]) -> tuple[list, list]:
    """Several searches for one item: their hits together, best score first, each chunk once."""
    merged = {}
    for kept, every in results:
        for h in every:
            merged.setdefault(h.chunk_id, (h, any(h is x for x in kept)))
    ordered = sorted(merged.values(), key=lambda p: -p[0].score)
    return [h for h, keep in ordered if keep], [h for h, _ in ordered]


def summarize(rows: list[dict]) -> dict:
    return {
        "items": len(rows),
        "recall": mean(r["recall"] for r in rows),
        "all_found": mean(r["all_found"] for r in rows),
        "mrr": mean(r["rr"] for r in rows),
        "precision": mean(r["precision"] for r in rows),
        "distinct_docs": mean(r["distinct_docs"] for r in rows),
        "dropped": mean(r["dropped"] for r in rows),
    }


def compare(name: str, items: list[dict], runs: list[dict]) -> dict:
    retriever = Retriever(path=INDEX_PATH, name=name.replace("-", "_"))
    by_id = {i["id"]: i for i in items}

    q_rows = {}
    for item in items:
        q_rows[item["id"]] = score_hits(item, *search(retriever, {"query": item["question"]}))

    a_rows: dict[str, list[dict]] = {}
    for run in runs:
        for item_id, calls in run.items():
            hits = union([search(retriever, c) for c in calls])
            a_rows.setdefault(item_id, []).append(score_hits(by_id[item_id], *hits))
    agent = [
        {
            k: mean(r[k] for r in rs)
            for k in ("recall", "all_found", "rr", "precision", "distinct_docs", "dropped")
        }  # fmt: skip
        for rs in a_rows.values()
    ]

    best_policy = [retriever.search_all(q, 1)[0].score for q, _ in POLICY_QUESTIONS]
    best_off = [retriever.search_all(q, 1)[0].score for q in OFF_TOPIC_QUESTIONS]
    return {
        "chunks": retriever.collection.count(),
        "questions": summarize(list(q_rows.values())),
        "agent": summarize(agent),
        "calibration": {
            "policy_min_best": min(best_policy),
            "policy_kept": sum(s >= MIN_SCORE for s in best_policy),
            "policy_total": len(best_policy),
            "off_topic_blocked": sum(s < MIN_SCORE for s in best_off),
            "off_topic_total": len(best_off),
        },
        "question_misses": {i: r["missed"] for i, r in q_rows.items() if r["missed"]},
        "question_ranks": {i: round(r["rr"], 3) for i, r in q_rows.items()},
    }


def pct(x: float) -> str:
    return f"{x:.0%}"


def write_markdown(result: dict) -> None:
    names = list(result["configs"])
    cfg = result["configs"]
    head = "| | " + " | ".join(names) + " |\n|---|" + "---|" * len(names)
    lines = [
        "# Chunk-size comparison (retrieval only)",
        "",
        "Generated by `python -m evaluation.retrieval_ablation`; do not edit by hand. "
        f"Every search uses k={K} and the app's {MIN_SCORE:.2f} threshold. No LLM is involved, "
        "so re-running gives the same numbers.",
        "",
        "- **Gold found**: share of an item's required policies among the hits kept.",
        "- **All gold found**: items where every required policy was found.",
        "- **MRR**: 1 / rank of the first chunk from a required policy (threshold not applied).",
        "- **On-topic hits**: share of kept hits from a required or also-acceptable policy.",
        "",
        "| Index | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
        "| Chunks | " + " | ".join(str(cfg[n]["chunks"]) for n in names) + " |",
    ]
    for key, title in (("questions", "Eval questions as written"), ("agent", "Agent's searches")):
        n_items = cfg[names[0]][key]["items"]
        lines += ["", f"## {title} ({n_items} items)", "", head]
        for metric, label, fmt in (
            ("recall", "Gold found", pct),
            ("all_found", "All gold found", pct),
            ("mrr", "MRR", lambda x: f"{x:.2f}"),
            ("precision", "On-topic hits", pct),
            ("distinct_docs", "Distinct policies in hits", lambda x: f"{x:.1f}"),
            ("dropped", "Hits under threshold", lambda x: f"{x:.1f}"),
        ):
            lines.append(
                f"| {label} | " + " | ".join(fmt(cfg[n][key][metric]) for n in names) + " |"
            )
    lines += ["", "## Threshold check (calibration set)", "", head]
    lines.append(
        "| Policy questions keeping a hit | "
        + " | ".join(
            f"{cfg[n]['calibration']['policy_kept']}/{cfg[n]['calibration']['policy_total']}"
            for n in names
        )
        + " |"
    )
    lines.append(
        "| Lowest best score, policy questions | "
        + " | ".join(f"{cfg[n]['calibration']['policy_min_best']:.2f}" for n in names)
        + " |"
    )
    lines.append(
        "| Off-topic questions blocked | "
        + " | ".join(
            f"{cfg[n]['calibration']['off_topic_blocked']}/{cfg[n]['calibration']['off_topic_total']}"
            for n in names
        )
        + " |"
    )
    lines += ["", "## Eval questions that missed a required policy", ""]
    for n in names:
        misses = cfg[n]["question_misses"]
        text = ", ".join(f"{i} ({', '.join(d)})" for i, d in misses.items()) or "none"
        lines.append(f"- **{n}**: {text}")
    (RESULTS / "retrieval_ablation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--reuse", action="store_true", help="don't rebuild the indexes")
    args = p.parse_args(argv)

    if not args.reuse:
        for name, (chunker, max_tokens, overlap) in CONFIGS.items():
            print(f"building {name}...", flush=True)
            ingest(
                path=INDEX_PATH,
                name=name.replace("-", "_"),
                max_tokens=max_tokens,
                overlap=overlap,
                chunker=chunker,
            )
    items = load_items()
    runs = agent_searches(items)
    result = {"k": K, "min_score": MIN_SCORE, "configs": {}}
    for name in CONFIGS:
        result["configs"][name] = compare(name, items, runs)
        q = result["configs"][name]["questions"]
        print(f"{name}: gold found {pct(q['recall'])}, MRR {q['mrr']:.2f}", flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "retrieval_ablation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    write_markdown(result)
    print("Wrote evaluation/results/retrieval_ablation.md")


if __name__ == "__main__":
    main()
