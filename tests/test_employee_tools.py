"""Employee data tools, called directly: profile, PTO balance and benefits (mock data)."""

import re

import pytest

from mcp_server.employee_tools import EmployeeTools
from mcp_server.errors import ErrorCode
from mcp_server.policy_tools import PolicyTools

tools = EmployeeTools()
ALL_IDS = sorted(tools.employees)


def test_all_twenty_employees_load_in_every_tool():
    assert len(ALL_IDS) == 20
    for eid in ALL_IDS:
        for result in (tools.profile(eid), tools.pto_balance(eid), tools.benefits_status(eid)):
            assert result.error is None, (eid, result.error)


def test_profile_demo_a_persona():
    p = tools.profile("E1004").employee
    assert (p.name, p.employment_type, p.remote_status) == ("Jordan Avery", "full_time", "hybrid")
    assert (p.location.city, p.location.country) == ("Austin", "US")
    assert p.manager.employee_id == "E1006" and p.manager.name  # manager resolved by ID
    assert p.work_abroad_trips == []


def test_profile_shows_an_unapproved_stay_abroad():
    p = tools.profile("E1012").employee
    assert p.temporary_work_location.country == "BR"
    assert p.temporary_work_location.approved is False


def test_ceo_has_no_manager():
    assert tools.profile("E1001").employee.manager is None


def test_pto_demo_b_persona_matches_the_fact_sheet():
    b = tools.pto_balance("E1007").balance
    assert b.eligible and b.available_days == 6.67
    assert (b.carryover_days, b.carryover_expires) == (5.0, "2027-03-31")
    assert "6.67 days = carryover 5 + credited this year 1.67" in b.explanation


def test_pto_new_intern_cannot_use_pto_yet():
    b = tools.pto_balance("E1014").balance
    assert b.usable_from == "2027-02-03"
    assert "can't be taken before 2027-02-03" in b.explanation


def test_pto_contractor_is_not_eligible():
    result = tools.pto_balance("E1009")
    assert result.balance.eligible is False and result.balance.available_days is None
    assert result.policy_refs == ["[POL-PTO-001 §Purpose and Scope]"]


def test_benefits_full_part_time_and_none():
    assert tools.benefits_status("E1007").benefits.medical.plan == "Harbor HDHP"
    part_time = tools.benefits_status("E1013").benefits
    assert part_time.eligibility == "part_time" and part_time.medical.plan == "not_eligible"
    contractor = tools.benefits_status("E1009").benefits
    assert contractor.eligibility == "none" and contractor.retirement_401k is None


def test_benefits_life_event_has_a_deadline_and_a_policy_ref():
    result = tools.benefits_status("E1006")
    assert result.benefits.qualifying_life_event.change_window_ends == "2027-02-18"
    assert "[POL-BEN-006 §Enrollment and Changes › Qualifying life events]" in result.policy_refs


def test_ids_are_normalized():
    assert tools.profile("  e1004 ").employee.employee_id == "E1004"


@pytest.mark.parametrize(
    ("employee_id", "code"),
    [
        ("E9999", ErrorCode.EMPLOYEE_NOT_FOUND),
        ("1004", ErrorCode.INVALID_ARGS),
        ("Jordan Avery", ErrorCode.INVALID_ARGS),
        ("", ErrorCode.INVALID_ARGS),
    ],
)
def test_bad_ids_in_every_tool(employee_id, code):
    for lookup in (tools.profile, tools.pto_balance, tools.benefits_status):
        assert lookup(employee_id).error.code == code


def test_not_found_does_not_reveal_other_employees():
    message = tools.profile("E9999").error.message
    assert not re.search(r"E1\d{3}", message)


def test_every_policy_ref_points_to_a_real_section():
    policies = PolicyTools()
    refs = {
        ref
        for eid in ALL_IDS
        for result in (tools.profile(eid), tools.pto_balance(eid), tools.benefits_status(eid))
        for ref in result.policy_refs
    }
    for ref in refs:
        doc_id, section = re.fullmatch(r"\[(\S+) §(.+)\]", ref).groups()
        assert policies.get_section(doc_id, section).section == section, ref
