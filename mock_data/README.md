# mock_data/

> **Synthetic.** Every person, number and ticket here is made up for a course project. Harborlight
> Analytics does not exist. Each JSON file carries `"_synthetic": true`.

The MCP server's data tools read these files. Values are as of `REFERENCE_DATE` (2027-01-06).

**Don't edit by hand.** Change the facts in [`docs/FACT_SHEET.md`](../docs/FACT_SHEET.md), then the
persona tables in [`scripts/build_mock_data.py`](../scripts/build_mock_data.py), and run:

```
python scripts/build_mock_data.py          # regenerate (validates against the fact sheet first)
python scripts/build_mock_data.py --check  # fails if these files are out of date (for CI)
```

| File | Contents | Used by |
|---|---|---|
| `employees.json` | 20 employees: role, manager, office, location, employment type, start date, intro-period end, remote status, work authorization, temporary work location, work-abroad trips | `lookup_employee_profile`, `check_policy_compliance` |
| `pto_balances.csv` | Per employee: entitlement, monthly rate, carryover (expires 31 Mar), 2027 credit, used, pending, **available**, cap, first usable date, sick days, floating holidays. Contractors: `eligible=false` | `check_pto_balance`, `check_policy_compliance` |
| `benefits.json` | Eligibility, coverage start, enrollment window and status, medical/dental/vision elections, HSA, 401(k) contribution and match, dependents, qualifying life events | `lookup_benefits_status` |
| `offices.json` | Offices, payroll-registered states, approved and restricted countries, work-abroad limits and notice periods | `check_policy_compliance` |
| `holidays.json` | 2026 and 2027 company holidays (observed dates), floating-holiday rules | `check_policy_compliance` (business-day counts) |
| `tickets.json` | Seed HR tickets `HR-1001`…`HR-1005` and the next ticket number. New mock tickets go to `runtime/` (git-ignored), never here | `create_mock_hr_ticket` |

`available_days = carryover_days + credited_2027_days - used_days - pending_days`
