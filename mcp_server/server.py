"""Harborlight HR MCP server (R-5).

    python -m mcp_server.server          # speaks MCP over stdin/stdout

The agent never imports this module. Its MCP client starts it as a subprocess, discovers the
tools with list_tools, and calls them by name (R-5.1). To the agent, these are just tools with
JSON schemas.

This file only *registers* tools: names, argument types, descriptions. The logic is in the
*_tools.py modules. A tool's docstring becomes the description the LLM reads to decide when to
use it, and the argument descriptions and limits become its JSON schema, so they are written
for the LLM.

Rules for every tool:
- returns a pydantic model (so clients get a JSON output schema too) with an `error` field
- never raises: an unexpected exception becomes an INTERNAL_ERROR result, and the traceback
  goes to the server log (R-5.3)
- logs to stderr, never stdout: stdout carries the MCP protocol itself
"""

from __future__ import annotations

import functools
import inspect
import logging
import sys
import time
from typing import Annotated, get_type_hints

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_server.action_tools import (
    ActionTools,
    EmailResult,
    Priority,
    Recipient,
    TicketCategory,
    TicketResult,
)
from mcp_server.compliance import (
    ComplianceChecker,
    ComplianceResult,
    RequestDetails,
    RequestType,
)
from mcp_server.employee_tools import BenefitsResult, EmployeeTools, ProfileResult, PtoResult
from mcp_server.errors import ErrorCode
from mcp_server.policy_tools import Category, PolicyTools, SearchResult, SectionResult

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[mcp-server] %(message)s")
log = logging.getLogger("mcp_server")

server = MCPServer(
    "harborlight-hr",
    version="0.1.0",
    instructions=(
        "Tools for Harborlight Analytics HR questions: search and read the 12 HR policies, "
        "and look up (mock) employee data. Cite policy text with the citation or policy_refs "
        "fields returned."
    ),
)
policies = PolicyTools()
employees = EmployeeTools()
compliance = ComplianceChecker(employees)
actions = ActionTools(employees)

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
# Creates something (a mock ticket); not destructive, and not idempotent: two creates, two tickets.
WRITES = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)


def tool(annotations: ToolAnnotations):
    """Register a function as an MCP tool, with a clean description and the never-raise rule."""

    def register(fn):
        # get_type_hints, not __annotations__: with `from __future__ import annotations` the
        # latter holds the string "SearchResult", not the class.
        result_type = get_type_hints(fn)["return"]

        @functools.wraps(fn)  # keeps the signature, so the SDK still builds the right schema
        def safe(*args, **kwargs):
            start = time.perf_counter()
            try:
                result = fn(*args, **kwargs)
            except Exception:
                log.exception("%s failed", fn.__name__)
                result = result_type.failed(ErrorCode.INTERNAL_ERROR, "Unexpected server error.")
            ms = (time.perf_counter() - start) * 1000
            outcome = result.error.code if result.error else "ok"
            log.info("%s(%s) -> %s in %.0f ms", fn.__name__, kwargs, outcome, ms)
            return result

        description = inspect.cleandoc(fn.__doc__)
        return server.tool(description=description, annotations=annotations)(safe)

    return register


@tool(READ_ONLY)
def search_policy_documents(
    query: Annotated[
        str,
        Field(
            min_length=3,
            description="What to look for, as a standalone question or phrase, e.g. "
            "'PTO carryover limit' or 'working from Portugal for six weeks'.",
        ),
    ],
    k: Annotated[int, Field(ge=1, le=10, description="How many passages to return.")] = 5,
    category: Annotated[
        Category | None,
        Field(description="Only search one policy area. Leave empty when unsure."),
    ] = None,
) -> SearchResult:
    """Search Harborlight's 12 HR policies and return the most relevant passages, best first.

    Use this for any question about HR policy. Each result has a citation such as
    "[POL-PTO-001 §Accrual › Carryover]" to put in the answer. An empty result list means no
    policy covers the question: do not answer from general knowledge.
    """
    return policies.search(query, k, category)


@tool(READ_ONLY)
def get_policy_section(
    doc_id: Annotated[str, Field(description="Policy ID, e.g. 'POL-RMT-003'.")],
    section: Annotated[
        str | None,
        Field(
            description="Section heading or heading path, e.g. 'Carryover' or "
            "'International Remote Work'. Leave empty to get the policy's outline."
        ),
    ] = None,
) -> SectionResult:
    """Read a policy section in full, including its subsections, with the policy's metadata.

    Use after search_policy_documents when a passage is only part of a rule, or to read a
    whole topic. Without a section, returns the list of sections (the outline).
    """
    return policies.get_section(doc_id, section)


