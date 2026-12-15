"""Ask the agent one question from the command line, with the real LLM and MCP server.

    python -m agent "Can I take next Wednesday to Friday off?" --employee E1007

Prints each trace step, then the answer. If the agent prepared a ticket preview and you are at
a terminal, it asks Confirm or Cancel, standing in for the app's buttons (agent/actions.py).
Every question and Confirm/Cancel is logged to runtime/traces.jsonl (agent/tracelog.py).
Reads the LLM settings and key from .env. Useful for trying prompts and for the demo before the
web UI exists.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time

from dotenv import load_dotenv

from agent.actions import PendingActions
from agent.llm import OpenAICompatibleLlm
from agent.loop import run_agent
from agent.mcp_client import McpConnection
from agent.tracelog import log_action, log_turn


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
        log_turn(result, question, employee_id, duration_ms=round(seconds * 1000))
        print_trace(result.trace.as_list(), show_args)
        print(f"\n{result.answer}\n")
        print(
            f"{seconds:.1f} s, {result.llm_calls} LLM calls, {result.tokens} tokens, "
            f"{result.stopped}"
        )
        if result.pending_action:
            await ask_to_confirm(result.pending_action, employee_id, mcp)
    finally:
        await mcp.stop()
    return 0


def print_trace(steps: list[dict], show_args: bool, start: int = 1) -> None:
    for n, step in enumerate(steps, start):
        line = f"{n:>2}. {step['type']:<12} {step.get('tool') or ''}"
        if step.get("output_summary"):
            line += f"  → {step['output_summary']}"
        if step.get("error"):
            line += f"  ✗ {step['error']}"
        print(line)
        if show_args and step.get("args"):
            print(f"      args: {json.dumps(step['args'])}")


async def ask_to_confirm(pending, employee_id: str | None, mcp: McpConnection) -> None:
    """The terminal's stand-in for the app's Confirm / Cancel buttons."""
    print(f"\nTicket preview: {json.dumps(pending.preview)}")
    if not sys.stdin.isatty():
        print("(not a terminal: left unconfirmed)")
        return
    actions = PendingActions()
    action_id = actions.add(pending, employee_id)
    # input() blocks, so it runs in a thread: the MCP connection's supervisor keeps running.
    answer = await asyncio.to_thread(input, "Create this mock ticket? [y/N] ")
    if answer.strip().lower() in ("y", "yes"):
        outcome = await actions.confirm(action_id, employee_id, mcp)
        print_trace(outcome.trace.as_list(), show_args=False)
    else:
        outcome = actions.cancel(action_id, employee_id)
    log_action(outcome, action_id, employee_id)
    print(outcome.message)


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
