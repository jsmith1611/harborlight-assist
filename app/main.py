"""The web app: the chat API and the page that uses it (R-6).

    uvicorn app.main:app --port 8000

    GET  /                           the chat page (app/static/)
    GET  /health                     MCP, index and LLM status (R-6.3)
    GET  /employees                  demo personas for the picker
    GET  /demo-tasks                 the two demo questions, ready to run (R-6.4)
    POST /chat                       a question → answer, citations, trace, pending action (R-6.2)
    POST /actions/{id}/confirm       the Confirm button: creates the mock ticket
    POST /actions/{id}/cancel        the Cancel button

At startup (the lifespan) the app starts the MCP server as a subprocess and connects to it
(agent/mcp_client.py), and builds the LLM client from the environment. Both live for as long
as the app does. If the MCP server can't start, the app still starts and /health says
"degraded"; /chat then answers that the tools are unavailable.

Confirm and Cancel are separate endpoints, not a flag on /chat: confirming isn't something you
say in a chat, it's a button (agent/actions.py). The browser only ever gets an action_id.
"""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent.actions import TTL_SECONDS, PendingActions
from agent.llm import Llm, OpenAICompatibleLlm
from agent.loop import run_agent
from agent.mcp_client import McpConnection
from agent.tracelog import log_action, log_turn
from app.citations import citations_with_snippets
from app.memory import container_memory
from app.sessions import Sessions
from rag.index_info import read_build_info

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
log = logging.getLogger("app")
STATIC = Path(__file__).parent / "static"
MOCK_DATA = Path(os.getenv("MOCK_DATA_DIR", Path(__file__).resolve().parents[1] / "mock_data"))
VERSION = os.getenv("RENDER_GIT_COMMIT", "dev")[:7]
EMPLOYEE_ID = r"^E\d{4}$"

DEMO_TASKS = [
    {
        "id": "A",
        "title": "Work from Lisbon for six weeks",
        "employee_id": "E1004",
        "message": "I want to work from Lisbon from 1 February to 14 March. Is that allowed, and "
        "what do I need to do?",
    },
    {
        "id": "B",
        "title": "Time off next week, with an email and a ticket",
        "employee_id": "E1007",
        "message": "Can I take next Wednesday to Friday off? If so, draft an email to my manager "
        "and open a ticket for it.",
    },
]


# --- Request and response shapes ------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    employee_id: str | None = Field(default=None, pattern=EMPLOYEE_ID)
    session_id: str | None = Field(default=None, max_length=64)


class ActionRequest(BaseModel):
    employee_id: str | None = Field(default=None, pattern=EMPLOYEE_ID)


# --- The app --------------------------------------------------------------------------------
def create_app(llm: Llm | None = None, mcp: McpConnection | None = None) -> FastAPI:
    """Build the app. Tests pass a scripted LLM and/or a fake MCP connection."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.llm = llm or OpenAICompatibleLlm.from_env()
        app.state.mcp = mcp or McpConnection()
        app.state.actions = PendingActions()
        app.state.sessions = Sessions()
        if mcp is None:  # a fake passed in by a test is already "connected"
            if await app.state.mcp.start():
                log.info("MCP connected: %d tools", len(app.state.mcp.tools))
            else:
                log.warning("MCP unavailable: %s", app.state.mcp.last_error)
        yield
        if mcp is None:
            await app.state.mcp.stop()

    app = FastAPI(title="Harborlight Assist", version=VERSION, lifespan=lifespan)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": "Something went wrong on our side. Please try again."},
        )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        connected = (await app.state.mcp.health()).get("status") == "ok"
        build = read_build_info()
        llm_state = {
            "provider": getattr(app.state.llm, "provider", "test"),
            "model": getattr(app.state.llm, "model", "scripted"),
            "configured": getattr(app.state.llm, "configured", True),
        }
        ok = connected and build is not None and llm_state["configured"]
        return {
            "status": "ok" if ok else "degraded",
            "mcp": {
                "connected": connected,
                "tools": sorted(t.name for t in app.state.mcp.tools),
                "last_error": None if connected else getattr(app.state.mcp, "last_error", None),
            },
            "index": {
                "chunks": (build or {}).get("chunks"),
                "docs": (build or {}).get("documents"),
                "embed_model": (build or {}).get("embed_model"),
            },
            "llm": llm_state,
            "memory": container_memory(),  # None when not running in a Linux container
            "version": VERSION,
        }

    @app.get("/employees")
    async def employees() -> list[dict[str, str]]:
        data = json.loads((MOCK_DATA / "employees.json").read_text(encoding="utf-8"))
        return [
            {"employee_id": e["employee_id"], "name": e["name"], "title": e["title"]}
            for e in data["employees"]
        ]

    @app.get("/demo-tasks")
    async def demo_tasks() -> list[dict[str, str]]:
        return DEMO_TASKS

    @app.post("/chat")
    async def chat(body: ChatRequest) -> dict[str, Any]:
        started = time.perf_counter()
        session_id, session = app.state.sessions.get(body.session_id, body.employee_id)
        result = await run_agent(
            body.message, body.employee_id, app.state.llm, app.state.mcp, history=session.messages
        )
        latency_ms = round((time.perf_counter() - started) * 1000)
        app.state.sessions.add_turn(session, body.message, result.answer)
        log_turn(result, body.message, body.employee_id, duration_ms=latency_ms)

        pending = None
        if result.pending_action:
            action_id = app.state.actions.add(result.pending_action, body.employee_id)
            pending = {
                "action_id": action_id,
                "tool": result.pending_action.tool,
                "preview": result.pending_action.preview,
                "expires_in_seconds": TTL_SECONDS,
            }
        return {
            "answer": result.answer,
            "citations": citations_with_snippets(result.citations, result.tool_results),
            "trace": result.trace.as_list(),
            "pending_action": pending,
            "escalated": bool(result.precheck and result.precheck.sensitive),
            "latency_ms": latency_ms,
            "session_id": session_id,
            "stopped": result.stopped,
            "retry_after": result.retry_after,
        }

    @app.post("/actions/{action_id}/confirm")
    async def confirm(action_id: str, body: ActionRequest) -> dict[str, Any]:
        outcome = await app.state.actions.confirm(action_id, body.employee_id, app.state.mcp)
        log_action(outcome, action_id, body.employee_id)
        return _action_response(outcome)

    @app.post("/actions/{action_id}/cancel")
    async def cancel(action_id: str, body: ActionRequest) -> dict[str, Any]:
        outcome = app.state.actions.cancel(action_id, body.employee_id)
        log_action(outcome, action_id, body.employee_id)
        return _action_response(outcome)

    if STATIC.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:
        index = STATIC / "index.html"
        if not index.exists():
            raise HTTPException(404, "The chat page hasn't been built yet.")
        return FileResponse(index)

    return app


def _action_response(outcome) -> dict[str, Any]:
    if outcome.status == "not_found":
        raise HTTPException(404, outcome.message)
    return {
        "status": outcome.status,
        "message": outcome.message,
        "ticket": outcome.ticket,
        "trace": outcome.trace.as_list(),
    }


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
app = create_app()
