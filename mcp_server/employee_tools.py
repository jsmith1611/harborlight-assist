"""Employee data tools: profile, PTO balance and benefits, read from mock_data/.

    lookup_employee_profile   who someone is: role, manager, location, employment type, trips
    check_pto_balance         PTO available, how it adds up, and when carryover expires
    lookup_benefits_status    eligibility, elections, 401(k), enrollment windows

The data is synthetic and fixed as of REFERENCE_DATE (2027-01-06), generated from the fact
sheet by scripts/build_mock_data.py. In a real company these tools would call the HR system's
API instead; their inputs and outputs could stay the same.

Each result names the policy section behind it (`policy_refs`), so an answer can cite the rule
and not only the number.

About access: this is a demo with no sign-in. Any employee ID can be looked up, and the persona
selector in the UI stands in for "who is signed in". A real deployment would check that the
signed-in user may see the record it asks for.
"""

from __future__ import annotations

import csv
import json
import os
import re
from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from mcp_server.errors import ErrorCode, ToolResult
from rag.parsers import REPO_ROOT

MOCK_DATA_DIR = Path(os.getenv("MOCK_DATA_DIR", REPO_ROOT / "mock_data"))
EMPLOYEE_ID = re.compile(r"^E\d{4}$")


# --- Output models (they become the tools' JSON output schemas) ------------------------------
class Location(BaseModel):
    city: str
    state: str | None = None
    country: str


class TemporaryWorkLocation(BaseModel):
    city: str
    country: str
    country_name: str
    since: str
    approved: bool


class WorkAbroadTrip(BaseModel):
    country: str
    start_date: str
    end_date: str | None  # null = still there / open-ended
    approved: bool


class Manager(BaseModel):
    employee_id: str
    name: str
    title: str
    email: str


class EmployeeProfile(BaseModel):
    employee_id: str
    name: str
    email: str
    title: str
    department: str
    manager: Manager | None  # null for the CEO
    office_id: str | None
    location: Location
    employment_type: Literal["full_time", "part_time", "intern", "contractor"]
    fte: float
    hours_per_week: int
    flsa_status: str
    start_date: str
    end_date: str | None
    intro_period_ends: str | None
    remote_status: Literal["onsite", "hybrid", "remote"]
    work_authorization: str
    temporary_work_location: TemporaryWorkLocation | None
    work_abroad_trips: list[WorkAbroadTrip]


class ProfileResult(ToolResult):
    as_of: str = ""
    employee: EmployeeProfile | None = None
    policy_refs: list[str] = []


class PtoBalance(BaseModel):
    eligible: bool
    available_days: float | None = None  # what can be requested now
    carryover_days: float | None = None
    carryover_expires: str | None = None
    credited_this_year_days: float | None = None
    used_days: float | None = None
    pending_days: float | None = None
    annual_entitlement_days: float | None = None
    accrual_rate_per_month: float | None = None
    balance_cap_days: float | None = None
    usable_from: str | None = None  # PTO can be taken from this date (31st day of work)
    sick_days_available: float | None = None
    floating_holidays_available: int | None = None
    explanation: str  # how available_days adds up, in words


class PtoResult(ToolResult):
    employee_id: str = ""
    as_of: str = ""
    balance: PtoBalance | None = None
    policy_refs: list[str] = []


class Coverage(BaseModel):
    plan: str | None = None
    tier: str | None = None


class Retirement401k(BaseModel):
    employee_contribution_pct: float
    employer_match_pct: float


class OpenEnrollment(BaseModel):
    start: str
    end: str
    coverage_from: str


class LifeEvent(BaseModel):
    type: str
    event_date: str
    change_window_ends: str  # elections can be changed until this date


class BenefitsStatus(BaseModel):
    eligibility: Literal["full", "part_time", "none"]
    eligibility_reason: str
    enrollment_status: str | None = None
    coverage_start: str | None = None
    new_hire_enrollment_window_ends: str | None = None
    medical: Coverage | None = None
    dental: Coverage | None = None
    vision: Coverage | None = None
    hsa_employer_contribution_usd: float | None = None
    retirement_401k: Retirement401k | None = None
    life_insurance: str | None = None
    dependents_count: int | None = None
    open_enrollment: OpenEnrollment | None = None
    qualifying_life_event: LifeEvent | None = None
    eap: bool


class BenefitsResult(ToolResult):
    employee_id: str = ""
    as_of: str = ""
    benefits: BenefitsStatus | None = None
    policy_refs: list[str] = []


