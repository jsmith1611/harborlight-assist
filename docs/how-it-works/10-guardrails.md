# 10. Guardrails: rules checked in code

**Code:** [`agent/guardrails.py`](../../agent/guardrails.py), wired into
[`agent/loop.py`](../../agent/loop.py) · **Tests:**
[`tests/test_guardrails.py`](../../tests/test_guardrails.py)

The system prompt (page 9) *asks* the model to behave. The guardrails *check*, in code, so they
hold whatever the model does, including when a prompt injection talks it into something. Every
time one fires, the trace gets a `guardrail` step, so it is visible in the UI and the logs.

| Guardrail | When it runs | What it does |
|---|---|---|
| Ticket gate | every ticket call | forces a preview; the token never reaches the model (page 8) |
| Tool-call limit | every tool call | at most 8 per question (page 8) |
| Retrieve before answering | final answer | sends the model back once if it answers from policy without retrieved text (page 9) |
| **Own records only** | every tool call | refuses a call with another employee's ID |
| **Citation check** | final answer | repairs citation format, removes citations no tool result supports |

## Own records only

The user chooses who they are in the app (there is no real login, a documented limitation). A
tool call whose `employee_id` is not that ID is refused **before it reaches the MCP server**, and
the model gets the reason ("other employees' records are private"). With no employee selected,
employee tools are refused and the model is told to answer only the general policy.

Live, asking as E1007 for "E1004's PTO balance" was already refused by the model itself, because
of the prompt rule. The code check is the backstop for when it isn't, which the tests force.

## The citation check

Every tool returns citations in one form, `[POL-PTO-001 §Requesting PTO › Notice and approval]`,
in a `citation` field or a `policy_refs` list. After the final answer:

1. **Collect what the tools returned this turn.** Search results, retrieved sections, compliance
   rules, `policy_refs`. Not the outline from `get_policy_section`: it lists headings only, so
   those sections were not read.
2. **Repair the format.** gpt-oss-120b, seen live, writes `【[POL-…]】`, `【POL-…】`, and IDs with
   look-alike hyphens (`POL‑SEC‑005`, U+2011). These become the plain form.
3. **Remove what isn't a policy citation**: `【check_policy_compliance】`,
   `[check_policy_compliance alternatives]`, `【RMT‑R4】` (a rule ID). All seen live.
4. **Keep a citation only if a tool returned that section, or its parent or child.** Having
   read "Accrual › Carryover", citing "Accrual" is fair. Anything else is removed.

The removed citations go into the trace and into `AgentResult.citations_removed`, which the
evaluation uses for the citation-accuracy metric.

**Alternatives considered:**
- *Send the answer back to the model to fix its citations.* Costs another call (2–15 s), and
  the model may repeat the mistake. Removing is instant and certain; the trace records it.
- *Mark the statement instead of removing the citation*, e.g. "(unverified)". Noisier for the
  user. Possible later if the eval shows many removals.

**A bug the live test caught:** the first version only repaired `【[…]】`. When the model wrote
`【POL-…】` instead, *valid* citations were removed, leaving an answer with none. The fix and a
test for that exact form came from that run. The lesson for the demo: format repair must run
before the check, and each live format seen gets a test.

## How to show it in the demo

Show a trace with a `guardrail` step, e.g. after asking for someone else's balance with the code
check (the test `test_the_loop_refuses_another_employee_without_calling_the_tool` shows the call
never reaches the server). Then show `tests/test_guardrails.py`: each odd citation form in it was
seen from the real model.
