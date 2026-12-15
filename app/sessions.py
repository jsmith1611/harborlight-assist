"""Conversations: the recent messages of each chat, so follow-ups make sense (R-3.2).

"What about 10 days?" only means something after "Can I take 3 days off?". The browser sends a
session_id with each message; the app keeps that session's recent user and assistant texts and
passes them to the agent as history.

- Only the text of each turn is kept, not tool calls: enough context, few tokens.
- A session belongs to one employee. Switching persona starts a new conversation, so one
  person's answers never become context for another's.
- In memory, with limits: the last 10 messages per session, sessions idle for an hour are
  dropped, and at most 500 sessions (the oldest go first). A restart forgets conversations
  (documented limitation; one app process).
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field

MAX_MESSAGES = 10
IDLE_SECONDS = 3600
MAX_SESSIONS = 500


@dataclass
class Session:
    employee_id: str | None
    messages: list[dict] = field(default_factory=list)
    last_used: float = 0.0


class Sessions:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._items: dict[str, Session] = {}

    def get(self, session_id: str | None, employee_id: str | None) -> tuple[str, Session]:
        """The session to use: the given one if it exists and is the same employee's, else a
        new one (with a new ID)."""
        self._drop_old()
        session = self._items.get(session_id or "")
        if session is None or session.employee_id != employee_id:
            session_id = secrets.token_urlsafe(12)
            session = Session(employee_id)
            self._items[session_id] = session
        session.last_used = self._clock()
        return session_id, session

    def add_turn(self, session: Session, question: str, answer: str) -> None:
        session.messages += [
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer},
        ]
        del session.messages[:-MAX_MESSAGES]

    def _drop_old(self) -> None:
        now = self._clock()
        for sid in [s for s, v in self._items.items() if now - v.last_used > IDLE_SECONDS]:
            del self._items[sid]
        while len(self._items) >= MAX_SESSIONS:
            oldest = min(self._items, key=lambda s: self._items[s].last_used)
            del self._items[oldest]
