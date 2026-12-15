"""The trace log: one JSON line per question, and one per Confirm / Cancel (R-4.3).

    log_turn(result, question="Can I take...", employee_id="E1007", duration_ms=8123)
    log_action(outcome, action_id, employee_id)

Each turn's line has the question, the pre-check, every trace step, the full tool outputs (the
trace panel only shows one-line summaries), the answer, timings and token counts. The
evaluation reads these lines, and they are what you open when an answer looks wrong.

    {"ts": "2026-12-14T21:03:11Z", "kind": "turn", "employee_id": "E1007",
     "question": "...", "answer": "...", "stopped": "answered", "llm_calls": 4, ...
     "trace": [{"type": "plan", ...}, ...], "tool_outputs": [{"name": ..., "content": ...}]}

- **Where:** runtime/traces.jsonl (git-ignored), or the TRACE_LOG variable; TRACE_LOG="" turns
  logging off.
- **Never written:** confirmation tokens. The agent keeps the server's full tool output, token
  included, so every value is cleaned on its way into the log.
- **Never in the way:** a failed write is a warning in the server log, not a failed answer.
- **Personal data:** questions are logged as typed. Fine for mock data; a real deployment would
  need a retention rule (documented limitation).
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from agent.actions import ActionOutcome
    from agent.loop import AgentResult

log = logging.getLogger(__name__)
DEFAULT_PATH = Path(__file__).resolve().parents[1] / "runtime" / "traces.jsonl"
SECRET_KEYS = {"confirmation_token"}
_lock = threading.Lock()  # one line at a time, even with several requests in flight


def log_path() -> Path | None:
    configured = os.getenv("TRACE_LOG")
    if configured is None:
        return DEFAULT_PATH
    return Path(configured) if configured.strip() else None


def log_turn(
    result: AgentResult, question: str, employee_id: str | None, duration_ms: int
) -> dict[str, Any]:
    """Write one question's record; return it (handy for tests and the eval)."""
    record = {
        "kind": "turn",
        "employee_id": employee_id,
        "question": question,
        "answer": result.answer,
        "stopped": result.stopped,
        "duration_ms": duration_ms,
        "llm_calls": result.llm_calls,
        "tokens": result.tokens,
        "precheck": asdict(result.precheck) if result.precheck else None,
        "citations_removed": result.citations_removed,
        "pending_action": result.pending_action.preview if result.pending_action else None,
        "trace": result.trace.as_list(),
        "tool_outputs": [
            {
                "name": r.name,
                "ok": r.ok,
                "error": r.error,
                "duration_ms": r.duration_ms,
                "attempts": r.attempts,
                "content": r.content,
            }
            for r in result.tool_results
        ],
    }
    return _write(record)


def log_action(outcome: ActionOutcome, action_id: str, employee_id: str | None) -> dict[str, Any]:
    record = {
        "kind": "action",
        "action_id": action_id,
        "employee_id": employee_id,
        "status": outcome.status,
        "ticket": outcome.ticket,
        "trace": outcome.trace.as_list(),
    }
    return _write(record)


def _write(record: dict[str, Any]) -> dict[str, Any]:
    record = {"ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), **_clean(record)}
    path = log_path()
    if path is None:
        return record
    line = json.dumps(record, ensure_ascii=False, default=str)
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError as e:
        log.warning("could not write the trace log %s: %s", path, e)
    return record


def _clean(value: Any) -> Any:
    """A copy without secret keys, at any depth."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in SECRET_KEYS}
    if isinstance(value, set | frozenset):
        return sorted(_clean(v) for v in value)
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    return value
