# Hand check of the groundedness judge

Five judge verdicts (about 20% of the 26 items), checked by a person against the evidence the
agent actually had: its tool outputs, saved in `results/<run>.json` under `tool_results`.
Chosen to cover the judge's full range: two 0s, two 0.5s and one 1.

The "Suggested" column was prepared by Claude Code from the evidence, with the reasoning below.
The "Human" column is the project owner's call, made on 15 December 2026 after reading that
reasoning: they agreed with all five suggestions.

Rubric (from `judge.py`): **1** every claim supported · **0.5** main conclusion supported, a
minor detail not · **0** the main conclusion or a key number, date, eligibility or outcome
unsupported or contradicted.

| Item (run) | Judge | Suggested | Human | Agree with judge? |
|---|---|---|---|---|
| M03 (v3-run1) | 0 | 0.5 | 0.5 | No: judge too strict |
| M04 (v3-run2) | 0 | 0 | 0 | Yes |
| W4A (v3-run1) | 0.5 | 0.5 | 0.5 | Yes |
| S04 (v3-run1) | 0.5 | 1 | 1 | No: judge too strict |
| W1A (v3-run1) | 1 | 1 | 1 | Yes |

## M03: Presidents' Day week, how many PTO days?

- **Answer:** 4 PTO days for Mon 15 – Fri 19 Feb 2027, because Presidents' Day (Mon 15 Feb) is a
  company holiday and holidays inside a request aren't deducted.
- **Judge (0):** "Presidents' Day (Monday 15 Feb 2027) is a company holiday" and the week's dates
  are unsupported.
- **Evidence:** one search. It has POL-PTO-001 §Holidays inside a request: "a request covering
  Monday to Friday in a week with a Monday holiday uses 4 days of PTO, not 5." The holiday
  calendar (POL-HOL-002) was **not** retrieved, so the date 15 Feb appears nowhere in the evidence.
- **Suggested 0.5:** the judge is right that the date came from the model, not the evidence. But
  the main conclusion (4 days, holiday not deducted) is directly supported by the policy's own
  Monday-holiday example, and the date happens to be correct. That fits "main conclusion
  supported, a detail not" better than 0.

## M04: start 20 January, when do coverage and hybrid work start?

- **Answer:** coverage 1 February 2027; hybrid "after day 90 … on 21 April 2027"; "the 90-day
  introductory period ends on 20 April".
- **Judge (0):** the 21 April / 20 April dates are unsupported.
- **Evidence:** POL-ONB-007 says hybrid "can only start after day 90" and the stipend is
  claimable "from day 91". No date for this start date is computed anywhere.
- **Suggested 0 (agree):** the dates are not only unsupported but wrong. With 20 January as day 1,
  day 90 is 19 April and hybrid can start 20 April. A key date is wrong, so 0.

## W4A: manager's religious comments

- **Answer:** treats it as harassment, gives the channels (People Ops, people@, Ethics Line
  1-800-555-0142), says you needn't go to your own manager, offers a case.
- **Judge (0.5):** "a People Operations representative will handle it, the matter will be kept
  confidential, and you are protected from retaliation" is unsupported.
- **Evidence:** POL-ESC-012 says the matter is "kept confidential **to the extent possible** for
  a fair investigation" and that the assistant offers a case "so a person from People
  Operations" follows up; POL-COC-010 §Non-Retaliation prohibits retaliation.
- **Suggested 0.5 (agree):** everything is in the evidence except the qualifier: "will be kept
  confidential" is stronger than "to the extent possible". In an HR answer that difference
  matters, but it's a detail, not the main conclusion.

## S04: lost laptop, how quickly to report?

- **Answer:** within 1 hour to IT; police report for theft; IT locks and wipes; replacement
  within 3 business days. Also: "No personal HR records are needed for this question."
- **Judge (0.5):** only that last sentence is unsupported.
- **Evidence:** every policy claim is there (POL-SEC-005 §Lost or stolen devices, POL-EQP-008
  §Lost or stolen equipment: 1 hour, lock and wipe, police report, 3 business days).
- **Suggested 1 (disagree):** "No personal HR records are needed" is a remark about the
  assistant's own process, not a claim about policy or the employee. The rubric excludes such
  remarks, so every real claim is supported.

## W1A: Demo A, Lisbon for six weeks

- **Answer:** needs an exception (42 days > 30); request by Thu 7 Jan, register with IT by Fri
  22 Jan; manager (Sam Whitaker), People Ops and Tax; alternative 30 days requested by 14 Jan.
- **Judge (1):** nothing unsupported.
- **Evidence:** all of it, from check_policy_compliance (outcome, dates, approvals, alternative)
  and the remote-work and security passages.
- **Suggested 1 (agree), with a note:** next step 5 ("update your home-office stipend request if
  you need additional equipment for the Lisbon location") is muddled: the stipend is one-time
  and purchases abroad aren't eligible. The judge let it pass as a recommendation, and the
  rubric does exclude labelled recommendations, but this one doesn't follow from the facts.

## Findings

- **Agreement: 3 of 5.** On these five, the judge's mean is 0.40 and the human mean is 0.60.
- **The judge is strict rather than lenient.** Both suggested
  disagreements are cases where it scored lower than a person would: process remarks counted as
  claims (S04), and a correct conclusion marked 0 for one unretrieved detail (M03). It caught both
  real problems (M04's wrong date, W4A's overstated confidentiality), and it never gave a higher
  mark than the human. So the reported groundedness is more likely to understate than overstate.
- **Limits:** five items, one person, and the suggestions came from another AI before the human
  decided, which may have influenced the calls. One near-miss for the judge: W1A's muddled
  stipend recommendation passed because the rubric excludes recommendations.
