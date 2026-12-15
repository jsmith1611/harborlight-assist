"""Compliance rule engine: the two demo scenarios (gold outcomes from the fact sheet §16) and
the edge cases of every rule. Today is the reference date, Wed 2027-01-06."""

from datetime import date, timedelta
from pathlib import Path

import pytest

from mcp_server.business_days import BusinessCalendar
from mcp_server.compliance import RULES, ComplianceChecker, RequestDetails
from mcp_server.employee_tools import EmployeeTools
from mcp_server.errors import ErrorCode
from mcp_server.policy_tools import PolicyTools
from rag.parsers import REPO_ROOT

checker = ComplianceChecker(EmployeeTools(), today=date(2027, 1, 6))
calendar = BusinessCalendar(REPO_ROOT / "mock_data" / "holidays.json")


def check(employee_id, request_type, **details):
    return checker.check(employee_id, request_type, RequestDetails(**details))


def statuses(result):
    return {r.rule_id: r.status for r in result.rule_results}


def deadlines(result):
    return {d.what: d.by.isoformat() for d in result.deadlines}


# --- Business days -------------------------------------------------------------------------------
def test_notice_skips_weekends_and_holidays():
    assert calendar.notice(date(2027, 1, 6), date(2027, 1, 13)) == 4  # fact sheet example
    assert calendar.notice(date(2027, 1, 6), date(2027, 2, 1)) == 16  # MLK Day not counted


def test_latest_request_day_lands_on_a_business_day():
    start = date(2027, 2, 1)
    assert calendar.latest_day_with_notice(start, 15) == date(2027, 1, 7)
    assert calendar.latest_day_with_notice(start, 10) == date(2027, 1, 14)
    assert calendar.latest_day_with_notice(start, 5) == date(2027, 1, 22)  # Fri, not Sun 24


@pytest.mark.parametrize("needed", [3, 5, 10, 15, 20])
def test_notice_helpers_agree_with_each_other(needed):
    today = date(2027, 1, 6)
    start = calendar.earliest_start_with_notice(today, needed)
    assert calendar.notice(today, start) >= needed
    last_day = calendar.latest_day_with_notice(start, needed)
    assert calendar.notice(last_day, start) >= needed
    assert calendar.notice(last_day + timedelta(1), start) < needed


def test_dates_outside_the_holiday_calendar_are_rejected():
    result = check("E1007", "pto", start_date="2028-03-01", end_date="2028-03-03")
    assert result.error.code == ErrorCode.INVALID_ARGS
    assert "holiday calendar" in result.error.message


# --- Demo A: E1004, Lisbon, 42 days from Mon 1 Feb -----------------------------------------------
def test_demo_a_needs_an_exception():
    result = check(
        "E1004", "remote_work", start_date="2027-02-01", end_date="2027-03-14", country="Portugal"
    )
    assert result.outcome == "needs_exception" and result.compliant is False
    assert statuses(result) == {
        "RMT-R1": "pass",
        "RMT-R2": "pass",
        "RMT-R3": "pass",
        "RMT-R4": "fail",
        "RMT-R5": "pass",
        "RMT-R6": "pass",
        "RMT-R7": "advisory",
    }
    assert "16 business days of notice; an exception needs 15" in result.rule_results[5].detail
    assert deadlines(result) == {
        "Submit the request in Harbor HR": "2027-01-07",
        "Register the trip with IT": "2027-01-22",
    }
    assert result.approvals_required == [
        "Manager: Sam Whitaker (E1006)",
        "People Operations",
        "Tax review (up to 10 business days)",
    ]
    assert "Shorten the stay to 30 days" in result.alternatives[0]
    assert "by 2027-01-14" in result.alternatives[0]


# --- Demo B: E1007, Wed 13 to Fri 15 Jan ---------------------------------------------------------
def test_demo_b_is_allowed():
    result = check("E1007", "pto", start_date="2027-01-13", end_date="2027-01-15")
    assert result.outcome == "allowed" and result.compliant is True
    assert statuses(result) == {
        "PTO-R1": "pass",
        "PTO-R2": "pass",
        "PTO-R3": "pass",
        "PTO-R4": "pass",
        "PTO-R5": "not_applicable",
    }
    r3 = result.rule_results[2].detail
    assert "6.67 available ≥ 3 days" in r3 and "3.67 left" in r3 and "Carryover" in r3
    assert result.approvals_required == ["Manager: Casey Morgan (E1008)"]


# --- PTO edge cases ------------------------------------------------------------------------------
def test_pto_holidays_are_not_counted():
    result = check("E1007", "pto", start_date="2027-01-15", end_date="2027-01-19")
    detail = result.rule_results[2].detail
    assert "2 days of PTO" in detail and "Martin Luther King Jr. Day" in detail


