"""Generate mock_data/ from the personas and rules in docs/FACT_SHEET.md.

Usage:  python scripts/build_mock_data.py          # write files
        python scripts/build_mock_data.py --check  # fail if committed files are out of date

Persona facts are typed in once below. Everything derived from a rule (PTO credits, holiday
dates, benefit dates, 401(k) match) is computed, then validated against the fact sheet.
All data is synthetic.
"""

# ruff: noqa: E501  (persona tables are kept one row per line for readability)
from __future__ import annotations

import csv
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "mock_data"
AS_OF = date(2027, 1, 6)  # REFERENCE_DATE
SYNTHETIC = (
    "Synthetic data for a course project. Harborlight Analytics and these people are fictional."
)

# --- Company constants (FACT_SHEET §1, §5) -------------------------------------------------
PAYROLL_STATES = ["ME", "MA", "NH", "NY", "TX", "CO", "WA", "CA", "IL", "NC"]
APPROVED_COUNTRIES = {
    "CA": "Canada",
    "MX": "Mexico",
    "GB": "United Kingdom",
    "IE": "Ireland",
    "PT": "Portugal",
    "ES": "Spain",
    "FR": "France",
    "DE": "Germany",
    "NL": "Netherlands",
    "JP": "Japan",
    "AU": "Australia",
    "NZ": "New Zealand",
}
RESTRICTED_COUNTRIES = {
    "CU": "Cuba",
    "IR": "Iran",
    "KP": "North Korea",
    "RU": "Russia",
    "SY": "Syria",
    "BY": "Belarus",
}

