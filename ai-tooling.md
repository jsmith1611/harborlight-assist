# AI tooling notes

How AI tools were used to build Harborlight Assist (R-10.3): which tools, for what, how their
output was checked, and what worked and what didn't. Kept as a running log while building; the
summary sections at the top were written at the end from that log, the commit history and the
"found while testing" notes in the [explainers](docs/how-it-works/README.md).

## Tools used

| Tool | Used for |
|---|---|
| **Claude Code** (VS Code extension; Claude Opus 5.5) | Reviewing the spec and plan, writing code, tests and docs, running commands, live checks against the real model and the deployed app, evaluation runs, git and GitHub (branches, PRs, CI checks). Every non-merge commit carries a `Co-Authored-By: Claude` line |
| **Claude Code memory and instructions** | Standing rules applied in every session: check the current branch before every commit, calculate WCAG contrast rather than judge it by eye, merge the open PR before starting another branch |

The AI models *inside the product* are a separate matter, covered in
[design-and-evaluation.md §2](design-and-evaluation.md#2-technology-choices): the agent's LLM
(`openai/gpt-oss-120b` via OpenRouter, free Nemotron as fallback), the groundedness judge (the
same model) and the local embedding model (bge-small). Their mistakes, and what was done about
them, are listed below because they shaped the guardrails.

## How the work was split

| The project owner | Claude Code |
|---|---|
| Owned the brief, the spec and the plan, and approved each design decision | Reviewed the spec and plan, proposed the build order, and raised decisions with measurements behind them |
| Made the calls that cost money or touch accounts: the OpenRouter credit, the $3 spending cap on the key, the Render service, the GitHub secret for the deploy hook | Wrote the code, the 292 tests, the explainers and the submission docs |
| Decided what "good" meant where judgement was needed: the hand check of the groundedness judge (the human column), which eval failures to fix and which to leave (S01) | Helped write the fact sheet, the 12 policies and the mock data generator, all from the fact sheet, so every number stays consistent |
| Reviewed and merged every pull request; set the working rules | Ran the evaluation and comparisons, measured latency and memory, and wrote up the results |

## Workflow

1. **Spec first.** [SPEC.md](SPEC.md) turned the brief into numbered requirements (`R-x.y`), and
   [PLAN.md](PLAN.md) into phases with checkboxes. Code, tests, eval items and docs refer back to
   the IDs, which ends in the traceability table in the design doc.
2. **One fact sheet as the source of truth.** [docs/FACT_SHEET.md](docs/FACT_SHEET.md) fixed every
   company fact (PTO tiers, notice periods, the 30-day abroad limit, caps) before any policy was
   written, so the AI-drafted policies, mock data, compliance rules and gold answers all agree, and
   can be checked against one file.
3. **Small steps, each verified before the next:** build a part, test it, run it for real, write
   its explainer page (what it does, why, alternatives, how it's tested, how to demo it), commit.
4. **Branch and pull request per piece of work**, with CI (lint, import check, tests) on every push
   and deploys only after tests pass on `main`.
5. **Measure, don't guess,** wherever a number was a choice: the retrieval threshold, the query
   prefix, the model, latency, memory, chunk size.

## How AI output was checked

| Check | Examples |
|---|---|
| **Tests, written with the code** | 292 tests; CI runs them on every push. A scripted fake LLM makes the agent's control flow testable without the real model |
| **Run it for real** | Every part was run against the real MCP server, the real model and later the deployed app, not only tested. Many fixes below came from these runs |
| **Read the installed source, not memory** | The `mcp` 2.3 API differs from the 1.x examples AI assistants usually know; the installed package was read before any code was written |
| **Look things up** | Dependency versions checked on PyPI; provider model lists fetched from the API |
| **Measure** | Threshold from a 36-question calibration set; the query prefix measured and dropped; latency and memory measured on Render |
| **Tests that check the AI's claims** | Every compliance rule's citation is fetched and must state the rule's key fact; every PDF must yield its Markdown source's structure; contrast ratios are calculated in a test |
| **A person checks the AI judge** | 5 judge verdicts re-marked against the evidence ([hand_check.md](evaluation/hand_check.md)): 3 of 5 agreed. The suggestions were prepared by Claude Code and decided by the owner, which is a stated limit of that check |
| **Docs checked against the code before publishing** | Writing the design doc meant checking each claim, which found three spec items that weren't built and an explainer that overstated one (below) |

## What worked

- **Spec and fact sheet up front.** Requirement IDs and one fact sheet made it possible to check
  AI-written policies, rules and gold answers against something fixed.
- **Rules in code, explanation by the model.** The compliance engine does the date arithmetic the
  model gets wrong; the model picks the check and explains the result.
- **"The prompt asks, the code enforces."** Every behaviour that must always hold (ticket gate,
  own records only, citation and contact checks, the step limit) is checked in code, because live
  runs showed the prompt alone wasn't reliable.
- **Explainers written as each part was built.** They became the raw material for the design
  doc, the README and the demo script, and writing them caught mistakes.
- **Testing every odd output seen live.** Each strange citation format the model produced became
  a test case in `tests/test_guardrails.py`.
- **A deterministic comparison where the full system was too noisy.** Two identical agent runs
  differed by 25 points on one metric, so the chunk-size comparison was done on the retriever
  alone, with no LLM.

## What didn't work, and how it was caught

### Mistakes by the coding assistant

| Mistake | Caught by | Fix |
|---|---|---|
| Planned Groq model `llama-3.3-70b-versatile` had been retired (404) | the smoke test | listed the key's models, tested two, switched |
| Knew the `mcp` 1.x API (FastMCP, `ping`), not 2.x (`MCPServer`, new `Client`, no `ping`) | reading the installed source in a spike first | design changed before code ([FINDINGS.md](scripts/spikes/mcp_stdio/FINDINGS.md)) |
| The spike's crash test killed the wrong process (the venv launcher stub hides the real interpreter) | the test result didn't match | match on the command line, kill the process tree |
| PDF parser kept each visual line, so sentences were broken mid-line | reading retrieved snippets | join wrapped lines; a test checks every paragraph comes out whole |
| Expected "home-office chair" to come from the Equipment policy | the retriever ranked the Expenses policy first, where the rule actually is | the label was wrong, not the retriever |
| A compliance rule (RMT-R6) cited a section that doesn't state the rule | the citation-grounding test, on its first run | corrected the citation and the fact sheet |
| IT registration deadline landed on a Sunday | checking against the fact sheet | deadlines now land on business days |
| The never-raise wrapper couldn't build its error result with `from __future__ import annotations` | the injected-bug test | `typing.get_type_hints` |
| Schema conversion dropped arguments *named* `title` | a test | only schema titles are dropped |
| Assumed the SDK's `read_timeout_seconds` covered tool calls | a timing test (1 ms timeout, 20 ms call still finished) | own `asyncio.wait_for` timeout |
| Explainer 5 called HTTP transport "kept as an option"; three spec items weren't built | checking the design doc's claims against the code | listed as deviations in the design doc |
| First explanation of a retrieval miss (W4A) was wrong ("it searches more than once") | checking the saved traces | corrected: it opens the section directly |
| Started a branch on top of an unmerged PR | the owner noticed | standing rule: merge before branching |
| The citation check it wrote removed good citations: ones shortened to the last heading, and ones containing a narrow no-break space (U+202F) | reading traces while working on groundedness (one answer had lost 14 citations) | both accepted, with tests |
| Compared prompt versions with a one-call judge that flipped about 1 verdict in 5 when re-run | re-judging the same saved answers | three votes, median; earlier answers re-judged the same way |
| Proposed a prompt rule (always check the PTO balance) that fixed Demo B but made the working-abroad workflow skip its compliance check | three runs, read per item | rule removed; Demo B's skipped call reported instead |

### Mistakes by the model inside the product

These came from live runs of the agent's own LLM, and each led to a check in code or a prompt
change:

| Seen live | Response |
|---|---|
| Skipped the policy search when the compliance tool already had the answer | retrieve-before-answering check in the loop |
| Wrote citations as `【…】`, with look-alike hyphens, or cited a tool name or rule ID | citation repair and removal in code, each form tested |
| Gave a made-up Ethics Line number (555-123-4567) in a harassment case | contact check: phone numbers and emails must appear in a tool result |
| Wrote an email and a "ticket preview" itself instead of calling the tools | requested-actions check; the pre-check lists the actions asked for |
| Said 11 January 2027 was a Wednesday, and wrote "Saturday 7 January" (a Thursday) | weekdays computed on the server; a calendar in the system prompt |
| Resolved "next Wednesday" wrongly in the pre-check's rewritten query | the rewrite leaves out dates; the compliance tool owns them |
| Answered an ambiguous question instead of asking; never used the benefits tool; asked for things the tools could look up | prompt fixes found by the evaluation, re-run three times |
| Added its own advice under "Recommended next steps", remarked on data it didn't need, counted days itself | a "Staying grounded" section in the system prompt; groundedness 82% → 93% |

The provider was also changed twice for practical reasons: Groq's free tier was measured at about
25 questions a day (too few for the evaluation), and free Nemotron took 43–58 s per demo
question. gpt-oss-120b on OpenRouter does it in about 11 s for about $0.0014.

## Lessons

- **Don't trust an assistant's memory for fast-moving APIs and model lists.** Check the installed
  source and the provider's live list.
- **A prompt is a request.** Anything that must always hold needs a check in code and a test.
- **Every number that is a choice should come from a measurement**, and the measurement should be
  kept in the repo so it can be re-run.
- **Have a person check the AI that checks the AI**, and say how independent that check really
  was.
- **Write the explanation while building.** Explaining a part is where wrong assumptions show up.

---

## Log

Entries written during the build, oldest first.

### Phase 0: setup (2026-12-14)
- **What AI did:** reviewed SPEC/PLAN and suggested a starting order (setup → MCP stdio spike →
  fact sheet); scaffolded `requirements*.txt`, `pyproject.toml`, `scripts/smoke_llm.py`.
- **How it was checked:** dependency versions looked up on PyPI rather than taken from memory;
  smoke test run against the real provider.
- **Model drift:** the planned Groq model `llama-3.3-70b-versatile` was retired (404). Claude listed
  the models available to the key, ran the smoke test on two candidates, and switched the default to
  `openai/gpt-oss-120b`. Lesson: check provider model lists, don't trust older docs or AI memory.

### MCP stdio spike (2026-12-14)
- **What AI did:** read the installed `mcp` 2.3.0 source before writing code, because its API differs
  from the 1.x examples AI assistants usually know (FastMCP → `MCPServer`, new `Client`, `ping`
  removed). Then built and ran a three-file spike. See `scripts/spikes/mcp_stdio/FINDINGS.md`.
- **How it was checked:** every claim was tested by running it: real uvicorn on Windows, concurrent
  calls, and killing the MCP subprocess mid-run.
- **What didn't work first time:** the first crash test killed the wrong process (the venv launcher
  stub hides the real interpreter PID). Fixed by matching on the command line and killing the tree.

### Phase 1: corpus and mock data (2026-12-14)
- **What AI did:** helped write the fact sheet first, then the 12 policies (8 Markdown, 2 HTML
  intranet pages, 2 PDFs built from Markdown with reportlab) and the generator for the 20-employee
  mock data, all from the fact sheet. Edge-case personas were designed in deliberately.
- **How it was checked:** synthetic markers in every file, only `harborlight.example` addresses and
  a 555 number; a web search found no real "Harborlight Analytics". Gold answers were later checked
  against the indexed text.

### Phase 2: RAG pipeline (2026-12-14)
- **What AI did:** parsers, heading-aware chunker (model-token counting), embedder, Chroma index,
  retriever, with tests.
- **Measured, not guessed:** the 0.60 threshold from a calibration set; the bge query prefix tried
  and dropped (23/24 vs 24/24 in the top 3).
- **Caught:** PDF lines broken mid-sentence (fixed in the parser); a wrong expected label in the
  calibration set (the retriever was right).

### Phase 3: MCP server (2026-12-14)
- **What AI did:** the 8 tools, the 16-rule compliance engine, the two-call ticket flow.
- **Caught by tests on their first run:** the never-raise wrapper bug, RMT-R6's wrong citation, and
  a deadline landing on a Sunday.
- **Not done:** MCP Inspector screenshots; the stdio discovery test and `/health` show the same.

### Phase 4: agent (2026-12-14)
- **What AI did:** MCP client with a reconnect supervisor, agent loop, schema conversion, system
  prompt, pre-check, guardrails, confirmation flow, trace log, failure handling.
- **Provider decisions:** Groq's free limits measured (8,000 tokens/min, 100 requests/day) → OpenRouter;
  free Nemotron too slow (43–58 s) → paid gpt-oss-120b (~$0.0014 a question), key capped at $3.
- **Live runs drove the guardrails:** skipped retrieval, odd citation formats, an invented phone
  number, self-written tickets, wrong weekdays (table above).

### Phases 5–6: web app, CI, deploy (2026-12-14 – 15)
- **What AI did:** FastAPI app, the static page (contrast by calculation, keyboard checked in
  Chrome), CI workflow, `render.yaml`, memory in `/health`.
- **Checked:** the CI workflow rehearsed in a clean copy with no `.env` before pushing; memory
  measured on Render (450 MB peak of 512).
- **Done by the owner:** creating the Render service, entering the key, adding the deploy-hook secret.

### Phase 7: evaluation (2026-12-15 – 16)
- **What AI did:** the 26-item eval set, runner, metrics, judge, runs, fixes, comparisons, latency
  bench, chunk-size comparison.
- **Checked:** gold facts found in the indexed text, workflow gold from the real tools; the owner
  re-marked 5 judge verdicts (3 of 5 agreed; the judge was stricter in both disagreements).
- **Decided by the owner:** leave S01's extra escalation; fix groundedness rather than report it
  below target; drop the balance rule when it broke another workflow; report the final three
  runs as they came out.

### Phase 8: docs (2026-12-16)
- **What AI did:** design-and-evaluation.md, README, these notes.
- **Caught while writing:** three spec items not built (numbered sources, Makefile, HTTP
  transport) and an explainer overstating one; an overstated reason for the groundedness score,
  corrected after reading the judge's verdicts.

### Groundedness fix (2026-12-16)
- **What AI did:** the three-vote judge with the agent's context, re-judging saved runs, the
  "Staying grounded" prompt section, the two citation-check fixes, five sets of three runs, and re-judging three earlier runs.
- **Checked:** each change by three runs against the same re-judged baseline (82%); the final
  set run once and reported as is (93%, range 90–95). Model spend about $1.
