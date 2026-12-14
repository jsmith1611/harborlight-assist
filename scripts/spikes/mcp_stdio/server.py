"""Spike: minimal MCP server over stdio (mcp 2.x MCPServer, formerly FastMCP).

Throwaway code to prove the transport. Not the real mcp_server/.
Run directly for MCP Inspector:  python scripts/spikes/mcp_stdio/server.py
"""

import logging
import sys

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

# stdout carries JSON-RPC. All logging must go to stderr or it corrupts the protocol stream.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[spike-server] %(message)s")
log = logging.getLogger("spike-server")

server = MCPServer("harborlight-spike", version="0.0.1")

BALANCES = {"E1001": 11.5, "E1007": 1.5}


class PtoBalance(BaseModel):
    employee_id: str
    available_days: float
    accrual_rate: float = Field(description="Days accrued per month")


class ToolError(BaseModel):
    code: str
    message: str


class PtoBalanceResult(BaseModel):
    balance: PtoBalance | None = None
    error: ToolError | None = None


@server.tool()
def check_pto_balance(employee_id: str) -> PtoBalanceResult:
    """Return the PTO balance for an employee (spike: hard-coded data)."""
    log.info("check_pto_balance(%s)", employee_id)
    if employee_id not in BALANCES:
        return PtoBalanceResult(
            error=ToolError(code="EMPLOYEE_NOT_FOUND", message=f"No employee {employee_id}")
        )
    return PtoBalanceResult(
        balance=PtoBalance(
            employee_id=employee_id, available_days=BALANCES[employee_id], accrual_rate=1.25
        )
    )


@server.tool()
def explode(reason: str) -> str:
    """Always raises, to see how an unhandled tool exception reaches the client."""
    raise RuntimeError(f"boom: {reason}")


if __name__ == "__main__":
    server.run("stdio")
