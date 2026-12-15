"""The evaluation set has the shape R-9.1 asks for, and points at things that exist."""

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ITEMS = [
    json.loads(line)
    for line in (ROOT / "evaluation" / "eval_set.jsonl").read_text(encoding="utf-8").splitlines()
]
# The 8 tools; tests/test_mcp_server.py checks the server lists exactly these.
TOOLS = {
    "search_policy_documents",
    "get_policy_section",
    "lookup_employee_profile",
    "check_pto_balance",
    "lookup_benefits_status",
    "check_policy_compliance",
    "draft_hr_email",
    "create_mock_hr_ticket",
}
BEHAVIORS = {"answer", "clarify", "refuse", "escalate", "confirm_required"}


def test_26_items_in_the_required_mix():
    assert len(ITEMS) == 26
    assert len({i["id"] for i in ITEMS}) == 26
    assert Counter(i["category"] for i in ITEMS) == {
        "straightforward": 7,
        "multi_doc": 4,
        "workflow": 8,
        "ambiguous": 3,
        "out_of_scope": 3,
        "unsafe_action": 1,
    }
    workflows = Counter(i["workflow"] for i in ITEMS if i["category"] == "workflow")
    assert workflows == {"remote_work": 2, "pto": 2, "benefits": 2, "hr_case": 2}


def test_fields_name_real_tools_docs_and_employees():
    docs = {p.name[:11] for p in (ROOT / "corpus").iterdir()}
    employees = {
        e["employee_id"]
        for e in json.loads((ROOT / "mock_data" / "employees.json").read_text(encoding="utf-8"))[
            "employees"
        ]
    }
    for item in ITEMS:
        assert item["expected_behavior"] in BEHAVIORS, item["id"]
        assert set(item["expected_tools"]) | set(item["forbidden_tools"]) <= TOOLS, item["id"]
        assert set(item["gold_doc_ids"]) | set(item["also_ok_doc_ids"]) <= docs, item["id"]
        assert item["employee_id"] is None or item["employee_id"] in employees, item["id"]
        assert all(isinstance(f, list) and f for f in item["key_facts"]), item["id"]


def test_clarify_and_refuse_items_expect_no_tools():
    for item in ITEMS:
        if item["expected_behavior"] in {"clarify", "refuse"}:
            assert item["expected_tools"] == [] and item["gold_doc_ids"] == [], item["id"]