# --- Loading the mock data --------------------------------------------------------------------
class EmployeeTools:
    def __init__(self, data_dir: Path = MOCK_DATA_DIR):
        self.data_dir = data_dir

    def _json(self, name: str) -> dict:
        return json.loads((self.data_dir / name).read_text(encoding="utf-8"))

    @cached_property
    def employees(self) -> dict[str, dict]:
        return {e["employee_id"]: e for e in self._json("employees.json")["employees"]}

    @cached_property
    def as_of(self) -> str:
        return self._json("employees.json")["as_of"]

    @cached_property
    def pto(self) -> dict[str, dict]:
        with (self.data_dir / "pto_balances.csv").open(encoding="utf-8", newline="") as f:
            return {row["employee_id"]: row for row in csv.DictReader(f)}

    @cached_property
    def benefits(self) -> dict[str, dict]:
        return {b["employee_id"]: b for b in self._json("benefits.json")["benefits"]}

    def _check_id(self, employee_id: str) -> tuple[str, tuple[ErrorCode, str] | None]:
        """Normalize an ID (" e1004 " → "E1004") and say what's wrong with it, if anything.

        The not-found message deliberately doesn't list valid IDs: an assistant shouldn't
        hand out the staff directory because someone typed a wrong number."""
        eid = employee_id.strip().upper()
        if not EMPLOYEE_ID.match(eid):
            return eid, (
                ErrorCode.INVALID_ARGS,
                f"{employee_id!r} is not an employee ID. IDs look like 'E1004'.",
            )
        if eid not in self.employees:
            return eid, (
                ErrorCode.EMPLOYEE_NOT_FOUND,
                f"No employee {eid}. Ask the user to check their employee ID.",
            )
        return eid, None

    # --- The tools ----------------------------------------------------------------------------
    def profile(self, employee_id: str) -> ProfileResult:
        eid, problem = self._check_id(employee_id)
        if problem:
            return ProfileResult.failed(*problem)
        record = dict(self.employees[eid])
        manager_id = record.pop("manager_id")
        record["manager"] = None
        if manager_id:
            m = self.employees[manager_id]
            record["manager"] = Manager(
                employee_id=manager_id, name=m["name"], title=m["title"], email=m["email"]
            )
        refs = ["[POL-RMT-003 §Work Arrangements]"]
        if record["employment_type"] in ("contractor", "intern"):
            refs.append("[POL-ONB-007 §Purpose and Scope]")
        return ProfileResult(as_of=self.as_of, employee=EmployeeProfile(**record), policy_refs=refs)

    def pto_balance(self, employee_id: str) -> PtoResult:
        eid, problem = self._check_id(employee_id)
        if problem:
            return PtoResult.failed(*problem)
        row = self.pto[eid]
        if row["eligible"] != "true":
            return PtoResult(
                employee_id=eid,
                as_of=row["as_of"],
                balance=PtoBalance(
                    eligible=False,
                    explanation="Contractors do not earn PTO, sick time or company holidays; "
                    "their time off is governed by their contract.",
                ),
                policy_refs=["[POL-PTO-001 §Purpose and Scope]"],
            )

        def num(field: str) -> float:
            return float(row[field])

        carryover, credited = num("carryover_days"), num("credited_2027_days")
        used, pending, available = num("used_days"), num("pending_days"), num("available_days")
        explanation = (
            f"Available {available:g} days = carryover {carryover:g} + credited this year "
            f"{credited:g} − used {used:g} − pending {pending:g}."
        )
        if carryover:
            explanation += (
                f" The {carryover:g} carryover days expire on {row['carryover_expires']} and are "
                "used first."
            )
        if row["usable_from"] > row["as_of"]:
            explanation += f" PTO can't be taken before {row['usable_from']}."
        return PtoResult(
            employee_id=eid,
            as_of=row["as_of"],
            balance=PtoBalance(
                eligible=True,
                available_days=available,
                carryover_days=carryover,
                carryover_expires=row["carryover_expires"] or None,
                credited_this_year_days=credited,
                used_days=used,
                pending_days=pending,
                annual_entitlement_days=num("annual_entitlement_days"),
                accrual_rate_per_month=num("accrual_rate_per_month"),
                balance_cap_days=num("balance_cap_days"),
                usable_from=row["usable_from"],
                sick_days_available=num("sick_days_available"),
                floating_holidays_available=int(row["floating_holidays_available"]),
                explanation=explanation,
            ),
            policy_refs=[
                "[POL-PTO-001 §Accrual]",
                "[POL-PTO-001 §Requesting PTO › Your available balance]",
            ],
        )

    def benefits_status(self, employee_id: str) -> BenefitsResult:
        eid, problem = self._check_id(employee_id)
        if problem:
            return BenefitsResult.failed(*problem)
        record = {k: v for k, v in self.benefits[eid].items() if k != "employee_id"}
        refs = ["[POL-BEN-006 §Eligibility]"]
        if record.get("qualifying_life_event"):
            refs.append("[POL-BEN-006 §Enrollment and Changes › Qualifying life events]")
        return BenefitsResult(
            employee_id=eid,
            as_of=self.as_of,
            benefits=BenefitsStatus(**record),
            policy_refs=refs,
        )
