"""The one error shape every tool uses (R-5.3).

Every tool returns a result model with an optional `error` field. On success `error` is null;
on failure it is `{code, message}` and the other fields are empty:

    {"results": [], "error": {"code": "INVALID_ARGS", "message": "unknown category 'vacation'..."}}

Errors are returned as data, not raised. The agent's LLM reads the code and message and can
recover, for example by retrying with a valid category or telling the user an employee ID is
wrong. An exception would only reach it as a generic "Error executing tool".

Messages are written for the LLM: they say what was wrong and, where possible, what is valid.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel


class ErrorCode(StrEnum):
    INVALID_ARGS = "INVALID_ARGS"  # arguments are well-typed but not acceptable
    INDEX_UNAVAILABLE = "INDEX_UNAVAILABLE"  # the policy index hasn't been built
    DOC_NOT_FOUND = "DOC_NOT_FOUND"
    SECTION_NOT_FOUND = "SECTION_NOT_FOUND"
    SECTION_AMBIGUOUS = "SECTION_AMBIGUOUS"  # several sections match; the message lists them
    EMPLOYEE_NOT_FOUND = "EMPLOYEE_NOT_FOUND"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    INTERNAL_ERROR = "INTERNAL_ERROR"  # a bug; details go to the server log, not the LLM


class ToolError(BaseModel):
    code: ErrorCode
    message: str


class ToolResult(BaseModel):
    """Base class for every tool's output."""

    error: ToolError | None = None

    @classmethod
    def failed(cls, code: ErrorCode, message: str):
        return cls(error=ToolError(code=code, message=message))
