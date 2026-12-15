# 12. The confirmation flow: only a person's click creates a ticket

**Code:** [`agent/actions.py`](../../agent/actions.py) (pending actions), the ticket gate in
[`agent/loop.py`](../../agent/loop.py), the token check in
[`mcp_server/action_tools.py`](../../mcp_server/action_tools.py) · **Tests:**
[`tests/test_actions.py`](../../tests/test_actions.py),
[`tests/test_agent_demo_b.py`](../../tests/test_agent_demo_b.py)

## End to end

```
1. LLM calls create_mock_hr_ticket ──► loop forces confirm=false ──► server returns a preview
                                                                      + a single-use token
2. loop takes the token out of the result (the LLM never sees it) ──► AgentResult.pending_action
3. app stores it in PendingActions ──► the browser gets only a random action_id
4. user clicks Confirm ──► PendingActions.confirm(action_id, employee_id)
       checks: exists? same employee? not expired? (then it is used up)
       sends confirm=true + the token + the exact previewed fields
5. server checks the token and that the fields are identical ──► saves HR-1006 (mock)
```

Three layers, each enough on its own to stop the LLM creating a ticket:

| Layer | Where | What it stops |
|---|---|---|
| Ticket gate | `loop.py` | any LLM call is forced to `confirm=false`; the token is hidden from it |
| Pending actions | `actions.py` | only the Confirm button path sends `confirm=true`; one use; own employee only; 600 s |
| Token check | MCP server | a create needs a live token *and* the same fields as the preview |

**Stricter than the spec, on purpose.** SPEC R-4.5 allows confirming when "the user's latest
message confirms". Here only the button does. Typing "yes, create it" gets a fresh preview to
confirm. Reasons: a chat message can be a pasted or injected text, a button click can't; and
"only the button creates tickets" is one sentence to explain and to test.

**Details:**
- Someone else's `action_id` behaves exactly like a missing one (`not_found`), so it doesn't
  reveal that the action exists, and the owner can still use it.
- The token is kept out of the trace and logs as well (`args` show `confirm: true` only).
- Pending actions live in memory. A restart drops them; the user just asks again. Fine for one
  app process (documented limitation).
- From the command line, `python -m agent "..." --employee E1007` asks "Create this mock ticket?
  [y/N]" when there is a preview, standing in for the buttons. `input()` runs in a thread so the
  MCP connection's supervisor keeps running while it waits.

## Found while testing it live

Asked for "an email to my manager and a ticket", gpt-oss-120b **wrote both itself** inside the
answer, including a fake "ticket preview", and called neither tool. It also wrote "Saturday 7
January 2027" (a Thursday). Two fixes, following the same pattern as the other guardrails:

- **Requested actions use the tools** (code). The pre-check now also returns `actions`
  (`email`, `ticket`). If the final answer arrives without the matching tool having run, the loop
  sends the model back once: "The user asked for an email draft. Call draft_hr_email now…".
  Skipped when the compliance check says `not_allowed`, and it fires once at most.
- **Weekdays from code.** Compliance deadlines now carry `day: "Thursday 7 January 2027"`,
  computed on the server, and the prompt says to copy dates, never to work out a weekday.

After the fixes, the same request called every tool (search, balance, compliance, profile, email
draft, ticket preview), and Confirm created HR-1006; a second Confirm was refused.

## How to show it in the demo

Run Demo B with "...draft an email to my manager and open a ticket". Show the preview, click
Confirm, show HR-1006 in `runtime/tickets.json`, then click Confirm again (refused). Point at the
trace: the ticket call in the agent's turn has `confirm: false`.