# --- Personas (FACT_SHEET §16) ---------------------------------------------------------------
# type: full_time | part_time | contractor | intern
# c/o = PTO carried over from 2026; used/pending = 2027 PTO days.
# fmt: off
P = [
    # id, name, title, dept, mgr, office, city, state, type, fte, start, status, flsa, c/o, used, pending
    ('E1001', 'Evelyn Marsh', 'Chief Executive Officer', 'Executive', None, 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2018-03-01', 'hybrid', 'exempt', 5.0, 0, 0),
    ('E1002', 'Dana Okafor', 'Chief People Officer', 'People Operations', 'E1001', 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2019-05-06', 'hybrid', 'exempt', 3.5, 0, 0),
    ('E1003', 'Ravi Castellanos', 'VP Engineering', 'Engineering', 'E1001', 'AUS', 'Austin', 'TX', 'full_time', 1.0, '2019-09-16', 'hybrid', 'exempt', 2.0, 0, 0),
    ('E1004', 'Jordan Avery', 'Senior Software Engineer', 'Engineering', 'E1006', 'AUS', 'Austin', 'TX', 'full_time', 1.0, '2022-06-13', 'hybrid', 'exempt', 4.0, 0, 0),
    ('E1005', 'Lena Hartwell', 'HR Business Partner', 'People Operations', 'E1002', 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2021-02-01', 'hybrid', 'exempt', 4.5, 0, 0),
    ('E1006', 'Sam Whitaker', 'Engineering Manager', 'Engineering', 'E1003', 'AUS', 'Austin', 'TX', 'full_time', 1.0, '2020-08-03', 'hybrid', 'exempt', 1.0, 0, 0),
    ('E1007', 'Riley Chen', 'Marketing Specialist', 'Marketing', 'E1008', 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2024-09-03', 'hybrid', 'exempt', 5.0, 0, 0),
    ('E1008', 'Casey Morgan', 'Director of Marketing', 'Marketing', 'E1001', 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2020-01-13', 'onsite', 'exempt', 5.0, 0, 0),
    ('E1009', 'Alex Romero', 'Contract Data Engineer', 'Engineering', 'E1006', None, 'Denver', 'CO', 'contractor', 1.0, '2026-10-05', 'remote', 'n/a', 0, 0, 0),
    ('E1010', 'Jamie Patel', 'Software Engineer', 'Engineering', 'E1006', 'AUS', 'Austin', 'TX', 'full_time', 1.0, '2026-12-14', 'onsite', 'exempt', 1.25, 0, 0),
    ('E1011', 'Chris Delgado', 'Account Executive', 'Sales', 'E1012', None, 'Raleigh', 'NC', 'full_time', 1.0, '2025-04-17', 'remote', 'exempt', 0.25, 0, 0),
    ('E1012', 'Morgan Lee', 'Sales Manager', 'Sales', 'E1001', None, 'Seattle', 'WA', 'full_time', 1.0, '2021-07-12', 'remote', 'exempt', 3.0, 0, 0),
    ('E1013', 'Robin Asante', 'Recruiting Coordinator', 'People Operations', 'E1005', 'PWM', 'Portland', 'ME', 'part_time', 0.6, '2025-03-03', 'hybrid', 'non_exempt', 3.0, 0, 0),
    ('E1014', 'Kai Morales', 'Software Engineering Intern', 'Engineering', 'E1006', 'AUS', 'Austin', 'TX', 'intern', 1.0, '2027-01-04', 'onsite', 'non_exempt', 0, 0, 0),
    ('E1015', 'Taylor Brooks', 'Data Scientist', 'Data', 'E1003', 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2023-08-21', 'hybrid', 'exempt', 2.5, 0, 0),
    ('E1016', 'Noor Haddad', 'Customer Success Manager', 'Customer Success', 'E1017', 'AUS', 'Austin', 'TX', 'full_time', 1.0, '2024-02-05', 'hybrid', 'exempt', 5.0, 0, 2.0),
    ('E1017', 'Elena Vasquez', 'Director of Customer Success', 'Customer Success', 'E1001', 'AUS', 'Austin', 'TX', 'full_time', 1.0, '2019-11-04', 'hybrid', 'exempt', 4.0, 0, 0),
    ('E1018', 'Marcus Bell', 'Finance Manager', 'Finance', 'E1001', 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2021-10-18', 'onsite', 'exempt', 0.0, 0, 0),
    ('E1019', 'Hana Kobayashi', 'IT Systems Administrator', 'IT', 'E1003', 'PWM', 'Portland', 'ME', 'full_time', 1.0, '2022-03-14', 'onsite', 'exempt', 3.0, 0, 0),
    ('E1020', 'Owen Fitzgerald', 'Product Manager', 'Product', 'E1003', None, 'Boulder', 'CO', 'full_time', 1.0, '2023-01-09', 'remote', 'exempt', 5.0, 1.0, 0),
]
# fmt: on

WORK_AUTH = {"E1009": "n/a (contractor)"}  # everyone else: us_citizen or permanent_resident
PERMANENT_RESIDENTS = {"E1003", "E1015", "E1019"}
END_DATES = {"E1014": "2027-06-25"}
TEMP_LOCATION = {
    "E1012": {
        "country": "BR",
        "country_name": "Brazil",
        "city": "Florianopolis",
        "since": "2026-12-28",
        "approved": False,
    }
}
ABROAD_TRIPS = {  # past approved work-from-abroad trips (inclusive dates)
    "E1015": [
        {"country": "ES", "start_date": "2026-08-03", "end_date": "2026-08-22", "approved": True}
    ],
    "E1012": [{"country": "BR", "start_date": "2026-12-28", "end_date": None, "approved": False}],
}

# Benefits elections. tier: employee_only | employee_spouse | employee_children | family
# fmt: off
BEN = {
    # id: (medical, med_tier, dental_tier, vision_tier, dependents, 401k_pct)
    'E1001': ('Harbor PPO', 'family', 'family', 'family', 3, 6),
    'E1002': ('Harbor PPO', 'employee_spouse', 'employee_spouse', 'employee_spouse', 1, 5),
    'E1003': ('Harbor HDHP', 'family', 'family', 'family', 2, 5),
    'E1004': ('Harbor HDHP', 'employee_only', 'employee_only', 'employee_only', 0, 5),
    'E1005': ('Harbor PPO', 'employee_children', 'employee_children', 'waived', 2, 4),
    'E1006': ('Harbor PPO', 'family', 'family', 'family', 3, 5),
    'E1007': ('Harbor HDHP', 'employee_only', 'employee_only', 'waived', 0, 3),
    'E1008': ('Harbor PPO', 'employee_spouse', 'employee_spouse', 'employee_spouse', 1, 6),
    'E1010': (None, None, None, None, 0, 0),
    'E1011': ('Harbor PPO', 'employee_only', 'employee_only', 'employee_only', 0, 2),
    'E1012': ('Harbor PPO', 'employee_spouse', 'employee_spouse', 'waived', 1, 5),
    'E1013': ('not_eligible', None, 'employee_only', 'employee_only', 0, 4),
    'E1015': ('Harbor HDHP', 'employee_only', 'employee_only', 'employee_only', 0, 5),
    'E1016': ('Harbor PPO', 'employee_children', 'employee_children', 'employee_children', 1, 4),
    'E1017': ('Harbor PPO', 'family', 'family', 'family', 2, 6),
    'E1018': ('waived', None, 'employee_only', 'waived', 0, 5),
    'E1019': ('Harbor HDHP', 'employee_spouse', 'employee_spouse', 'employee_spouse', 1, 3),
    'E1020': ('Harbor HDHP', 'family', 'family', 'family', 2, 5),
}
# fmt: on
LIFE_EVENTS = {"E1006": {"type": "birth", "event_date": "2026-12-20"}}

# fmt: off
SEED_TICKETS = [
    ('HR-1001', 'E1016', 'pto', 'PTO request 2027-01-28 to 2027-01-29 awaiting manager approval', 'normal', 'open', '2027-01-04'),
    ('HR-1002', 'E1020', 'equipment', 'Replacement charger for company laptop', 'low', 'resolved', '2026-12-15'),
    ('HR-1003', 'E1018', 'payroll', 'Question about W-2 delivery date', 'normal', 'resolved', '2026-12-28'),
    ('HR-1004', 'E1006', 'benefits', 'Add newborn to medical, dental and vision (birth 2026-12-20)', 'high', 'in_progress', '2027-01-05'),
    ('HR-1005', 'E1013', 'payroll', 'Overtime hours missing from 2026-12-31 paycheck', 'high', 'in_progress', '2027-01-04'),
]
# fmt: on


# --- Rules -----------------------------------------------------------------------------------
def d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def years(start: date, on: date) -> float:
    return (on - start).days / 365.25


def pto_tier(etype: str, start: date) -> float:
    """Annual PTO days before FTE proration (FACT_SHEET §3)."""
    if etype == "contractor":
        return 0.0
    if etype == "intern":
        return 6.0  # 0.5/month
    y = years(start, AS_OF.replace(day=1))
    return 15.0 if y < 2 else 20.0 if y < 5 else 25.0


def nth_weekday(y: int, m: int, wd: int, n: int) -> date:
    if n > 0:
        first = date(y, m, 1)
        return first + timedelta((wd - first.weekday()) % 7 + 7 * (n - 1))
    last = date(y, m + 1, 1) - timedelta(1)
    return last - timedelta((last.weekday() - wd) % 7)


def observed(x: date) -> date:
    return x - timedelta(1) if x.weekday() == 5 else x + timedelta(1) if x.weekday() == 6 else x


def holidays(y: int) -> list[dict]:
    xmas = observed(date(y, 12, 25))
    eve = date(y, 12, 24)
    if eve == xmas or eve.weekday() >= 5:
        eve = xmas - timedelta(1)
        while eve.weekday() >= 5:
            eve -= timedelta(1)
    rows = [
        ("New Year's Day", date(y, 1, 1), observed(date(y, 1, 1))),
        ("Martin Luther King Jr. Day", None, nth_weekday(y, 1, 0, 3)),
        ("Presidents' Day", None, nth_weekday(y, 2, 0, 3)),
        ("Memorial Day", None, nth_weekday(y, 5, 0, -1)),
        ("Juneteenth", date(y, 6, 19), observed(date(y, 6, 19))),
        ("Independence Day", date(y, 7, 4), observed(date(y, 7, 4))),
        ("Labor Day", None, nth_weekday(y, 9, 0, 1)),
        ("Thanksgiving Day", None, nth_weekday(y, 11, 3, 4)),
        ("Day after Thanksgiving", None, nth_weekday(y, 11, 3, 4) + timedelta(1)),
        ("Christmas Eve", date(y, 12, 24), eve),
        ("Christmas Day", date(y, 12, 25), xmas),
    ]
    return [
        {
            "name": n,
            "date": o.isoformat(),
            "weekday": o.strftime("%A"),
            "observed": actual is not None and actual != o,
        }
        for n, actual, o in rows
    ]


def match_401k(pct: float) -> float:
    return min(pct, 3) + 0.5 * min(max(pct - 3, 0), 2)


def first_of_next_month(x: date) -> date:
    if x.day == 1:
        return x
    return date(x.year + (x.month == 12), x.month % 12 + 1, 1)


# --- Build -----------------------------------------------------------------------------------
def build() -> dict[str, str]:
    employees, pto_rows, benefits = [], [], []
    for (
        eid,
        name,
        title,
        dept,
        mgr,
        office,
        city,
        state,
        etype,
        fte,
        start_s,
        status,
        flsa,
        carry,
        used,
        pending,
    ) in P:
        start = d(start_s)
        first, last = name.split()[0], name.split()[-1]
        employees.append(
            {
                "employee_id": eid,
                "name": name,
                "email": f"{first}.{last}@harborlight.example".lower(),
                "title": title,
                "department": dept,
                "manager_id": mgr,
                "office_id": office,
                "location": {"city": city, "state": state, "country": "US"},
                "employment_type": etype,
                "fte": fte,
                "hours_per_week": round(40 * fte),
                "flsa_status": flsa,
                "start_date": start_s,
                "end_date": END_DATES.get(eid),
                "intro_period_ends": (start + timedelta(89)).isoformat(),
                "remote_status": status,
                "work_authorization": WORK_AUTH.get(
                    eid, "permanent_resident" if eid in PERMANENT_RESIDENTS else "us_citizen"
                ),
                "temporary_work_location": TEMP_LOCATION.get(eid),
                "work_abroad_trips": ABROAD_TRIPS.get(eid, []),
            }
        )

        # PTO (FACT_SHEET §3)
        if etype == "contractor":
            pto_rows.append({"employee_id": eid, "as_of": AS_OF.isoformat(), "eligible": "false"})
        else:
            annual = pto_tier(etype, start) * (fte if etype == "part_time" else 1)
            monthly = round(annual / 12, 2)
            credited = monthly if (start < date(2027, 1, 1) or start.day <= 15) else 0.0
            available = round(carry + credited - used - pending, 2)
            sick = {"full_time": 8.0, "part_time": round(8 * fte, 1), "intern": 3.0}[etype]
            floating = {"full_time": 2, "part_time": 1, "intern": 0}[etype]
            pto_rows.append(
                {
                    "employee_id": eid,
                    "as_of": AS_OF.isoformat(),
                    "eligible": "true",
                    "annual_entitlement_days": annual,
                    "accrual_rate_per_month": monthly,
                    "carryover_days": carry,
                    "carryover_expires": "2027-03-31" if carry else "",
                    "credited_2027_days": credited,
                    "used_days": used,
                    "pending_days": pending,
                    "available_days": available,
                    "balance_cap_days": round(annual * 1.5, 2),
                    "usable_from": (start + timedelta(30)).isoformat(),
                    "sick_days_available": sick,
                    "floating_holidays_available": floating,
                }
            )

        # Benefits (FACT_SHEET §8)
        if etype in ("contractor", "intern"):
            benefits.append(
                {
                    "employee_id": eid,
                    "eligibility": "none",
                    "eligibility_reason": f"{etype.replace('_', ' ')}s are not benefits-eligible",
                    "eap": etype == "intern",
                }
            )
            continue
        med, mtier, dtier, vtier, deps, k401 = BEN[eid]
        cov_start = first_of_next_month(start)
        enroll_end = start + timedelta(30)
        hsa = None
        if med == "Harbor HDHP":
            hsa = 750 if mtier == "employee_only" else 1500
        ev = LIFE_EVENTS.get(eid)
        if ev:
            window = 60 if ev["type"] in ("birth", "adoption") else 30
            ev = {**ev, "change_window_ends": (d(ev["event_date"]) + timedelta(window)).isoformat()}
        enrolled = med is not None
        benefits.append(
            {
                "employee_id": eid,
                "eligibility": "full" if etype == "full_time" else "part_time",
                "eligibility_reason": "30+ hours/week"
                if etype == "full_time"
                else "20-29 hours/week: dental, vision, 401(k), EAP",
                "coverage_start": cov_start.isoformat(),
                "new_hire_enrollment_window_ends": enroll_end.isoformat(),
                "enrollment_status": "enrolled"
                if enrolled
                else ("open" if enroll_end >= AS_OF else "missed_window"),
                "medical": {"plan": med, "tier": mtier} if enrolled else None,
                "dental": {"tier": dtier} if enrolled else None,
                "vision": {"tier": vtier} if enrolled else None,
                "hsa_employer_contribution_usd": hsa,
                "retirement_401k": {
                    "employee_contribution_pct": k401,
                    "employer_match_pct": match_401k(k401),
                }
                if enrolled
                else None,
                "life_insurance": "1x salary, max $200,000" if etype == "full_time" else None,
                "dependents_count": deps,
                "open_enrollment": {
                    "start": "2027-11-01",
                    "end": "2027-11-15",
                    "coverage_from": "2028-01-01",
                },
                "qualifying_life_event": ev,
                "eap": True,
            }
        )

    offices = {
        "_synthetic": True,
        "_note": SYNTHETIC,
        "offices": [
            {
                "office_id": "PWM",
                "name": "Portland HQ",
                "city": "Portland",
                "state": "ME",
                "country": "US",
                "timezone": "America/New_York",
                "holiday_calendar": "US",
            },
            {
                "office_id": "AUS",
                "name": "Austin Office",
                "city": "Austin",
                "state": "TX",
                "country": "US",
                "timezone": "America/Chicago",
                "holiday_calendar": "US",
            },
        ],
        "payroll_registered_states": PAYROLL_STATES,
        "work_abroad": {
            "approved_countries": APPROVED_COUNTRIES,
            "restricted_countries": RESTRICTED_COUNTRIES,
            "standard_limit_days_rolling_12m": 30,
            "exception_max_days_rolling_12m": 90,
            "notice_business_days": {"standard": 10, "exception": 15},
            "it_registration_business_days": 5,
        },
        "core_hours": "10:00-15:00 America/New_York",
    }
    hol = {
        "_synthetic": True,
        "_note": SYNTHETIC,
        "calendar": "US",
        "floating_holidays": {
            "full_time": 2,
            "part_time": 1,
            "notice_business_days": 3,
            "carryover": False,
        },
        "years": {str(y): holidays(y) for y in (2026, 2027)},
    }
    tickets = {
        "_synthetic": True,
        "_note": SYNTHETIC + " New mock tickets are written to runtime/, not here.",
        "next_ticket_number": 1006,
        "tickets": [
            {
                "ticket_id": t,
                "employee_id": e,
                "category": c,
                "summary": s,
                "priority": p,
                "status": st,
                "created_at": cr,
                "assigned_to": "E1005",
            }
            for t, e, c, s, p, st, cr in SEED_TICKETS
        ],
    }

    csv_buf = io.StringIO()
    cols = list(next(r for r in pto_rows if r["eligible"] == "true"))
    w = csv.DictWriter(csv_buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    w.writerows(pto_rows)

    def j(obj) -> str:
        return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"

    files = {
        "employees.json": j(
            {
                "_synthetic": True,
                "_note": SYNTHETIC,
                "as_of": AS_OF.isoformat(),
                "employees": employees,
            }
        ),
        "pto_balances.csv": csv_buf.getvalue(),
        "benefits.json": j(
            {
                "_synthetic": True,
                "_note": SYNTHETIC,
                "as_of": AS_OF.isoformat(),
                "benefits": benefits,
            }
        ),
        "offices.json": j(offices),
        "holidays.json": j(hol),
        "tickets.json": j(tickets),
    }
    validate(employees, pto_rows, benefits, hol)
    return files


# --- Validation against FACT_SHEET.md --------------------------------------------------------
def validate(employees, pto_rows, benefits, hol) -> None:
    ids = {e["employee_id"] for e in employees}
    by_id = {e["employee_id"]: e for e in employees}
    pto = {r["employee_id"]: r for r in pto_rows}
    ben = {b["employee_id"]: b for b in benefits}
    errors = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            errors.append(msg)

    check(len(ids) == len(employees) == 20, "expected 20 unique employees")
    for e in employees:
        m = e["manager_id"]
        check(m is None or m in ids, f"{e['employee_id']}: unknown manager {m}")
        check(e["location"]["state"] in PAYROLL_STATES, f"{e['employee_id']}: non-payroll state")
        seen, cur = set(), e["employee_id"]  # no reporting cycles
        while cur:
            check(cur not in seen, f"cycle at {cur}")
            if cur in seen:
                break
            seen.add(cur)
            cur = by_id[cur]["manager_id"]
    check(
        [e["employee_id"] for e in employees if e["manager_id"] is None] == ["E1001"],
        "only the CEO has no manager",
    )

    # Persona expectations from FACT_SHEET §16 (available PTO as of 2027-01-06)
    expected_pto = {
        "E1001": 7.08,
        "E1002": 5.58,
        "E1003": 4.08,
        "E1004": 5.67,
        "E1005": 6.58,
        "E1006": 3.08,
        "E1007": 6.67,
        "E1008": 7.08,
        "E1010": 2.50,
        "E1011": 1.50,
        "E1012": 5.08,
        "E1013": 3.75,
        "E1014": 0.50,
        "E1015": 4.17,
        "E1016": 4.67,
        "E1017": 6.08,
        "E1018": 2.08,
        "E1019": 4.67,
        "E1020": 5.67,
    }
    for eid, want in expected_pto.items():
        got = pto[eid]["available_days"]
        check(abs(got - want) < 0.005, f"{eid}: available PTO {got} != fact sheet {want}")
    check(pto["E1009"]["eligible"] == "false", "contractor must have no PTO")
    for r in pto_rows:
        if r["eligible"] == "true":
            check(r["carryover_days"] <= 5, f"{r['employee_id']}: carryover over 5")
            check(r["available_days"] >= 0, f"{r['employee_id']}: negative balance")
    check(pto["E1010"]["usable_from"] == "2027-01-13", "E1010 PTO usable from 2027-01-13")
    check(by_id["E1010"]["intro_period_ends"] == "2027-03-13", "E1010 intro ends 2027-03-13")

    check(
        ben["E1009"]["eligibility"] == "none" and ben["E1014"]["eligibility"] == "none",
        "contractor and intern not benefits-eligible",
    )
    check(ben["E1013"]["medical"]["plan"] == "not_eligible", "PT has no medical")
    check(ben["E1010"]["enrollment_status"] == "open", "E1010 enrollment window open on as_of")
    check(
        ben["E1006"]["qualifying_life_event"]["change_window_ends"] == "2027-02-18",
        "E1006 birth window ends 2027-02-18",
    )

    h27 = {h["name"]: h["date"] for h in hol["years"]["2027"]}
    check(len(h27) == 11, "11 holidays in 2027")
    for name, want in {
        "Presidents' Day": "2027-02-15",
        "Martin Luther King Jr. Day": "2027-01-18",
        "Christmas Eve": "2027-12-23",
        "Christmas Day": "2027-12-24",
        "Independence Day": "2027-07-05",
        "Juneteenth": "2027-06-18",
    }.items():
        check(h27[name] == want, f"2027 {name}: {h27[name]} != {want}")

    if errors:
        raise SystemExit("Validation failed:\n  " + "\n  ".join(errors))


def main() -> int:
    files = build()
    if "--check" in sys.argv:
        stale = [
            n
            for n, c in files.items()
            if not (OUT / n).exists() or (OUT / n).read_text(encoding="utf-8") != c
        ]
        if stale:
            print(f"Out of date: {stale}. Run python scripts/build_mock_data.py")
            return 1
        print("mock_data/ is up to date")
        return 0
    OUT.mkdir(exist_ok=True)
    for name, content in files.items():
        (OUT / name).write_text(content, encoding="utf-8", newline="\n")
        print(f"wrote mock_data/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
