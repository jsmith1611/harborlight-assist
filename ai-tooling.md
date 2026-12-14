# AI Tooling Notes

Running log of how AI tools were used to build this project (R-10.3). Add to it in every phase.

## Tools used
| Tool | Used for |
|---|---|
| Claude Code (VS Code extension) | Spec and plan review, scaffolding, code generation |

## Log

### Phase 0 — Setup (2026-12-14)
- **What AI did:** reviewed SPEC/PLAN and suggested a starting order (setup → MCP stdio spike →
  fact sheet); scaffolded `requirements*.txt`, `pyproject.toml`, `scripts/smoke_llm.py`.
- **How it was checked:** dependency versions looked up on PyPI rather than taken from memory;
  smoke test run against the real provider.
- **What worked / didn't:** _fill in_
- **Model drift:** the planned Groq model `llama-3.3-70b-versatile` was retired (404). Claude listed
  the models available to the key, ran the smoke test on two candidates, and switched the default to
  `openai/gpt-oss-120b`. Lesson: check provider model lists, don't trust older docs or AI memory.

### MCP stdio spike (2026-12-14)
- **What AI did:** read the installed `mcp` 2.3.0 source before writing code, because its API differs
  from the 1.x examples AI assistants usually know (FastMCP → `MCPServer`, new `Client`, `ping`
  removed). Then built and ran a three-file spike. See `scripts/spikes/mcp_stdio/FINDINGS.md`.
- **How it was checked:** every claim was tested by running it: real uvicorn on Windows, concurrent
  calls, and killing the MCP subprocess mid-run.
- **What didn't work first time:** the first crash test killed the wrong process (the venv launcher
  stub hides the real interpreter PID). Fixed by matching on the command line and killing the tree.
