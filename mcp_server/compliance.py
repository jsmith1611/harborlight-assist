"""Compliance rule engine: does a PTO, work-abroad or expense request follow policy?

    check(employee_id, "remote_work", RequestDetails(start_date=..., end_date=..., country="PT"))

The 16 rules come from the fact sheet (§15). Each rule has a stable ID (PTO-R1 … EXP-R4) and
cites the policy section it enforces, so the agent can quote the rule behind every result.

Why rules in code and not left to the LLM: date arithmetic, business-day counts and rolling
12-month windows are exactly what language models get wrong. The LLM decides *which* check
to run and explains the result; the code does the counting, and the same request always gets
the same answer.

Each rule produces one of:
    pass            the request meets it
    fail            it doesn't; the rule says how bad that is (see Outcome)
    advisory        nothing to fail, but something to do (e.g. register the trip with IT)
    not_applicable  doesn't apply to this request (e.g. receipts for per diem meals)

The overall outcome is the worst of the failures:
    allowed          every rule passes
    needs_exception  allowed only with extra approval (e.g. 31–90 days abroad, late claim)
    not_allowed      a hard limit (e.g. a restricted country, more than 90 days abroad)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from mcp_server.business_days import BusinessCalendar
from mcp_server.employee_tools import EmployeeTools
from mcp_server.errors import ErrorCode, ToolResult

RequestType = Literal["pto", "remote_work", "expense"]
Status = Literal["pass", "fail", "advisory", "not_applicable"]
Outcome = Literal["allowed", "needs_exception", "not_allowed"]
SEVERITY = {"allowed": 0, "needs_exception": 1, "not_allowed": 2}


# --- The rules: ID → what is checked and where the policy says so ----------------------------
@dataclass(frozen=True)
class Rule:
    check: str
    doc_id: str
    section: str


RULES = {
    "PTO-R1": Rule("Employment type earns PTO", "POL-PTO-001", "Purpose and Scope"),
    "PTO-R2": Rule("PTO usable from day 31", "POL-PTO-001", "Accrual › When accrual starts"),
    "PTO-R3": Rule(
        "Enough PTO available", "POL-PTO-001", "Requesting PTO › Your available balance"
    ),
    "PTO-R4": Rule("Enough notice", "POL-PTO-001", "Requesting PTO › Notice and approval"),
    "PTO-R5": Rule(
        "Department-head approval over 10 days",
        "POL-PTO-001",
        "Requesting PTO › Notice and approval",
    ),
    "RMT-R1": Rule(
        "Introductory period complete", "POL-RMT-003", "Work Arrangements › Eligibility"
    ),
    "RMT-R2": Rule(
        "Employment type may work abroad",
        "POL-RMT-003",
        "International Remote Work › Who can work from abroad",
    ),
    "RMT-R3": Rule(
        "Country approved", "POL-RMT-003", "International Remote Work › Approved countries"
    ),
    "RMT-R4": Rule(
        "Within the 30-day standard limit",
        "POL-RMT-003",
        "International Remote Work › How long you can work abroad",
    ),
    "RMT-R5": Rule(
        "Within the 90-day hard limit",
        "POL-RMT-003",
        "International Remote Work › Exceptions for stays of 31 to 90 days",
    ),
    "RMT-R6": Rule(
        "Enough notice", "POL-RMT-003", "International Remote Work › How long you can work abroad"
    ),
    "RMT-R7": Rule(
        "Register the trip with IT", "POL-SEC-005", "Travel › Registering international travel"
    ),
    "EXP-R1": Rule("Submitted within 30 days", "POL-TRV-004", "Claiming Expenses › Submission"),
    "EXP-R2": Rule("Receipt for $25 or more", "POL-TRV-004", "Claiming Expenses › Receipts"),
    "EXP-R3": Rule("Within the lodging or meals cap", "POL-TRV-004", "Business Travel"),
    "EXP-R4": Rule(
        "Home-office stipend conditions",
        "POL-TRV-004",
        "Remote and Hybrid Stipends › Home-Office Stipend",
    ),
}

# Policy numbers (fact sheet §3, §5, §6)
PTO_NOTICE = [(5, 3), (10, 10), (None, 20)]  # (up to N business days, notice needed)
LODGING_CAP = {False: 250, True: 300}  # per night, by international
MEALS_PER_DIEM = {False: 75, True: 100}  # per day, by international
RECEIPT_FROM_USD = 25
CLAIM_WITHIN_DAYS = 30
STIPEND_USD = 500


# --- Input and output models ------------------------------------------------------------------
class RequestDetails(BaseModel):
    """What is being asked. Which fields are needed depends on request_type."""

    start_date: date | None = Field(None, description="pto, remote_work: first day away.")
    end_date: date | None = Field(None, description="pto, remote_work: last day away.")
    country: str | None = Field(
        None, description="remote_work: country name or ISO code, e.g. 'Portugal' or 'PT'."
    )
    city: str | None = Field(None, description="remote_work: city (optional).")
    expense_type: Literal["lodging", "meals", "home_office_stipend", "other"] | None = Field(
        None, description="expense: what kind of expense."
    )
    amount_usd: float | None = Field(
        None,
        ge=0,
        description="expense: amount. Lodging: the nightly rate. Meals: the day's total.",
    )
    expense_date: date | None = Field(
        None, description="expense: date of the expense (for a trip, its last day)."
    )
    international: bool | None = Field(
        None, description="expense (lodging, meals): true if outside the US."
    )
    receipt_attached: bool | None = Field(None, description="expense: is a receipt attached?")
    shipped_to_us_home: bool | None = Field(
        None, description="home_office_stipend: shipped to the employee's US home address?"
    )
    stipend_already_claimed_usd: float = Field(
        0, ge=0, description="home_office_stipend: amount of the stipend already used."
    )
    requested_on: date | None = Field(
        None, description="When the request is made. Leave empty for today."
    )


class RuleResult(BaseModel):
    rule_id: str
    check: str
    status: Status
    detail: str
    doc_id: str
    section: str
    citation: str


class Deadline(BaseModel):
    what: str
    by: date

    @computed_field  # the weekday is worked out here, not by the LLM (it got one wrong live)
    @property
    def day(self) -> str:
        return f"{self.by:%A} {self.by.day} {self.by:%B %Y}"


class ComplianceResult(ToolResult):
    employee_id: str = ""
    request_type: str = ""
    requested_on: date | None = None
    outcome: Outcome | None = None
    compliant: bool | None = None  # true only when the outcome is "allowed"
    summary: str = ""
    rule_results: list[RuleResult] = []
    approvals_required: list[str] = []
    deadlines: list[Deadline] = []
    alternatives: list[str] = []


class InvalidRequest(ValueError):
    """The request is missing or contradicts something; becomes INVALID_ARGS."""


@dataclass
class _Findings:
    """Collects rule results as the checks run."""

    results: list[RuleResult] = field(default_factory=list)
    outcome: Outcome = "allowed"
    approvals: list[str] = field(default_factory=list)
    deadlines: list[Deadline] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)

    def add(
        self,
        rule_id: str,
        status: Status,
        detail: str,
        on_fail: Outcome = "not_allowed",
        section: str | None = None,
    ) -> None:
        rule = RULES[rule_id]
        section = section or rule.section
        self.results.append(
            RuleResult(
                rule_id=rule_id,
                check=rule.check,
                status=status,
                detail=detail,
                doc_id=rule.doc_id,
                section=section,
                citation=f"[{rule.doc_id} §{section}]",
            )
        )
        if status == "fail" and SEVERITY[on_fail] > SEVERITY[self.outcome]:
            self.outcome = on_fail

    def skip(self, *rule_ids: str, why: str) -> None:
        for rule_id in rule_ids:
            self.add(rule_id, "not_applicable", why)


def _days(n: float) -> str:
    return f"{n:g} day" + ("" if n == 1 else "s")


# --- The engine -------------------------------------------------------------------------------
class ComplianceChecker:
    def __init__(self, employees: EmployeeTools, today: date | None = None):
        self.employees = employees
        self.calendar = BusinessCalendar(employees.data_dir / "holidays.json")
        self.abroad = employees._json("offices.json")["work_abroad"]
        self.today = today or date.fromisoformat(os.getenv("REFERENCE_DATE", employees.as_of))

    def check(
        self, employee_id: str, request_type: RequestType, details: RequestDetails
    ) -> ComplianceResult:
        eid, problem = self.employees._check_id(employee_id)
        if problem:
            return ComplianceResult.failed(*problem)
        employee = self.employees.employees[eid]
        requested_on = details.requested_on or self.today
        found = _Findings()
        try:
            run = {"pto": self._pto, "remote_work": self._remote, "expense": self._expense}
            run[request_type](employee, details, requested_on, found)
        except InvalidRequest as e:
            return ComplianceResult.failed(ErrorCode.INVALID_ARGS, str(e))
        except ValueError as e:  # e.g. a date outside the holiday calendar
            return ComplianceResult.failed(ErrorCode.INVALID_ARGS, str(e))

        failed = [r for r in found.results if r.status == "fail"]
        summary = {
            "allowed": "Allowed under policy.",
            "needs_exception": "Not allowed under the standard rules; possible with an exception.",
            "not_allowed": "Not allowed under policy.",
        }[found.outcome]
        if failed:
            summary += " " + " ".join(f"{r.rule_id}: {r.detail}" for r in failed)
        return ComplianceResult(
            employee_id=eid,
            request_type=request_type,
            requested_on=requested_on,
            outcome=found.outcome,
            compliant=found.outcome == "allowed",
            summary=summary,
            rule_results=found.results,
            approvals_required=found.approvals,
            deadlines=sorted(found.deadlines, key=lambda d: d.by),
            alternatives=found.alternatives,
        )

    def _manager(self, employee: dict) -> str:
        manager_id = employee["manager_id"]
        if not manager_id:
            return "Board / CEO office (no manager on record)"
        return f"Manager: {self.employees.employees[manager_id]['name']} ({manager_id})"

    def _dates(self, d: RequestDetails, requested_on: date) -> tuple[date, date]:
        if d.start_date is None or d.end_date is None:
            raise InvalidRequest("start_date and end_date are required (YYYY-MM-DD).")
        if d.end_date < d.start_date:
            raise InvalidRequest(f"end_date {d.end_date} is before start_date {d.start_date}.")
        if d.start_date <= requested_on:
            raise InvalidRequest(
                f"start_date {d.start_date} is not after the request date {requested_on}."
            )
        return d.start_date, d.end_date

    # --- PTO ----------------------------------------------------------------------------------
    def _pto(self, emp: dict, d: RequestDetails, requested_on: date, found: _Findings) -> None:
        start, end = self._dates(d, requested_on)
        days = len(self.calendar.business_days(start, end))
        if days == 0:
            raise InvalidRequest(f"{start} to {end} has no business days, so no PTO is needed.")
        holidays = self.calendar.holidays_between(start, end)
        length = f"{_days(days)} of PTO ({start} to {end}"
        length += f", not counting {', '.join(holidays)})" if holidays else ")"

        if emp["employment_type"] == "contractor":
            found.add("PTO-R1", "fail", "Contractors don't earn PTO; their contract governs.")
            found.skip("PTO-R2", "PTO-R3", "PTO-R4", "PTO-R5", why="Contractors have no PTO.")
            return
        found.add(
            "PTO-R1",
            "pass",
            f"{emp['employment_type'].replace('_', '-').capitalize()} employees earn PTO.",
        )
        found.approvals.append(self._manager(emp))

        balance = self.employees.pto[emp["employee_id"]]
        usable_from = date.fromisoformat(balance["usable_from"])
        if start >= usable_from:
            found.add("PTO-R2", "pass", f"PTO is usable from {usable_from}.")
        else:
            found.add("PTO-R2", "fail", f"PTO can't be used before {usable_from} (day 31).")
            found.alternatives.append(f"Start on or after {usable_from}.")

        available = float(balance["available_days"])
        if available >= days:
            detail = f"{available:g} available ≥ {length}; {available - days:g} left after."
            carryover = float(balance["carryover_days"])
            if carryover and start <= date.fromisoformat(balance["carryover_expires"]):
                detail += f" Carryover ({carryover:g}) is used first."
            found.add("PTO-R3", "pass", detail)
        else:
            found.add("PTO-R3", "fail", f"Only {available:g} available for {length}.")
            found.alternatives.append(
                f"Take up to {available:g} days of PTO, or ask the manager and People "
                "Operations for unpaid personal leave (POL-LOA-009)."
            )

        needed = next(n for limit, n in PTO_NOTICE if limit is None or days <= limit)
        notice = self.calendar.notice(requested_on, start)
        rule = f"{_days(days)} needs {needed} business days of notice"
        if notice >= needed:
            found.add("PTO-R4", "pass", f"{notice} business days of notice; {rule}.")
            found.deadlines.append(
                Deadline(
                    what="Submit the PTO request in Harbor HR",
                    by=self.calendar.latest_day_with_notice(start, needed),
                )
            )
        else:
            found.add(
                "PTO-R4",
                "fail",
                f"Only {notice} business days of notice; {rule}. A manager may waive notice "
                "in an emergency.",
                on_fail="needs_exception",
            )
            found.alternatives.append(
                "Start on or after "
                f"{self.calendar.earliest_start_with_notice(requested_on, needed)}."
            )

        if days > 10:
            found.add("PTO-R5", "advisory", "Over 10 days: the department head must approve too.")
            found.approvals.append("Department head (director or above)")
        else:
            found.add("PTO-R5", "not_applicable", "10 days or fewer: manager approval only.")

    # --- Work from abroad ---------------------------------------------------------------------
    def _country(self, name: str) -> tuple[str | None, str, str]:
        """(ISO code or None, display name, "approved" | "restricted" | "us" | "other")."""
        key = name.strip().lower()
        if key in ("us", "usa", "united states", "united states of america"):
            return "US", "United States", "us"
        for kind in ("approved", "restricted"):
            for code, country in self.abroad[f"{kind}_countries"].items():
                if key in (code.lower(), country.lower()):
                    return code, country, kind
        return None, name.strip(), "other"

    def _days_abroad_before(self, emp: dict, window_start: date, this_start: date) -> int:
        """Days of earlier stays abroad inside the rolling window (open stays run to today)."""
        total = 0
        for trip in emp["work_abroad_trips"]:
            first = max(date.fromisoformat(trip["start_date"]), window_start)
            last = date.fromisoformat(trip["end_date"]) if trip["end_date"] else self.today
            last = min(last, this_start - timedelta(1))
            total += max(0, (last - first).days + 1)
        return total

    def _remote(self, emp: dict, d: RequestDetails, requested_on: date, found: _Findings) -> None:
        start, end = self._dates(d, requested_on)
        if not d.country:
            raise InvalidRequest("country is required for remote_work, e.g. 'Portugal' or 'PT'.")
        code, country, kind = self._country(d.country)
        place = f"{d.city}, {country}" if d.city else country

        intro_end = emp["intro_period_ends"]
        if intro_end is None:
            found.add("RMT-R1", "not_applicable", "No introductory period on record.")
        elif date.fromisoformat(intro_end) < start:
            found.add("RMT-R1", "pass", f"Introductory period ended {intro_end}.")
        else:
            found.add("RMT-R1", "fail", f"Introductory period runs until {intro_end}.")

        etype = emp["employment_type"]
        if etype in ("full_time", "part_time"):
            found.add(
                "RMT-R2",
                "pass",
                f"{etype.replace('_', '-').capitalize()} employees may work abroad.",
            )
        elif etype == "intern":
            found.add("RMT-R2", "fail", "Interns can't work from abroad.")
        else:
            found.add("RMT-R2", "fail", "Contractors aren't covered; their contract governs.")
        found.approvals.append(self._manager(emp))

        if kind == "us":
            found.add(
                "RMT-R3",
                "not_applicable",
                "Working from another US location is temporary domestic remote work, not work "
                "abroad: up to 20 business days a year with manager approval.",
                section="Where You Can Work in the US › Temporary work from another US location",
            )
            found.skip("RMT-R4", "RMT-R5", "RMT-R6", "RMT-R7", why="Not a stay abroad.")
            return
        if kind == "approved":
            found.add("RMT-R3", "pass", f"{country} is an approved country.")
        elif kind == "restricted":
            found.add(
                "RMT-R3",
                "fail",
                f"{country} is a restricted country: no work and no company devices there.",
            )
        else:
            found.add("RMT-R3", "fail", f"{country} is not on the approved-country list.")

        length = (end - start).days + 1
        window_start = end - timedelta(364)  # rolling 12 months ending on the last day
        before = self._days_abroad_before(emp, window_start, start)
        total = length + before
        limit = self.abroad["standard_limit_days_rolling_12m"]
        hard_limit = self.abroad["exception_max_days_rolling_12m"]
        count = f"{length} days in {place} ({start} to {end})"
        if before:
            count += f" + {before} earlier days abroad"
        count += f" = {total} days in the 12 months to {end}"
        exception = total > limit
        if not exception:
            found.add("RMT-R4", "pass", f"{count}; the standard limit is {limit}.")
        else:
            found.add(
                "RMT-R4",
                "fail",
                f"{count}, over the {limit}-day standard limit. 31–90 days need an exception: "
                "manager, People Operations and Tax review.",
                on_fail="needs_exception",
            )
            found.approvals += ["People Operations", "Tax review (up to 10 business days)"]
            if kind == "approved" and before < limit:
                short_end = start + timedelta(limit - before - 1)
                found.alternatives.append(
                    f"Shorten the stay to {limit - before} days ({start} to {short_end}): "
                    "standard approval, request in Harbor HR by "
                    f"{self.calendar.latest_day_with_notice(start, 10)}."
                )
        if total <= hard_limit:
            found.add("RMT-R5", "pass", f"{total} days is within the {hard_limit}-day hard limit.")
        else:
            found.add("RMT-R5", "fail", f"{total} days is over the {hard_limit}-day hard limit.")

        needed = self.abroad["notice_business_days"]["exception" if exception else "standard"]
        notice = self.calendar.notice(requested_on, start)
        kind_of = "an exception" if exception else "a standard request"
        if notice >= needed:
            by = self.calendar.latest_day_with_notice(start, needed)
            found.add(
                "RMT-R6",
                "pass",
                f"{notice} business days of notice; {kind_of} needs {needed}. Request by {by}.",
            )
            found.deadlines.append(Deadline(what="Submit the request in Harbor HR", by=by))
        else:
            found.add(
                "RMT-R6",
                "fail",
                f"Only {notice} business days of notice; {kind_of} needs {needed}.",
            )
            found.alternatives.append(
                "Start on or after "
                f"{self.calendar.earliest_start_with_notice(requested_on, needed)}."
            )

        it_days = self.abroad["it_registration_business_days"]
        register_by = self.calendar.latest_day_with_notice(start, it_days)
        found.add(
            "RMT-R7",
            "advisory",
            f"Register the trip with IT by {register_by} ({it_days} business days before). "
            "Company laptop only, VPN always on.",
        )
        found.deadlines.append(Deadline(what="Register the trip with IT", by=register_by))

    # --- Expenses -----------------------------------------------------------------------------
    def _expense(self, emp: dict, d: RequestDetails, requested_on: date, found: _Findings) -> None:
        missing = [
            f for f in ("expense_type", "amount_usd", "expense_date") if getattr(d, f) is None
        ]
        if missing:
            raise InvalidRequest(f"expense needs: {', '.join(missing)}.")
        kind, amount, spent_on = d.expense_type, d.amount_usd, d.expense_date
        if kind in ("lodging", "meals") and d.international is None:
            raise InvalidRequest(f"{kind} needs international: true or false.")
        if kind == "home_office_stipend" and d.shipped_to_us_home is None:
            raise InvalidRequest("home_office_stipend needs shipped_to_us_home: true or false.")
        found.approvals.append(self._manager(emp))

        claim_by = spent_on + timedelta(CLAIM_WITHIN_DAYS)
        if requested_on <= claim_by:
            found.add("EXP-R1", "pass", f"Within {CLAIM_WITHIN_DAYS} days; submit by {claim_by}.")
            found.deadlines.append(Deadline(what="Submit the expense claim", by=claim_by))
        else:
            found.add(
                "EXP-R1",
                "fail",
                f"Submitted after {claim_by}, more than {CLAIM_WITHIN_DAYS} days after the "
                "expense. Late claims need director approval.",
                on_fail="needs_exception",
            )
            found.approvals.append("Director (late claim)")

        if kind == "meals":
            found.add("EXP-R2", "not_applicable", "Per diem meals need no receipts.")
        elif amount < RECEIPT_FROM_USD:
            found.add("EXP-R2", "not_applicable", f"Under ${RECEIPT_FROM_USD}: no receipt needed.")
        elif d.receipt_attached:
            found.add("EXP-R2", "pass", "Receipt attached.")
        elif d.receipt_attached is False:
            found.add(
                "EXP-R2",
                "fail",
                f"${amount:g} needs a receipt; for a lost receipt, file a missing-receipt "
                "declaration.",
                on_fail="needs_exception",
            )
        else:
            found.add("EXP-R2", "advisory", f"${amount:g} needs a receipt: attach it.")

        where = "outside the US" if d.international else "in the US"
        if kind == "lodging":
            cap = LODGING_CAP[d.international]
            section = "Business Travel › Lodging"
            if amount <= cap:
                found.add("EXP-R3", "pass", f"${amount:g}/night ≤ ${cap} {where}.", section=section)
            else:
                found.add(
                    "EXP-R3",
                    "fail",
                    f"${amount:g}/night is over the ${cap} cap {where}; a higher rate needs "
                    "pre-approval.",
                    on_fail="needs_exception",
                    section=section,
                )
        elif kind == "meals":
            cap = MEALS_PER_DIEM[d.international]
            section = "Business Travel › Meals"
            if amount <= cap:
                found.add(
                    "EXP-R3", "pass", f"${amount:g} ≤ ${cap} per diem {where}.", section=section
                )
            else:
                found.add(
                    "EXP-R3",
                    "fail",
                    f"${amount:g} is over the ${cap} per diem {where}; claim ${cap}.",
                    section=section,
                )
                found.alternatives.append(f"Claim the ${cap} per diem.")
        else:
            found.add("EXP-R3", "not_applicable", "Caps apply to lodging and meals only.")

        if kind != "home_office_stipend":
            found.add("EXP-R4", "not_applicable", "Not a home-office stipend claim.")
            return
        problems = []
        if emp["remote_status"] not in ("remote", "hybrid"):
            problems.append("only remote and hybrid employees are eligible")
        intro_end = emp["intro_period_ends"]
        if intro_end is None or date.fromisoformat(intro_end) >= spent_on:
            problems.append("the 90-day introductory period must be complete")
        left = STIPEND_USD - d.stipend_already_claimed_usd
        if amount > left:
            problems.append(f"only ${left:g} of the ${STIPEND_USD} one-time stipend is left")
        if not d.shipped_to_us_home:
            problems.append("items must be shipped to a US home address, not bought abroad")
        if problems:
            found.add("EXP-R4", "fail", "Not eligible: " + "; ".join(problems) + ".")
        else:
            found.add(
                "EXP-R4",
                "pass",
                f"Eligible: ${amount:g} of the ${left:g} stipend left; ${left - amount:g} remains.",
            )
