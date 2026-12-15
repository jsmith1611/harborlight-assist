"""Turn the MCP server's tools into the LLM's function-calling format.

The tool list is *discovered* from the server at startup (list_tools), never written out here,
so adding a tool to the server makes it available to the agent with no change in this code
(R-5.1).

MCP tool                              OpenAI-style function (what Groq expects)
  name, description, input_schema  →  {"type": "function", "function":
                                         {"name", "description", "parameters"}}

Two adjustments on the way:
- **$ref references are inlined.** Pydantic puts nested models (the compliance `details`) in
  "$defs" and points to them; not every provider resolves those, and inlining is harmless.
  "title" fields, which only repeat the property name, are dropped to save tokens.
- **Arguments only the app may set are removed** (HIDDEN_ARGUMENTS): the LLM never sees
  create_mock_hr_ticket's `confirm` and `confirmation_token`, so it has no way to ask for a
  ticket to be created; it can only ask for a preview. Creating happens when the user clicks
  Confirm (R-4.5). That tool's description is replaced to match (DESCRIPTION_OVERRIDES).
"""

from __future__ import annotations

import copy
from typing import Any

from mcp.types import Tool

HIDDEN_ARGUMENTS = {"create_mock_hr_ticket": {"confirm", "confirmation_token"}}

# The server's own description explains the two-call flow to any MCP client. The agent's LLM
# can only do the first call, so it gets a description that matches what it can actually do.
DESCRIPTION_OVERRIDES = {
    "create_mock_hr_ticket": (
        "Prepare a preview of a MOCK HR ticket. Nothing is created: the app shows the preview "
        "to the user with Confirm and Cancel buttons, and only the user can confirm it. Call "
        "this once per ticket, only when the user wants a ticket or has accepted your offer "
        "of one."
    )
}


def _inline(schema: Any, defs: dict[str, Any]) -> Any:
    if isinstance(schema, dict):
        if "$ref" in schema:
            return _inline(defs[schema["$ref"].split("/")[-1]], defs)
        cleaned = {}
        for key, value in schema.items():
            if key in ("title", "$defs"):  # the schema keyword, not an argument called "title"
                continue
            if key == "properties":  # argument names: keep every one, inline each schema
                cleaned[key] = {name: _inline(s, defs) for name, s in value.items()}
            else:
                cleaned[key] = _inline(value, defs)
        return cleaned
    if isinstance(schema, list):
        return [_inline(item, defs) for item in schema]
    return schema


def to_llm_tool(tool: Tool) -> dict[str, Any]:
    schema = copy.deepcopy(tool.input_schema)
    parameters = _inline(schema, schema.get("$defs", {}))
    for name in HIDDEN_ARGUMENTS.get(tool.name, ()):
        parameters.get("properties", {}).pop(name, None)
        if name in parameters.get("required", []):
            parameters["required"].remove(name)
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": DESCRIPTION_OVERRIDES.get(tool.name, tool.description or ""),
            "parameters": parameters,
        },
    }


def to_llm_tools(tools: list[Tool]) -> list[dict[str, Any]]:
    return [to_llm_tool(t) for t in tools]