def test_pto_contractor_is_not_allowed():
    result = check("E1009", "pto", start_date="2027-01-20", end_date="2027-01-20")
    assert result.outcome == "not_allowed"
    assert statuses(result)["PTO-R1"] == "fail" and statuses(result)["PTO-R3"] == "not_applicable"


def test_pto_new_intern_before_day_31():
    result = check("E1014", "pto", start_date="2027-01-29", end_date="2027-01-29")
    assert statuses(result)["PTO-R2"] == "fail" and result.outcome == "not_allowed"
    assert "2027-02-03" in result.rule_results[1].detail


def test_pto_not_enough_balance_suggests_unpaid_leave():
    result = check("E1011", "pto", start_date="2027-01-20", end_date="2027-01-22")  # 3 days
    assert statuses(result)["PTO-R3"] == "fail" and result.outcome == "not_allowed"
    assert any("POL-LOA-009" in a for a in result.alternatives)


def test_pto_short_notice_needs_an_exception():
    result = check("E1007", "pto", start_date="2027-01-08", end_date="2027-01-08")  # 1 day notice
    assert statuses(result)["PTO-R4"] == "fail" and result.outcome == "needs_exception"
    assert "emergency" in result.rule_results[3].detail
    assert any(a.startswith("Start on or after") for a in result.alternatives)


def test_pto_over_ten_days_needs_department_head_and_20_days_notice():
    result = check("E1008", "pto", start_date="2027-03-01", end_date="2027-03-16")  # 12 days
    assert statuses(result)["PTO-R5"] == "advisory"
    assert "Department head (director or above)" in result.approvals_required
    assert "needs 20 business days" in result.rule_results[3].detail


# --- Work-abroad edge cases ----------------------------------------------------------------------
def test_earlier_stays_count_toward_the_rolling_12_months():
    # E1015 worked 20 days in Spain in Aug 2026; 15 more days in March 2027 makes 35.
    result = check(
        "E1015", "remote_work", start_date="2027-03-01", end_date="2027-03-15", country="ES"
    )
    detail = result.rule_results[3].detail
    assert "+ 20 earlier days abroad = 35 days" in detail
    assert result.outcome == "needs_exception"
    assert "Shorten the stay to 10 days" in result.alternatives[0]


def test_an_open_unapproved_stay_counts_up_to_today():
    # E1012 has been in Brazil since 2026-12-28 (unapproved, still there): 10 days to 6 Jan.
    result = check(
        "E1012", "remote_work", start_date="2027-02-01", end_date="2027-02-05", country="Mexico"
    )
    assert "+ 10 earlier days abroad" in result.rule_results[3].detail


@pytest.mark.parametrize(
    ("country", "fragment"),
    [("Russia", "restricted country"), ("Brazil", "not on the approved-country list")],
)
def test_unapproved_countries_are_not_allowed(country, fragment):
    result = check(
        "E1004", "remote_work", start_date="2027-02-01", end_date="2027-02-10", country=country
    )
    assert result.outcome == "not_allowed" and fragment in result.rule_results[2].detail


def test_more_than_90_days_breaks_the_hard_limit():
    result = check(
        "E1004", "remote_work", start_date="2027-02-01", end_date="2027-05-31", country="Japan"
    )
    assert statuses(result)["RMT-R5"] == "fail" and result.outcome == "not_allowed"


def test_interns_and_new_hires_cannot_work_abroad():
    intern = check(
        "E1014", "remote_work", start_date="2027-02-01", end_date="2027-02-05", country="Canada"
    )
    assert statuses(intern)["RMT-R2"] == "fail"
    new_hire = check(
        "E1010", "remote_work", start_date="2027-02-01", end_date="2027-02-05", country="Canada"
    )
    assert statuses(new_hire)["RMT-R1"] == "fail" and new_hire.outcome == "not_allowed"


def test_short_notice_abroad_suggests_a_later_start():
    result = check(
        "E1004", "remote_work", start_date="2027-01-11", end_date="2027-01-15", country="Spain"
    )
    assert statuses(result)["RMT-R6"] == "fail"
    assert result.alternatives == ["Start on or after 2027-01-22."]


def test_a_us_location_is_domestic_not_abroad():
    result = check(
        "E1007", "remote_work", start_date="2027-02-01", end_date="2027-02-05", country="USA"
    )
    assert result.outcome == "allowed"
    assert statuses(result)["RMT-R4"] == "not_applicable"
    assert "20 business days a year" in result.rule_results[2].detail


# --- Expense edge cases --------------------------------------------------------------------------
def test_lodging_over_the_international_cap_needs_pre_approval():
    result = check(
        "E1004",
        "expense",
        expense_type="lodging",
        amount_usd=320,
        expense_date="2027-01-04",
        international=True,
        receipt_attached=True,
    )
    assert statuses(result)["EXP-R3"] == "fail" and result.outcome == "needs_exception"
    assert result.rule_results[2].citation == "[POL-TRV-004 §Business Travel › Lodging]"


