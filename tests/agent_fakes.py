"""Test doubles for the agent: a scripted LLM and a fake MCP connection."""

import json

from mcp.types import Tool

from agent.llm import LlmError, LlmReply, LlmToolCall
from agent.mcp_client import ToolCallResult
from agent.precheck import PRECHECK_PROMPT


def call(name, call_id="c1", **arguments):
    """A tool call as the LLM would make it."""
    return LlmToolCall(id=call_id, name=name, arguments=json.dumps(arguments))


IN_SCOPE = {"intent": "hr_policy", "sensitive": False, "clarifying_question": None}


class ScriptedLlm:
    """Plays back prepared replies in order, and records every request it was sent.

    The pre-check call (agent/precheck.py) is answered separately with `precheck`: by default
    "in scope", with the question itself as the search query. Pass a dict to script it, a
    string for a raw reply, or an LlmError. Its requests go to `precheck_requests`, so
    `requests` holds only the agent loop's calls.
    """

    def __init__(self, *replies, precheck=None):
        self.replies = list(replies)  # LlmReply, list of LlmToolCall, str, or LlmError
        self.requests = []  # (messages, tools) for each agent-loop call
        self.precheck = precheck
        self.precheck_requests = []

    async def complete(self, messages, tools):
        if messages[0]["content"].startswith(PRECHECK_PROMPT[:40]):
            self.precheck_requests.append([dict(m) for m in messages])
            reply = self.precheck or {**IN_SCOPE, "search_query": messages[-1]["content"]}
            if isinstance(reply, LlmError):
                raise reply
            return LlmReply(content=reply if isinstance(reply, str) else json.dumps(reply))
        self.requests.append(([dict(m) for m in messages], tools))
        reply = self.replies.pop(0)
        if isinstance(reply, LlmError):
            raise reply
        if isinstance(reply, str):
            return LlmReply(content=reply)
        if isinstance(reply, list):
            return LlmReply(content=None, tool_calls=reply)
        return reply


def tool(name, properties=None):
    return Tool(
        name=name,
        description=f"{name} description",
        input_schema={"type": "object", "properties": properties or {}},
    )


class FakeMcp:
    """Returns canned outputs per tool and records the calls it received."""

    def __init__(self, outputs=None, tools=None):
        self.outputs = outputs or {}
        self.tools = tools or [tool(n) for n in self.outputs]
        self.calls = []

    async def health(self):
        return {"status": "ok" if self.tools else "degraded"}

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        content = self.outputs[name]
        if isinstance(content, ToolCallResult):
            return content
        error = content.get("error") if content else None
        return ToolCallResult(
            name=name,
            ok=not error,
            content=content,
            error=f"{error['code']}: {error['message']}" if error else None,
            duration_ms=5,
            attempts=1,
        )
