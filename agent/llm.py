"""The LLM client: one call = the conversation so far + the tools → text or tool calls.

OpenRouter (default) and Groq both speak the OpenAI chat-completions API, so one client covers
both; LLM_PROVIDER picks the base URL and the API key variable. OpenRouter is the default because
Groq's free tier (8,000 tokens a minute, 100 requests a day) is too small for the evaluation.

    llm = OpenAICompatibleLlm.from_env()
    reply = await llm.complete(messages, tools)
    reply.tool_calls   # [LlmToolCall(id, name, arguments)] when the model wants tools
    reply.content      # the answer, when it doesn't

Calls use temperature 0 and a fixed seed (R-1.3), so the same question tends to get the same
answer, which makes the evaluation repeatable.

Every provider failure becomes one LlmError with a `kind`, and `retry_after` for rate limits,
so the app can tell the user something useful ("busy, try again in 20 s") instead of a stack
trace (R-4.4).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import openai
from openai import AsyncOpenAI

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
KEY_VARS = {"groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
DEFAULT_PROVIDER = "openrouter"
DEFAULT_MODELS = {
    "groq": "openai/gpt-oss-120b",
    "openrouter": "nvidia/nemotron-3-ultra-550b-a55b:free",
}


@dataclass
class LlmToolCall:
    id: str
    name: str
    arguments: str  # JSON text, as the model wrote it (may be invalid)


@dataclass
class LlmReply:
    content: str | None
    tool_calls: list[LlmToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LlmError(Exception):
    def __init__(
        self,
        kind: Literal["rate_limit", "auth", "unavailable", "bad_request", "not_configured"],
        message: str,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.kind, self.message, self.retry_after = kind, message, retry_after


class Llm(Protocol):
    """Anything with this method can drive the agent: the real client, or a scripted fake."""

    async def complete(self, messages: list[dict], tools: list[dict] | None) -> LlmReply: ...


class OpenAICompatibleLlm:
    def __init__(self, provider: str, model: str, api_key: str | None, seed: int = 42):
        if provider not in BASE_URLS:
            raise ValueError(f"LLM_PROVIDER must be one of {list(BASE_URLS)}, not {provider!r}")
        self.provider, self.model, self.seed = provider, model, seed
        self.configured = bool(api_key)
        self._client = AsyncOpenAI(
            base_url=BASE_URLS[provider],
            api_key=api_key or "not-set",
            max_retries=1,  # the SDK retries connection errors and 5xx once, with backoff
            timeout=60,
        )

    @classmethod
    def from_env(cls, model: str | None = None) -> OpenAICompatibleLlm:
        """Settings from the environment; `model` overrides LLM_MODEL (e.g. to compare models)."""
        provider = os.getenv("LLM_PROVIDER", DEFAULT_PROVIDER)
        return cls(
            provider=provider,
            model=model or os.getenv("LLM_MODEL") or DEFAULT_MODELS.get(provider, ""),
            api_key=os.getenv(KEY_VARS.get(provider, "")),
            seed=int(os.getenv("SEED", "42")),
        )

    async def complete(self, messages: list[dict], tools: list[dict] | None) -> LlmReply:
        if not self.configured:
            raise LlmError("not_configured", f"{KEY_VARS[self.provider]} is not set.")
        params: dict[str, Any] = {"model": self.model, "temperature": 0, "seed": self.seed}
        if tools:
            params["tools"] = tools
        try:
            response = await self._client.chat.completions.create(messages=messages, **params)
        except openai.RateLimitError as e:
            retry_after = e.response.headers.get("retry-after")
            raise LlmError(
                "rate_limit",
                "The language model is busy (rate limit).",
                float(retry_after) if retry_after else None,
            ) from e
        except openai.AuthenticationError as e:
            raise LlmError("auth", "The language model rejected the API key.") from e
        except openai.BadRequestError as e:
            raise LlmError("bad_request", f"The language model rejected the request: {e}") from e
        except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError) as e:
            raise LlmError("unavailable", "The language model is unreachable right now.") from e

        if not response.choices:
            # OpenRouter can answer 200 with no choices when the model's host fails upstream.
            raise LlmError("unavailable", "The language model returned no answer.")
        message = response.choices[0].message
        usage = response.usage
        return LlmReply(
            content=message.content,
            tool_calls=[
                LlmToolCall(id=c.id, name=c.function.name, arguments=c.function.arguments or "{}")
                for c in message.tool_calls or []
            ],
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
        )
