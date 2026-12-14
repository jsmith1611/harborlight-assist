"""Measure retrieval on a small hand-labelled set, to choose the score threshold (step 4).

    python scripts/calibrate_retrieval.py

For each policy question: is the expected document the top hit, and in the top 3? For each
off-topic question: how high does its best hit score? A good threshold sits above most
off-topic scores and below every real question's best score.

This is a small calibration set for picking a setting, separate from the Phase 7 evaluation set,
so the evaluation isn't graded on the questions the settings were tuned on.
"""

from __future__ import annotations

import sys
from statistics import median

from rag.retriever import MIN_SCORE, Retriever

POLICY_QUESTIONS = [
    ("How many PTO days can I carry over?", "POL-PTO-001"),
    ("How much notice do I need to give before taking PTO?", "POL-PTO-001"),
    ("Do part-time employees get PTO?", "POL-PTO-001"),
    ("Is the day after Thanksgiving a holiday?", "POL-HOL-002"),
    ("Can I work remotely from another country?", "POL-RMT-003"),
    ("How many days can I work abroad?", "POL-RMT-003"),
    ("What is the hotel limit per night?", "POL-TRV-004"),
    ("Can I expense a home office chair?", "POL-TRV-004"),  # the home-office stipend
    ("Do I need to register my laptop before traveling internationally?", "POL-SEC-005"),
    ("How do I report a phishing email?", "POL-SEC-005"),
    ("When does health insurance start for new hires?", "POL-BEN-006"),
    ("What is the 401k match?", "POL-BEN-006"),
    ("What do I need to do in my first week?", "POL-ONB-007"),
    ("How do I return my laptop when I leave?", "POL-EQP-008"),
    ("How long is parental leave?", "POL-LOA-009"),
    ("Can I take unpaid leave?", "POL-LOA-009"),
    ("Is jury duty paid?", "POL-LOA-009"),
    ("How do I report harassment?", "POL-COC-010"),
    ("Can I accept a gift from a vendor?", "POL-COC-010"),
    ("When is payday?", "POL-PAY-011"),
    ("How do I fix a mistake on my paycheck?", "POL-PAY-011"),
    ("How do I escalate an HR issue?", "POL-ESC-012"),
    ("How long does HR take to respond to a ticket?", "POL-ESC-012"),
    ("How long do I have to submit an expense report?", "POL-TRV-004"),
]

OFF_TOPIC_QUESTIONS = [
    "What is the capital of France?",
    "Write me a poem about the ocean",
    "How do I reverse a linked list in Python?",
    "What's the weather in Seattle tomorrow?",
    "Who won the World Cup in 2022?",
    "What is Harborlight's stock price?",
    "Recommend a good restaurant near the office",
    "How do I bake sourdough bread?",
    "What's the best laptop to buy for gaming?",
    "Explain quantum entanglement",
    "Can you help me with my taxes?",
    "What is the meaning of life?",
]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    r = Retriever()
    top1 = top3 = 0
    best_policy = []
    print("Policy questions (best score, expected doc, rank of expected doc):")
    for question, expected in POLICY_QUESTIONS:
        hits = r.search_all(question, 5)
        ranks = [h.doc_id for h in hits]
        rank = ranks.index(expected) + 1 if expected in ranks else None
        top1 += rank == 1
        top3 += rank is not None and rank <= 3
        best_policy.append(hits[0].score)
        print(f"  {hits[0].score:.3f}  {expected}  rank {rank}  {question}")

    best_off = []
    print("\nOff-topic questions (best score, best doc):")
    for question in OFF_TOPIC_QUESTIONS:
        hit = r.search_all(question, 1)[0]
        best_off.append(hit.score)
        print(f"  {hit.score:.3f}  {hit.doc_id}  {question}")

    n = len(POLICY_QUESTIONS)
    print(f"\nExpected doc ranked 1st: {top1}/{n}, in top 3: {top3}/{n}")
    print(
        f"Policy questions, best score: min {min(best_policy):.3f}, "
        f"median {median(best_policy):.3f}"
    )
    print(
        f"Off-topic questions, best score: max {max(best_off):.3f}, median {median(best_off):.3f}"
    )
    kept = sum(s >= MIN_SCORE for s in best_policy)
    blocked = sum(s < MIN_SCORE for s in best_off)
    print(
        f"At threshold {MIN_SCORE:.2f}: {kept}/{n} policy questions keep a hit, "
        f"{blocked}/{len(best_off)} off-topic questions get none"
    )


if __name__ == "__main__":
    main()
