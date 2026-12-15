"""Pending actions: only the user's Confirm creates a ticket; single use, own, unexpired."""

from agent.actions import PendingActions
from agent.loop import PendingAction
from agent.mcp_client import ToolCallResult
from tests.agent_fakes import FakeMcp

FIELDS = {"employee_id": "E1007", "category": "pto", "summary": "PTO 13-15 Jan"}
CREATED = {
    "error": None,
    "status": "created (mock)",
    "ticket": {"ticket_id": "HR-1006", **FIELDS},
    "message": "Mock ticket HR-1006 created.",
}


def pending():
    return PendingAction(
        tool="create_mock_hr_ticket",
        arguments=dict(FIELDS),
        preview=dict(FIELDS),
        confirmation_token="SERVER-TOKEN",
    )


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


async def test_confirm_sends_the_token_and_the_previewed_fields():
    actions, mcp = PendingActions(), FakeMcp({"create_mock_hr_ticket": CREATED})
    action_id = actions.add(pending(), "E1007")
    assert "SERVER-TOKEN" not in action_id  # the browser never gets the server token
    outcome = await actions.confirm(action_id, "E1007", mcp)
    assert mcp.calls == [
        (
            "create_mock_hr_ticket",
            {**FIELDS, "confirm": True, "confirmation_token": "SERVER-TOKEN"},
        )
    ]
    assert outcome.status == "created" and outcome.ticket["ticket_id"] == "HR-1006"
    steps = outcome.trace.as_list()
    assert "confirmation_token" not in steps[0]["args"]  # not in the trace or the logs either
    assert steps[1]["output_summary"] == "created HR-1006 (mock)"


async def test_an_action_can_be_used_once():
    actions, mcp = PendingActions(), FakeMcp({"create_mock_hr_ticket": CREATED})
    action_id = actions.add(pending(), "E1007")
    await actions.confirm(action_id, "E1007", mcp)
    again = await actions.confirm(action_id, "E1007", mcp)
    assert again.status == "not_found" and len(mcp.calls) == 1


async def test_cancel_creates_nothing_and_ends_the_action():
    actions, mcp = PendingActions(), FakeMcp({"create_mock_hr_ticket": CREATED})
    action_id = actions.add(pending(), "E1007")
    assert actions.cancel(action_id, "E1007").status == "cancelled"
    assert (await actions.confirm(action_id, "E1007", mcp)).status == "not_found"
    assert mcp.calls == []


async def test_another_employee_cannot_confirm_and_the_owner_still_can():
    actions, mcp = PendingActions(), FakeMcp({"create_mock_hr_ticket": CREATED})
    action_id = actions.add(pending(), "E1007")
    assert (await actions.confirm(action_id, "E1004", mcp)).status == "not_found"
    assert actions.cancel(action_id, "E1004").status == "not_found"
    assert mcp.calls == []
    assert (await actions.confirm(action_id, "E1007", mcp)).status == "created"


async def test_an_expired_action_is_refused():
    clock = Clock()
    actions, mcp = PendingActions(ttl=600, clock=clock), FakeMcp({"create_mock_hr_ticket": CREATED})
    action_id = actions.add(pending(), "E1007")
    clock.now += 601
    outcome = await actions.confirm(action_id, "E1007", mcp)
    assert outcome.status == "expired" and mcp.calls == []


async def test_expired_actions_are_cleared_when_new_ones_arrive():
    clock = Clock()
    actions = PendingActions(ttl=600, clock=clock)
    actions.add(pending(), "E1007")
    clock.now += 601
    actions.add(pending(), "E1007")
    assert len(actions._items) == 1


async def test_a_failure_on_the_server_is_reported():
    down = ToolCallResult("create_mock_hr_ticket", False, None, "MCP_UNAVAILABLE: down", 3, 2)
    actions, mcp = PendingActions(), FakeMcp({"create_mock_hr_ticket": down})
    outcome = await actions.confirm(actions.add(pending(), "E1007"), "E1007", mcp)
    assert outcome.status == "failed" and outcome.ticket is None
    assert outcome.trace.as_list()[1]["error"] == "MCP_UNAVAILABLE: down"
