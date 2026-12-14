# Step 6: The compliance rule engine: policy checks computed in code

**In one sentence:** `check_policy_compliance` takes a request (PTO dates, a stay abroad, or an
expense), checks it against 16 rules taken from the policies, and returns pass or fail for each
rule with its policy citation. It also returns an overall outcome, the approvals needed, the
deadlines and any alternatives, all computed in code rather than by the LLM.

Code: [`mcp_server/compliance.py`](../../mcp_server/compliance.py) (the rules) ·
[`mcp_server/business_days.py`](../../mcp_server/business_days.py) (the calendar) · tests:
[`tests/test_compliance.py`](../../tests/test_compliance.py) · rule list:
[`FACT_SHEET.md` §15](../FACT_SHEET.md)

## Why rules in code, not in the prompt

The two demo tasks hinge on questions like "how many business days of notice is Wed 6 Jan to Mon
1 Feb, with MLK Day in between?" and "how many days abroad in the 12 months up to 14 March?".
Language models are unreliable at exactly this: counting dates, skipping holidays, rolling
windows. So the work is split:

| The LLM decides | The code computes |
|---|---|
| which check to run, and pulls dates and country out of the user's words | business-day notice, holidays skipped |
| how to explain the result in plain English | PTO balance after the request, carryover first |
| what to do next (draft an email, offer a ticket) | days abroad in a rolling 12 months, earlier trips included |
| | which approvals and deadlines apply |

The same request always gets the same answer, and every number in the final reply can be traced
to a rule. The tool description tells the LLM: *"Use these numbers and dates as given: do not
recompute them."*

## Input

```json
{"employee_id": "E1004",
 "request_type": "remote_work",
 "details": {"start_date": "2027-02-01", "end_date": "2027-03-14", "country": "Portugal"}}
```

`details` is one flat object of optional fields: dates, country, expense type, amount and so on.
The code checks that the fields each request type needs are present. If any are missing, it
returns `INVALID_ARGS` naming them ("expense needs: amount_usd, expense_date"). I chose a flat
object over a different schema per request type because a simpler schema is easier for the LLM to
fill in correctly.

`requested_on` defaults to "today", the reference date **Wed 2027-01-06**.

## The 16 rules

| Rules | Checks |
|---|---|
| **PTO-R1…R5** | earns PTO (not a contractor); past day 31; enough balance (business days, holidays excluded); notice 3 / 10 / 20 business days by length; over 10 days needs the department head |
| **RMT-R1…R7** | intro period done; full- or part-time (not intern or contractor); approved country (not restricted); ≤ 30 days in a rolling 12 months, else exception; ≤ 90 days hard limit; notice 10 business days, or 15 for an exception; register with IT 5 business days before (advisory) |
| **EXP-R1…R4** | claimed within 30 days; receipt from $25 (not for per diem); lodging $250 / $300 a night, meals $75 / $100 a day; home-office stipend conditions |

Each rule result has a **status**:

| Status | Meaning |
|---|---|
| `pass` | meets the rule |
| `fail` | doesn't. Each rule says how serious that is (below) |
| `advisory` | nothing to fail, but something to do (register with IT; department-head approval) |
| `not_applicable` | doesn't apply (receipts for per diem; R2–R5 for a contractor) |

The **outcome** is the worst failure:

| Outcome | When | Example |
|---|---|---|
| `allowed` | everything passes | Demo B |
| `needs_exception` | possible with extra approval | 31–90 days abroad, late claim, short PTO notice (manager may waive in an emergency) |
| `not_allowed` | a hard limit | restricted country, more than 90 days, contractor PTO, not enough balance |

## Demo A, rule by rule (matches the fact sheet's gold answer)

E1004, Lisbon, Mon 1 Feb to Sun 14 Mar 2027, asked on Wed 6 Jan:

| Rule | Status | Detail (from the tool) |
|---|---|---|
| RMT-R1 | pass | Introductory period ended 2022-09-10 |
| RMT-R2 | pass | Full-time employees may work abroad |
| RMT-R3 | pass | Portugal is an approved country |
| RMT-R4 | **fail → needs_exception** | 42 days in the 12 months to 2027-03-14, over the 30-day standard limit |
| RMT-R5 | pass | within the 90-day hard limit |
| RMT-R6 | pass | 16 business days of notice; an exception needs 15. Request by **2027-01-07** |
| RMT-R7 | advisory | Register the trip with IT by **2027-01-22** |

Approvals: Manager Sam Whitaker (E1006), People Operations, Tax review. Alternative: *"Shorten the
stay to 30 days (2027-02-01 to 2027-03-02): standard approval, request in Harbor HR by
2027-01-14."*

