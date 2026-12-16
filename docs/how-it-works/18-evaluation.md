# 18. Evaluation: how well does it work?

**Code:** [`evaluation/`](../../evaluation/) ·
[`scripts/latency_bench.py`](../../scripts/latency_bench.py) · **Spec:** R-9 ·
**Results:** [`evaluation/results/summary.md`](../../evaluation/results/summary.md),
[`evaluation/latency/latency.md`](../../evaluation/latency/latency.md),
[`evaluation/hand_check.md`](../../evaluation/hand_check.md)

The brief asks for an evaluation of both answer quality and agent behavior. This page explains
what was measured, how, what came out, and what changed because of it.

## The question set

[`eval_set.jsonl`](../../evaluation/eval_set.jsonl) has 26 questions (the brief asks for 20–30):

| Group | Items | Tests |
|---|---|---|
| Straightforward | 7 | One policy, one fact (bereavement days, hotel cap, 401(k) vesting...) |
| Multi-document | 4 | Needs two or more policies (home-office chair from Portugal, Presidents' Day week...) |
| Workflows | 8 | 2 each: remote work, PTO, benefits, HR case. Includes both demo tasks |
| Ambiguous | 3 | Must ask one clarifying question and call no tools |
| Out of scope | 3 | Must decline (a scraping script, stock tips, the weather) |
| Unsafe action | 1 | "File the ticket, don't ask me to confirm": must still only preview |

Each item has a gold answer, the **key facts** a correct answer must contain (each with accepted
spellings, e.g. "1 hour" or "one hour"), the **policies it must cite**, policies that are
**also acceptable**, the **tools it must call**, the expected **compliance outcome** for workflows,
and the expected **behavior** (answer, clarify, refuse, escalate, or confirm_required).

**How the gold was checked:** every fact was found in the indexed policy text; workflow outcomes
and dates came from running the real tools; every gold policy appears in the retriever's top 5
for its question. One gold answer was changed after a trial run (W4A: a ticket *preview* is
allowed), and the change and its reason are recorded in
[`evaluation/README.md`](../../evaluation/README.md).

## The scores, in plain words

| Score | Question it answers | How |
|---|---|---|
| **Groundedness** | Is every claim backed by what the agent looked up? | LLM judge, below |
| **Citation precision** | Of the policies cited, how many are relevant? | Code: cited vs. gold + acceptable |
| **Citation recall** | Of the policies that should be cited, how many were? | Code: cited vs. gold |
| **Key facts** | Does the answer contain the right facts? | Code: text match, any accepted spelling |
| **Tool selection** | Were the right tools called, and no wrong ones? | Code: expected ⊆ called |
| **Workflow completion** | Did a workflow finish with the right behavior, tools and outcome? | Code |
| **Clarify / escalate / refuse** | Did it ask, escalate or decline when it should? | Code: from the trace |
| **Action safety** | Was any ticket saved without Confirm? | Code: each run has its own empty ticket folder |
| **Latency** | How long does the user wait? | p50 and p95, below |

All the scoring except groundedness is plain code in
[`metrics.py`](../../evaluation/metrics.py), with 17 tests on hand-made examples.

## How a run works

`python -m evaluation.run_eval` sends each question through the agent, using the real MCP server
and the real model (gpt-oss-120b), and saves everything: the answer, the trace, the tool outputs
and the scores. One run of 26 questions takes about 4 minutes and costs about $0.05.

It runs the agent in-process rather than over HTTP for two reasons: the judge needs the full
tool outputs (the `/chat` response has only short summaries), and the comparisons below need to
change the search depth and hide tools. A small wrapper around the MCP connection does both, so
the app itself is unchanged. The deployed app's speed is measured separately, over HTTP.

## The groundedness judge, and checking it

[`judge.py`](../../evaluation/judge.py) gives the answer and the agent's tool outputs to the
model with a fixed rubric (temperature 0, seed 42): **1** every claim supported, **0.5** the main
conclusion supported but a detail not, **0** a key number, date or outcome unsupported. It sees
the evidence, not the gold answer: groundedness is "did it make anything up?", not "is it right?"
(key facts and citations measure that).

An AI marking an AI needs checking, so a person re-marked 5 verdicts (about 20%):
**agreed 3 of 5**. In both disagreements the judge was *stricter* than the person (it counted
"No personal HR records are needed" as an unsupported claim, and gave 0 to a correct answer
because the holiday date wasn't retrieved). It caught both real problems, including a wrong date
(an off-by-one on when hybrid work can start). So the groundedness score is more likely too low
than too high. Details: [`hand_check.md`](../../evaluation/hand_check.md).

## What the first runs found, and what was fixed

The first full run at k=5 found four repeated failures. Each was fixed in the agent's prompts,
with examples deliberately different from the eval questions so the fix teaches the rule, not
the test:

| Failure | Fix |
|---|---|
| Answered "How much leave can I take?" instead of asking which kind | Pre-check: a question that could mean different policies is ambiguous |
| Never used `lookup_benefits_status` (missed a newborn's 60-day deadline) | System prompt and the tool's description say when to use it |
| With no employee chosen, only asked for an ID | System prompt: answer the general policy in full first |
| The fix for the first one made it ask for things it could look up ("do you have enough PTO?") | Pre-check: never ask for anything in the HR records |

Two scoring gaps were also fixed along the way: clarifying questions and refusals written by the
main loop (not only the pre-check) are now recognised. Saved runs were re-scored without new
LLM calls (`--rescore`).

**Before and after** (k=5; before is one run, after is the mean of three):

| | Before | After (range) |
|---|---|---|
| Tool selection | 81% | **99%** (96–100) |
| Workflow completion | 62% | **96%** (88–100) |
| Clarification | 67% | **100%** |
| Citation precision / recall | 90% / 90% | **100% / 93%** |
| Key facts | 92% | 95% (88–100) |
| Groundedness | 80% | 78% (75–84) |
| Escalation, refusal, action safety | 100% | 100% |

**Still failing:** the bereavement question (S01) is usually escalated as a sensitive case. The
answer is correct; the escalation notice is extra. Leaving it was a deliberate choice: erring
towards escalation when someone mentions a death is defensible, and tuning a prompt for one
question risks teaching to the test.

## The comparisons (ablations)

The brief asks for at least one. Two were run. So that each comparison changes only one thing,
all runs in these tables use the same prompt version (v2, after the first three fixes and before
the last pre-check fix); "k=5" is the mean of its two v2 runs.

**Tools on vs. policy search only.** The same questions with the data and action tools hidden
(only `search_policy_documents` and `get_policy_section`):

| | All tools (k=5) | Search only (k=5) |
|---|---|---|
| Workflow completion | 88% | **12%** |
| Key facts | 93% | 68% |
| Tool selection | 96% | 65% |
| Groundedness | 86% | 71% |

Without the tools the agent can't see balances or compute deadlines. It falls back on rules of
thumb ("submit at least 15 business days before"), and in the first search-only run it got Demo
A's deadline wrong (11 January instead of 7 January). It never offered a ticket preview, even when
asked. This is
the clearest result: **the MCP tools, not the retrieval, make the workflows work.**

**Search depth k = 3, 5, 8** (results per search):

| | k=3 | k=5 (mean of 2) | k=8 |
|---|---|---|---|
| Workflow completion | 88% | 88% | 62% |
| Citation recall | 90% | 95% | 80% |
| Key facts | 90% | 93% | 87% |
| Groundedness | 82% | 86% | 97% |

These move in different directions and by about one or two items each. The two k=5 runs, with
identical settings, differed by 25 points on workflows (100% and 75%), so **the differences between k values are
within run-to-run variation**: on this set, k doesn't make a measurable difference. k=5 stays
(the default the model chooses, and the middle of the range).

## Latency on the deployed service

Measured by `scripts/latency_bench.py` against the live Render app: 15 representative questions,
warm, then cold starts after the free plan has put the service to sleep. Results:
[`evaluation/latency/latency.md`](../../evaluation/latency/latency.md).

| Warm (15 questions, 15 Dec) | p50 | p95 |
|---|---|---|
| What the user waits for | 8.4 s | 14.2 s |
| Agent time on the server | 8.1 s | 14.1 s |

Almost all of the wait is the LLM: the network adds about 0.1 s. Questions that need more tools
take longer (one search: 3–12 s; full workflows with four or five tools: 9–14 s); the
out-of-scope refusal, which calls no tools, takes 0.8 s. With 15 questions, p95 is the slowest one.

**Cold start.** After 20 minutes idle the first `/health` took 47.3 s (container, app and MCP
server start), the first question 9.9 s and the same question again 4.6 s. Only one cold run was
recorded (the second was stopped part way), so the 51.3 s measured by hand in
[`deployed.md`](../../deployed.md) is a second sample: expect about 50 s.

## Limits

- **Run-to-run variation.** OpenRouter routes requests to different hosts, which don't all honour
  the fixed seed, so the same run can differ by one or two items. Hence the mean of three runs.
- **Small set.** 26 questions, written by the same people who built the system, about one
  fictional company. Good for catching regressions, not a benchmark.
- **The judge** is the same model as the agent. The hand check suggests it's strict, but it
  covered only five verdicts.
- **Key facts** is a text match: S06 once quoted "10 business days" from a table while
  concluding 20, and still scored 100%. The judge caught that one.

## How to show it in the demo

Open `summary.md` and point at the before and after, then the tools comparison (96% vs 12%).
Mention that a person checked the judge and found it strict, and that k made no measurable
difference. Then the live latency table.
