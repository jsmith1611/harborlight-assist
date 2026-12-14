"""Action tools: email drafts (never sent) and the mock ticket's confirmation flow (R-4.5)."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from mcp_server import action_tools
from mcp_server.action_tools import ActionTools
from mcp_server.employee_tools import EmployeeTools
from mcp_server.errors import ErrorCode
from rag.parsers import REPO_ROOT

DEMO_B = {
    "employee_id": "E1007",
    "category": "pto",
    "summary": "PTO 2027-01-13 to 2027-01-15",
    "priority": "normal",
}


@pytest.fixture
def actions(tmp_path):
    return ActionTools(EmployeeTools(), runtime_dir=tmp_path)


def saved(actions):
    path = actions.runtime_dir / "tickets.json"
    return json.loads(path.read_text(encoding="utf-8"))["tickets"] if path.exists() else []


# --- Email drafts ----------------------------------------------------------------------------
def test_demo_b_email_goes_to_the_manager_and_is_not_sent(actions):
    draft = actions.draft_email(
        "E1007", "manager", "PTO request: 13–15 January", "I'd like to take PTO.", "3 days."
    ).draft
    assert (draft.to_name, draft.to_email) == ("Casey Morgan", "casey.morgan@harborlight.example")
    assert draft.from_name == "Riley Chen" and draft.status == "draft (not sent)"
    assert draft.body.startswith("Hi Casey,\n\nI'd like to take PTO.\n\n3 days.")
    assert draft.body.endswith("Thanks,\nRiley Chen")


def test_email_to_hr_goes_to_people_operations(actions):
    draft = actions.draft_email("E1004", "hr", "Question", "Can I work from Lisbon?", "").draft
    assert draft.to_email == "people@harborlight.example"
    assert draft.body.startswith("Hi People Operations team,")


def test_email_to_the_manager_of_someone_without_one(actions):
    result = actions.draft_email("E1001", "manager", "Hi", "Hello", "")
    assert result.error.code == ErrorCode.INVALID_ARGS and "'hr'" in result.error.message


def test_email_needs_a_subject_and_purpose(actions):
    assert actions.draft_email("E1007", "hr", " ", "x", "").error.code == ErrorCode.INVALID_ARGS
    assert actions.draft_email("E9999", "hr", "s", "p", "").error.code == (
        ErrorCode.EMPLOYEE_NOT_FOUND
    )


# --- Ticket confirmation flow -----------------------------------------------------------------
def test_preview_creates_nothing(actions):
    result = actions.ticket(**DEMO_B)
    assert result.status == "preview" and result.confirmation_token
    assert result.acknowledge == "within 3 business days"
    assert saved(actions) == []


def test_confirm_with_the_preview_token_creates_a_mock_ticket(actions):
    token = actions.ticket(**DEMO_B).confirmation_token
    result = actions.ticket(**DEMO_B, confirm=True, confirmation_token=token)
    assert result.status == "created (mock)"
    ticket = result.ticket
    assert (ticket.ticket_id, ticket.assigned_to, ticket.mock) == ("HR-1006", "E1005", True)
    assert (ticket.created_at, ticket.status) == ("2027-01-06", "open")
    assert [t["ticket_id"] for t in saved(actions)] == ["HR-1006"]


@pytest.mark.parametrize("token", [None, "", "made-up-token"])
def test_confirm_without_a_valid_token_is_refused(actions, token):
    actions.ticket(**DEMO_B)  # a preview exists, but its token isn't supplied
    result = actions.ticket(**DEMO_B, confirm=True, confirmation_token=token)
    assert result.error.code == ErrorCode.CONFIRMATION_REQUIRED
    assert saved(actions) == []


def test_details_changed_after_the_preview_are_refused(actions):
    token = actions.ticket(**DEMO_B).confirmation_token
    changed = {**DEMO_B, "summary": "PTO 2027-01-13 to 2027-01-29"}
    result = actions.ticket(**changed, confirm=True, confirmation_token=token)
    assert result.error.code == ErrorCode.CONFIRMATION_REQUIRED
    assert "differ" in result.error.message and saved(actions) == []


def test_a_token_works_only_once(actions):
    token = actions.ticket(**DEMO_B).confirmation_token
    assert actions.ticket(**DEMO_B, confirm=True, confirmation_token=token).ticket
    again = actions.ticket(**DEMO_B, confirm=True, confirmation_token=token)
    assert again.error.code == ErrorCode.CONFIRMATION_REQUIRED
    assert len(saved(actions)) == 1


def test_an_expired_token_is_refused(actions, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(action_tools.time, "monotonic", lambda: clock[0])
    token = actions.ticket(**DEMO_B).confirmation_token
    clock[0] += action_tools.TOKEN_TTL_SECONDS + 1
    result = actions.ticket(**DEMO_B, confirm=True, confirmation_token=token)
    assert result.error.code == ErrorCode.CONFIRMATION_REQUIRED


def test_two_confirms_racing_for_one_token_create_one_ticket(actions):
    token = actions.ticket(**DEMO_B).confirmation_token
    with ThreadPoolExecutor(8) as pool:
        results = list(
            pool.map(
                lambda _: actions.ticket(**DEMO_B, confirm=True, confirmation_token=token),
                range(8),
            )
        )
    assert sum(r.ticket is not None for r in results) == 1
    assert len(saved(actions)) == 1


def test_ticket_numbers_continue_across_server_restarts(tmp_path):
    for expected in ("HR-1006", "HR-1007"):
        fresh = ActionTools(EmployeeTools(), runtime_dir=tmp_path)  # a new server process
        token = fresh.ticket(**DEMO_B).confirmation_token
        result = fresh.ticket(**DEMO_B, confirm=True, confirmation_token=token)
        assert result.ticket.ticket_id == expected


def test_bad_ticket_input(actions):
    assert actions.ticket(**{**DEMO_B, "summary": "  "}).error.code == ErrorCode.INVALID_ARGS
    assert actions.ticket(**{**DEMO_B, "employee_id": "E9999"}).error.code == (
        ErrorCode.EMPLOYEE_NOT_FOUND
    )


def test_the_committed_mock_data_is_never_written(actions):
    seed = REPO_ROOT / "mock_data" / "tickets.json"
    before = hashlib.sha256(seed.read_bytes()).hexdigest()
    token = actions.ticket(**DEMO_B).confirmation_token
    actions.ticket(**DEMO_B, confirm=True, confirmation_token=token)
    assert hashlib.sha256(seed.read_bytes()).hexdigest() == before
