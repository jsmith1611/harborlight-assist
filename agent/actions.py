"""Pending actions: ticket previews waiting for the user's Confirm or Cancel (R-4.5).

    actions = PendingActions()
    action_id = actions.add(result.pending_action, "E1007")   # after an agent turn
    outcome = await actions.confirm(action_id, "E1007", mcp)  # the Confirm button
    outcome = actions.cancel(action_id, "E1007")              # the Cancel button

How a ticket gets created, end to end:

    1. the LLM calls create_mock_hr_ticket → the loop forces confirm=false → a preview
    2. the loop takes the server's confirmation token out of the result (the LLM never sees it)
       and returns it in AgentResult.pending_action
    3. the app stores it here and gives the browser only a random action_id
    4. the user clicks Confirm → confirm() sends confirm=true with the token and the exact
       previewed fields → the server checks both and saves the mock ticket

This module is the **only** code that ever sends confirm=true, and it runs only when the person
clicks Confirm. Typing "yes, create it" in the chat doesn't confirm anything: the agent can only
make a new preview. So no prompt, and no instruction injected into a document, can create a
ticket.

Each action is single-use, belongs to the employee who asked for it, and expires with the
server's token (600 s). Kept in memory: a restart drops pending previews, which only means the
user asks again (documented limitation; one app process on the host).
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from agent.loop import PendingAction
from agent.mcp_client import McpConnection
from agent.trace import Trace, summarize

TTL_SECONDS = 600  # the same as the server's token (mcp_server/action_tools.py)

Status = Literal["created", "cancelled", "expired", "not_found", "failed"]
MESSAGES: dict[Status, str] = {
    "cancelled": "Cancelled. Nothing was created.",
    "expired": "This preview has expired. Ask again and I'll prepare a new one.",
    "not_found": "There is no pending action with that ID (already used or cancelled).",
    "failed": "The ticket could not be created. Please ask again to get a new preview.",
}


@dataclass
class ActionOutcome:
    status: Status
    message: str
    ticket: dict[str, Any] | None = None
    trace: Trace = field(default_factory=Trace)


@dataclass
class _Stored:
    action: PendingAction
    employee_id: str | None
    expires_at: float


class PendingActions:
    def __init__(self, ttl: float = TTL_SECONDS, clock: Callable[[], float] = time.monotonic):
        self._ttl, self._clock = ttl, clock
        self._items: dict[str, _Stored] = {}

    def add(self, action: PendingAction, employee_id: str | None) -> str:
        """Store a preview; return the action_id the browser gets (never the server token)."""
        self._drop_expired()
        action_id = secrets.token_urlsafe(12)
        self._items[action_id] = _Stored(action, employee_id, self._clock() + self._ttl)
        return action_id

    async def confirm(
        self, action_id: str, employee_id: str | None, mcp: McpConnection
    ) -> ActionOutcome:
        stored, problem = self._take(action_id, employee_id)
        if problem:
            return problem
        assert stored is not None
        arguments = {
            **stored.action.arguments,
            "confirm": True,
            "confirmation_token": stored.action.confirmation_token,
        }
        outcome = ActionOutcome(status="failed", message=MESSAGES["failed"])
        visible = {k: v for k, v in arguments.items() if k != "confirmation_token"}
        outcome.trace.add("tool_call", tool=stored.action.tool, args=visible)
        result = await mcp.call_tool(stored.action.tool, arguments)
        outcome.trace.add(
            "tool_result",
            tool=stored.action.tool,
            output_summary=summarize(stored.action.tool, result.content) if result.ok else None,
            duration_ms=result.duration_ms,
            error=None if result.ok else result.error,
        )
        if result.ok and result.content and result.content.get("ticket"):
            outcome.status, outcome.ticket = "created", result.content["ticket"]
            outcome.message = result.content.get("message") or "Mock ticket created."
        return outcome

    def cancel(self, action_id: str, employee_id: str | None) -> ActionOutcome:
        _, problem = self._take(action_id, employee_id)
        return problem or ActionOutcome(status="cancelled", message=MESSAGES["cancelled"])

    def _take(
        self, action_id: str, employee_id: str | None
    ) -> tuple[_Stored | None, ActionOutcome | None]:
        """Remove and return the action (single use), or the reason it can't be used."""
        stored = self._items.get(action_id)
        if stored is None or stored.employee_id != employee_id:
            # Someone else's action looks the same as a missing one: no hint that it exists.
            return None, ActionOutcome(status="not_found", message=MESSAGES["not_found"])
        del self._items[action_id]
        if self._clock() > stored.expires_at:
            return None, ActionOutcome(status="expired", message=MESSAGES["expired"])
        return stored, None

    def _drop_expired(self) -> None:
        now = self._clock()
        for action_id in [a for a, s in self._items.items() if now > s.expires_at]:
            del self._items[action_id]
