"""Action tools: draft an email (never sent) and create a mock HR ticket (only after confirmation).

    draft_hr_email          addresses and formats an email to the manager or People Operations;
                            returns the text. Nothing is sent, ever.
    create_mock_hr_ticket   two calls:
                            1. confirm=false → a preview and a confirmation_token; nothing saved
                            2. confirm=true + that token + the same fields → ticket saved to
                               runtime/tickets.json (git-ignored), never to mock_data/

How the confirmation token protects the ticket (R-4.5):
- A preview stores its exact fields under a random token. Tokens are single-use and expire
  after 10 minutes.
- Creating needs a live token *and* the same fields as the preview, so a caller can't preview
  one ticket and create a different one, or create one without any preview.
- What the server can't know is whether a *person* confirmed. That gate is in the agent
  (Phase 4): the app keeps the token, shows the preview with Confirm / Cancel, and only the
  Confirm button sends confirm=true. The LLM never gets to confirm on its own.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from mcp_server.employee_tools import EmployeeTools
from mcp_server.errors import ErrorCode, ToolResult
from rag.parsers import REPO_ROOT

RUNTIME_DIR = Path(os.getenv("RUNTIME_DIR", REPO_ROOT / "runtime"))
PEOPLE_OPS = ("People Operations", "people@harborlight.example")
CASE_OWNER = "E1005"  # Lena Hartwell, HR Business Partner, owns new cases (fact sheet §16)
TOKEN_TTL_SECONDS = 600

Recipient = Literal["manager", "hr"]
TicketCategory = Literal[
    "pto",
    "holidays",
    "remote_work",
    "expenses",
    "security",
    "benefits",
    "onboarding",
    "equipment",
    "leave",
    "conduct",
    "payroll",
    "hr_cases",
    "other",
]
Priority = Literal["low", "normal", "high", "urgent"]

# POL-ESC-012 §Priorities: how quickly People Operations acknowledges a case.
ACKNOWLEDGE = {
    "urgent": "within 4 business hours",
    "high": "within 1 business day",
    "normal": "within 3 business days",
    "low": "within 5 business days",
}


# --- Output models ----------------------------------------------------------------------------
class EmailDraft(BaseModel):
    to_name: str
    to_email: str
    from_name: str
    from_email: str
    subject: str
    body: str
    status: str = "draft (not sent)"


class EmailResult(ToolResult):
    draft: EmailDraft | None = None


class TicketFields(BaseModel):
    employee_id: str
    category: str
    summary: str
    priority: str


class Ticket(TicketFields):
    ticket_id: str
    status: str
    created_at: str
    assigned_to: str
    mock: bool = True


class TicketResult(ToolResult):
    status: Literal["preview", "created (mock)"] | None = None
    preview: TicketFields | None = None
    confirmation_token: str | None = None
    expires_in_seconds: int | None = None
    ticket: Ticket | None = None
    acknowledge: str | None = None  # People Operations' response time for this priority
    message: str = ""


# --- The tools --------------------------------------------------------------------------------
class ActionTools:
    def __init__(
        self,
        employees: EmployeeTools,
        runtime_dir: Path = RUNTIME_DIR,
        today: date | None = None,
    ):
        self.employees = employees
        self.runtime_dir = runtime_dir
        self.today = today or date.fromisoformat(os.getenv("REFERENCE_DATE", employees.as_of))
        self._pending: dict[str, tuple[TicketFields, float]] = {}  # token → (fields, expiry)
        self._lock = threading.Lock()  # tool calls may run concurrently

    def draft_email(
        self, employee_id: str, recipient: str, subject: str, purpose: str, details: str
    ) -> EmailResult:
        eid, problem = self.employees._check_id(employee_id)
        if problem:
            return EmailResult.failed(*problem)
        subject, purpose, details = subject.strip(), purpose.strip(), details.strip()
        if not subject or not purpose:
            return EmailResult.failed(ErrorCode.INVALID_ARGS, "subject and purpose are required.")
        sender = self.employees.employees[eid]
        if recipient == "manager":
            manager_id = sender["manager_id"]
            if not manager_id:
                return EmailResult.failed(
                    ErrorCode.INVALID_ARGS,
                    f"{eid} has no manager on record; use recipient 'hr' instead.",
                )
            manager = self.employees.employees[manager_id]
            to_name, to_email = manager["name"], manager["email"]
            greeting = manager["name"].split()[0]  # first name
        else:
            to_name, to_email = PEOPLE_OPS
            greeting = "People Operations team"
        body = f"Hi {greeting},\n\n{purpose}"
        if details:
            body += f"\n\n{details}"
        body += f"\n\nThanks,\n{sender['name']}"
        return EmailResult(
            draft=EmailDraft(
                to_name=to_name,
                to_email=to_email,
                from_name=sender["name"],
                from_email=sender["email"],
                subject=subject,
                body=body,
            )
        )

    def ticket(
        self,
        employee_id: str,
        category: str,
        summary: str,
        priority: str,
        confirm: bool = False,
        confirmation_token: str | None = None,
    ) -> TicketResult:
        eid, problem = self.employees._check_id(employee_id)
        if problem:
            return TicketResult.failed(*problem)
        summary = " ".join(summary.split())
        if not summary:
            return TicketResult.failed(ErrorCode.INVALID_ARGS, "summary is required.")
        fields = TicketFields(
            employee_id=eid, category=category, summary=summary, priority=priority
        )

        with self._lock:
            now = time.monotonic()
            self._pending = {t: p for t, p in self._pending.items() if p[1] > now}  # drop expired
            if not confirm:
                token = secrets.token_urlsafe(16)
                self._pending[token] = (fields, now + TOKEN_TTL_SECONDS)
                return TicketResult(
                    status="preview",
                    preview=fields,
                    confirmation_token=token,
                    expires_in_seconds=TOKEN_TTL_SECONDS,
                    acknowledge=ACKNOWLEDGE[priority],
                    message="Nothing has been created. Show this preview to the user; create "
                    "the ticket only if they confirm.",
                )

            pending = self._pending.get(confirmation_token or "")
            if pending is None:
                return TicketResult.failed(
                    ErrorCode.CONFIRMATION_REQUIRED,
                    "No valid confirmation token (missing, used or expired). Call again with "
                    "confirm=false to get a preview the user can confirm.",
                )
            if pending[0] != fields:
                return TicketResult.failed(
                    ErrorCode.CONFIRMATION_REQUIRED,
                    "The ticket details differ from the confirmed preview. Preview the new "
                    "details and ask the user to confirm them.",
                )
            del self._pending[confirmation_token]  # single use
            ticket = self._save(fields)
        return TicketResult(
            status="created (mock)",
            ticket=ticket,
            acknowledge=ACKNOWLEDGE[priority],
            message=f"Mock ticket {ticket.ticket_id} created. No real HR system was contacted.",
        )

    def _save(self, fields: TicketFields) -> Ticket:
        """Append to runtime/tickets.json. Numbers continue after the seed tickets."""
        path = self.runtime_dir / "tickets.json"
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"tickets": []}
        seed_next = self.employees._json("tickets.json")["next_ticket_number"]
        used = [int(t["ticket_id"].split("-")[1]) for t in saved["tickets"]]
        number = max([seed_next, *(n + 1 for n in used)])
        ticket = Ticket(
            **fields.model_dump(),
            ticket_id=f"HR-{number}",
            status="open",
            created_at=self.today.isoformat(),
            assigned_to=CASE_OWNER,
        )
        saved["tickets"].append(ticket.model_dump())
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        tmp.replace(path)  # atomic: a crash mid-write can't leave a half-written file
        return ticket