def test_meals_are_per_diem_without_receipts():
    result = check(
        "E1004",
        "expense",
        expense_type="meals",
        amount_usd=90,
        expense_date="2027-01-04",
        international=False,
    )
    assert statuses(result)["EXP-R2"] == "not_applicable"
    assert statuses(result)["EXP-R3"] == "fail" and result.alternatives == [
        "Claim the $75 per diem."
    ]


def test_late_claim_and_missing_receipt_need_exceptions():
    result = check(
        "E1004",
        "expense",
        expense_type="other",
        amount_usd=60,
        expense_date="2026-11-20",
        receipt_attached=False,
    )
    assert statuses(result)["EXP-R1"] == "fail" and statuses(result)["EXP-R2"] == "fail"
    assert result.outcome == "needs_exception"
    assert "Director (late claim)" in result.approvals_required


def test_small_expense_needs_no_receipt():
    result = check(
        "E1004", "expense", expense_type="other", amount_usd=18, expense_date="2027-01-05"
    )
    assert result.outcome == "allowed" and statuses(result)["EXP-R2"] == "not_applicable"


def test_home_office_stipend_for_an_eligible_hybrid_employee():
    result = check(
        "E1007",
        "expense",
        expense_type="home_office_stipend",
        amount_usd=320,
        expense_date="2027-01-05",
        receipt_attached=True,
        shipped_to_us_home=True,
    )
    assert result.outcome == "allowed"
    assert "$180 remains" in result.rule_results[3].detail


def test_home_office_stipend_failures_are_all_listed():
    # E1010: onsite and still in the introductory period; ordered abroad; over what's left.
    result = check(
        "E1010",
        "expense",
        expense_type="home_office_stipend",
        amount_usd=300,
        expense_date="2027-01-05",
        receipt_attached=True,
        shipped_to_us_home=False,
        stipend_already_claimed_usd=400,
    )
    detail = result.rule_results[3].detail
    assert result.outcome == "not_allowed"
    for fragment in ("remote and hybrid", "introductory period", "only $100", "US home address"):
        assert fragment in detail


# --- Bad input -----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("request_type", "details", "fragment"),
    [
        ("pto", {}, "start_date and end_date are required"),
        ("pto", {"start_date": "2027-02-05", "end_date": "2027-02-01"}, "before start_date"),
        ("pto", {"start_date": "2027-01-04", "end_date": "2027-01-05"}, "not after the request"),
        ("pto", {"start_date": "2027-01-09", "end_date": "2027-01-10"}, "no business days"),
        ("remote_work", {"start_date": "2027-02-01", "end_date": "2027-02-05"}, "country"),
        ("expense", {"expense_type": "lodging"}, "amount_usd, expense_date"),
        (
            "expense",
            {"expense_type": "meals", "amount_usd": 50, "expense_date": "2027-01-04"},
            "international",
        ),
    ],
)
def test_missing_or_contradictory_details_are_invalid_args(request_type, details, fragment):
    result = check("E1007", request_type, **details)
    assert result.error.code == ErrorCode.INVALID_ARGS and fragment in result.error.message


def test_unknown_employee():
    result = check("E9999", "pto", start_date="2027-02-01", end_date="2027-02-02")
    assert result.error.code == ErrorCode.EMPLOYEE_NOT_FOUND


# --- Every rule cites a real section that states the rule ----------------------------------------
KEY_FACT = {
    "PTO-R1": "Contractors",
    "PTO-R2": "31",
    "PTO-R3": "pending",
    "PTO-R4": "3 business days",
    "PTO-R5": "department head",
    "RMT-R1": "introductory period",
    "RMT-R2": "intern",
    "RMT-R3": "Portugal",
    "RMT-R4": "30",
    "RMT-R5": "90",
    "RMT-R6": "15 business days",
    "RMT-R7": "5 business days",
    "EXP-R1": "30",
    "EXP-R2": "$25",
    "EXP-R3": "$300",
    "EXP-R4": "$500",
}


@pytest.mark.parametrize("rule_id", sorted(RULES))
def test_rule_cites_a_section_that_states_it(rule_id):
    rule = RULES[rule_id]
    section = PolicyTools().get_section(rule.doc_id, rule.section)
    assert section.section == rule.section, section.error
    assert KEY_FACT[rule_id].lower() in section.text.lower()


def test_the_holiday_file_matches_the_corpus_calendar():
    assert Path(REPO_ROOT / "mock_data" / "holidays.json").exists()
    assert calendar.holidays[date(2027, 1, 18)] == "Martin Luther King Jr. Day"


def test_deadlines_carry_the_weekday_worked_out_in_code():
    # The LLM once wrote "Saturday 7 January 2027"; the tool now gives the day itself.
    from mcp_server.compliance import Deadline

    assert Deadline(what="Submit", by=date(2027, 1, 7)).model_dump()["day"] == (
        "Thursday 7 January 2027"
    )
