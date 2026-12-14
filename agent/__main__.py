"""Ask the agent one question from the command line, with the real LLM and MCP server.

    python -m agent "Can I take next Wednesday to Friday off?" --employee E1007

Prints each trace step, then the answer and any pending ticket preview. Reads the LLM settings
and key from .env. Useful for trying prompts and for the demo before the web UI exists.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time

from dotenv import load_dotenv

from agent.llm import OpenAICompatibleLlm
from agent.loop import run_agent
from agent.mcp_client import McpConnection


async def main(question: str, employee_id: str | None, show_args: bool, model: str | None) -> int:
    llm = OpenAICompatibleLlm.from_env(model)
    print(f"LLM: {llm.provider}/{llm.model}  employee: {employee_id or '-'}\n")
    mcp = McpConnection()
    if not await mcp.start():
        print(f"MCP server unavailable: {mcp.last_error}")
        return 1
    try:
        started = time.perf_counter()
        result = await run_agent(question, employee_id, llm, mcp)
        seconds = time.perf_counter() - started
    finally:
        await mcp.stop()

    for n, step in enumerate(result.trace.as_list(), 1):
        line = f"{n:>2}. {step['type']:<12} {step.get('tool') or ''}"
        if step.get("output_summary"):
            line += f"  → {step['output_summary']}"
        if step.get("error"):
            line += f"  ✗ {step['error']}"
        print(line)
        if show_args and step.get("args"):
            print(f"      args: {json.dumps(step['args'])}")
    print(f"\n{result.answer}\n")
    if result.pending_action:
        print(f"Pending (needs Confirm): {json.dumps(result.pending_action.preview)}")
    print(
        f"{seconds:.1f} s, {result.llm_calls} LLM calls, {result.tokens} tokens, {result.stopped}"
    )
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(".env")
    logging.basicConfig(level=logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m agent", description="Ask Harborlight Assist.")
    parser.add_argument("question")
    parser.add_argument("--employee", help="employee ID, e.g. E1007")
    parser.add_argument("--args", action="store_true", help="show each tool call's arguments")
    parser.add_argument("--model", help="override LLM_MODEL, e.g. google/gemma-4-31b-it:free")
    options = parser.parse_args()
    sys.exit(asyncio.run(main(options.question, options.employee, options.args, options.model)))