**Demo B** (E1007, Wed 13 to Fri 15 Jan): `allowed`. 3 business days, 4 days of notice
(3 needed), 6.67 available and 3.67 left after, carryover used first. Approver: Casey Morgan.

## The calendar

`business_days.py` defines a business day as Monday to Friday and not a company holiday, using the
observed dates in `mock_data/holidays.json`.

- **Notice** counts business days strictly *after* the request date and strictly *before* the first
  day away. Wed 6 Jan → Wed 13 Jan = 4 (Thu, Fri, Mon, Tue).
- **"Request by"** deadlines walk back from the start date and then land on a business day. The IT
  deadline for a Monday 1 Feb start is Fri 22 Jan, not Sun 24 Jan. That was a bug, caught by
  checking against the fact sheet.
- **Rolling 12 months** for work abroad is the 365 days ending on the trip's last day. Earlier
  stays inside that window count, including an unapproved stay that's still going (E1012 in
  Brazil, counted up to today).
- Dates outside the holiday file (2026–2027) are rejected rather than counted without holidays.

## Every rule is grounded in the policy text

Each rule cites a section, e.g. `[POL-RMT-003 §International Remote Work › How long you can work
abroad]`. A test fetches every cited section and checks it actually states the rule's key fact, for
example that the RMT-R6 section contains "15 business days".

That test caught a wrong citation on its first run: RMT-R6 (notice) pointed at "Requesting work from
abroad", which says nothing about 10 or 15 days. The notice table is in "How long you can work
abroad". The fact sheet's rule table now lists these exact heading paths too.

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| Deterministic rules in code | Date arithmetic is where LLMs fail. Results are reproducible and testable | Let the LLM read the policy and decide: unreliable, untestable |
| Rule IDs with citations | Every claim in the answer traces to a rule and a policy section | Free-text reasons |
| Four statuses + three outcomes | Separates "fix it with an approval" from "can't be done" | Pass/fail only: Demo A would just say "fail" |
| Flat `details` object | Simple schema for the LLM; the code checks required fields | A discriminated union per request type: stricter schema, harder for the LLM |
| Deadlines and alternatives in the result | The agent can give concrete next steps without computing dates | Agent computes them: error-prone |
| Policy numbers as named constants | One place to change, e.g. `LODGING_CAP` | Numbers scattered through the checks |
| Domestic US "remote_work" → R3–R7 not applicable | It's a valid question with a different rule (20 business days a year) | Rejecting it as invalid |

**Limitations to mention:**
- Half-day PTO isn't modelled. Every requested business day counts as 1.
- The department head isn't resolved to a person.
- The stipend's "already used" amount comes from the request, because the mock data doesn't track it.
- Per-trip expense totals (several nights) are checked per night or per day, not as a total.

## How we know it works

`pytest tests/test_compliance.py` (55 tests):
- **Calendar:** notice counts (4 and 16 for the demos), deadlines on business days, the two notice
  helpers agree for 3, 5, 10, 15 and 20 days, and out-of-range dates are rejected.
- **Demos A and B:** every rule's status, deadlines, approvals and the alternative, exactly as in
  the fact sheet.
- **PTO:** holidays not counted, contractor, intern before day 31, not enough balance (suggests
  unpaid leave), short notice (needs an exception), over 10 days (department head, 20 days' notice).
- **Abroad:** earlier stays count (E1015: 20 + 15 = 35), an open unapproved stay counts up to
  today, restricted and unlisted countries, over 90 days, intern and new hire, short notice
  (suggests the earliest valid start), a US location treated as domestic.
- **Expenses:** lodging over cap, meals over per diem with no receipt needed, late claim plus
  missing receipt, under $25, stipend eligible ($180 left) and ineligible (all four reasons listed).
- **Bad input:** seven kinds of missing or contradictory details, and an unknown employee.
- **Grounding:** all 16 rules cite a real section that states the rule.

`tests/test_mcp_server.py` also runs Demo A over the real stdio protocol, to check that dates make
the round trip through JSON.

## Showing it in the demo

In the app, the trace panel (Phase 5) shows the `check_policy_compliance` call with its arguments
and the rule table. Talking points:
1. "The model decides *what* to check. The code does the counting: business days, holidays, the
   rolling 12-month window. Models are bad at date arithmetic, so we don't ask them to do it."
2. "Every rule cites the policy section it comes from, and a test proves each section really says
   that."
3. "Demo A fails one rule, the 30-day limit, and the outcome is *needs exception*, not just *no*.
   So the agent can tell Jordan exactly how to get it approved and by when."
