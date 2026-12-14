"""Smoke test: does the configured LLM provider do native tool calling?

Usage:  python scripts/smoke_llm.py
Reads LLM_PROVIDER, LLM_MODEL and the provider's API key from .env.
Exits 0 if the model calls the tool and then uses its result in a final answer.
"""

import json
import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
KEY_VARS = {"groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "check_pto_balance",
            "description": "Return the PTO balance for an employee.",
            "parameters": {
                "type": "object",
                "properties": {"employee_id": {"type": "string"}},
                "required": ["employee_id"],
            },
        },
    }
]


def main() -> int:
    load_dotenv(".env")
    provider = os.getenv("LLM_PROVIDER", "groq")
    model = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
    if provider not in BASE_URLS:
        print(f"Unknown LLM_PROVIDER {provider!r}; expected one of {list(BASE_URLS)}")
        return 2
    api_key = os.getenv(KEY_VARS[provider])
    if not api_key:
        print(f"{KEY_VARS[provider]} is not set (copy .env.example to .env and fill it in)")
        return 2

    client = OpenAI(base_url=BASE_URLS[provider], api_key=api_key)
    params = {"model": model, "temperature": 0, "seed": int(os.getenv("SEED", "42"))}
    messages = [{"role": "user", "content": "How many PTO days does employee E1001 have left?"}]

    first = client.chat.completions.create(messages=messages, tools=TOOLS, **params)
    msg = first.choices[0].message
    if not msg.tool_calls:
        print(f"FAIL: no tool call. Model said: {msg.content!r}")
        return 1
    call = msg.tool_calls[0]
    print(f"tool call: {call.function.name}({call.function.arguments})")

    messages.append(msg.model_dump(exclude_none=True))
    fake_result = {"employee_id": "E1001", "available_days": 11.5}
    messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(fake_result)})

    second = client.chat.completions.create(messages=messages, tools=TOOLS, **params)
    answer = second.choices[0].message.content or ""
    print(f"final answer: {answer}")
    if "11.5" not in answer:
        print("FAIL: final answer did not use the tool result")
        return 1
    print(f"OK: {provider}/{model} supports tool calling")
    return 0


if __name__ == "__main__":
    sys.exit(main())