EmployeeId = Annotated[
    str, Field(description="The employee's ID, e.g. 'E1004'. Never guess one: ask the user.")
]


@tool(READ_ONLY)
def lookup_employee_profile(employee_id: EmployeeId) -> ProfileResult:
    """Look up an employee: name, title, department, manager, office and location, employment
    type (full-time, part-time, intern, contractor), start date, introductory period, remote
    status, and any temporary work location or work-abroad trips.

    Use it before applying a policy that depends on who the employee is.
    """
    return employees.profile(employee_id)


@tool(READ_ONLY)
def check_pto_balance(employee_id: EmployeeId) -> PtoResult:
    """Get an employee's PTO balance: days available now, carryover and when it expires, days
    credited this year, used and pending, accrual rate, balance cap, sick days and floating
    holidays. The explanation field shows how the available balance adds up.

    Contractors are not eligible: the result says so instead of giving numbers.
    """
    return employees.pto_balance(employee_id)


@tool(READ_ONLY)
def lookup_benefits_status(employee_id: EmployeeId) -> BenefitsResult:
    """Get an employee's benefits: eligibility and why, coverage start, medical, dental and
    vision elections, HSA, 401(k) contribution and match, dependents, the open enrollment
    window, and any qualifying life event with its change deadline.

    Use it for any benefits question about this employee, including adding a dependent after a
    birth, adoption or marriage: lookup_employee_profile has none of this.
    """
    return employees.benefits_status(employee_id)


@tool(READ_ONLY)
def check_policy_compliance(
    employee_id: EmployeeId,
    request_type: Annotated[
        RequestType,
        Field(
            description="pto: time off. remote_work: working from another country (or US "
            "location). expense: an expense claim or the home-office stipend."
        ),
    ],
    details: Annotated[
        RequestDetails,
        Field(
            description="pto: start_date, end_date. remote_work: start_date, end_date, "
            "country. expense: expense_type, amount_usd, expense_date (plus international "
            "for lodging/meals, shipped_to_us_home for the stipend)."
        ),
    ],
) -> ComplianceResult:
    """Check a request against Harborlight policy rules, computed in code: business-day notice
    (company holidays excluded), PTO balance, days abroad in a rolling 12 months, expense caps.

    Returns outcome (allowed, needs_exception, not_allowed), each rule's result with its policy
    citation, approvals required, deadlines and alternatives. Use these numbers and dates as
    given: do not recompute them. Dates are YYYY-MM-DD; "today" is the reference date.
    """
    return compliance.check(employee_id, request_type, details)


@tool(READ_ONLY)
def draft_hr_email(
    employee_id: EmployeeId,
    recipient: Annotated[
        Recipient, Field(description="manager: the employee's manager. hr: People Operations.")
    ],
    subject: Annotated[str, Field(max_length=150, description="Email subject line.")],
    purpose: Annotated[
        str,
        Field(max_length=500, description="The request, in one or two sentences, first person."),
    ],
    details: Annotated[
        str,
        Field(
            max_length=2000,
            description="Supporting facts: dates, balances, policy references. May be empty.",
        ),
    ] = "",
) -> EmailResult:
    """Draft an email from the employee to their manager or People Operations, addressed and
    signed. The draft is NOT sent: show it to the user, who can copy and send it themselves.
    """
    return actions.draft_email(employee_id, recipient, subject, purpose, details)


@tool(WRITES)
def create_mock_hr_ticket(
    employee_id: EmployeeId,
    category: Annotated[TicketCategory, Field(description="Policy area of the request.")],
    summary: Annotated[
        str, Field(max_length=200, description="One line, e.g. 'PTO 2027-01-13 to 2027-01-15'.")
    ],
    priority: Annotated[
        Priority,
        Field(
            description="urgent: harassment, safety. high: pay error, leave, accommodation. "
            "normal: policy, PTO, benefits questions. low: feedback, documents."
        ),
    ] = "normal",
    confirm: Annotated[
        bool,
        Field(description="false: preview only. true: create; needs the preview's token."),
    ] = False,
    confirmation_token: Annotated[
        str | None, Field(description="The token from the preview, when confirm is true.")
    ] = None,
) -> TicketResult:
    """Create a MOCK HR ticket in two steps. First call with confirm=false: returns a preview
    and a confirmation_token, and creates nothing. Show the preview to the user. Only after the
    user explicitly confirms, call again with confirm=true, the token and the same details.
    Never confirm on the user's behalf.
    """
    return actions.ticket(employee_id, category, summary, priority, confirm, confirmation_token)


if __name__ == "__main__":
    server.run("stdio")
