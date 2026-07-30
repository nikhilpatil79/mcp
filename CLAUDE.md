# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this repository is

A teaching workspace for the Model Context Protocol, in two halves:

1. `src/notes_server/` — a reference MCP server on the official Python SDK
   (`mcp` 1.x, FastMCP). Every primitive exactly once, heavily commented.
2. `src/mcp_lab_ui/` — a local Starlette dashboard that connects to the servers
   in `.mcp.json` as a real MCP client and logs the JSON-RPC frames in transit.

**The comments are the product.** This is the single most important thing to
know before editing. In a normal repository a stale comment is untidy; here it
is a bug, because people read this code to learn what MCP is. If you change
behaviour, the surrounding prose must change with it — and if you cannot explain
a change in the file's existing voice, that is a signal the change is wrong.

## Commands

```bash
uv sync --group dev          # install, including dev tools
uv run pytest -q             # the test suite (no Docker, no network)
uv run ruff check .          # lint -- must pass, CI gates on it
uv run ruff format --diff .  # advisory only, NOT a gate (see below)

docker compose up -d --wait                 # local Postgres
uv run mcp-lab-ui                           # the dashboard on :8765
uv run python scripts/drive_servers.py      # smoke-test every server in .mcp.json
uv run mcp dev src/notes_server/server.py   # the MCP Inspector
```

`ruff format` is deliberately advisory. Some layout in the teaching files is
hand-tuned for readability and the formatter disagrees. Do not "fix" the
codebase to satisfy it, and do not promote it to a gate.

## Architecture notes

- **`store.py` holds no MCP code, on purpose.** The separation is itself a
  lesson: an MCP server is a thin protocol wrapper over capabilities an
  application already has. Keep domain logic out of `server.py`.
- **`hub.py::_tap`** inserts a pair of `anyio` memory streams between
  `stdio_client` and `ClientSession` and pumps messages across, logging each
  one. This is why the dashboard shows real frames rather than a
  reconstruction. Do not replace it with a wrapper that synthesises frames.
- **`pipeline.py` parses `.github/workflows/*.yml` at request time** rather than
  restating what they contain, so the page cannot drift from the YAML. Preserve
  that property.
- **Tests drive the server as a client** via the SDK's in-memory transport
  (`create_connected_server_and_client_session`), exercising the real protocol
  instead of calling the decorated functions directly. New server tests should
  follow that pattern.

## Security boundaries — do not loosen these without being asked

These exist for real reasons and are asserted in CI. Treat any change to them
as requiring explicit user sign-off:

| Boundary | Where |
| --- | --- |
| Read-only Postgres role | `infra/postgres/init/02-readonly-role.sql` |
| `--access-mode=restricted`, `--read-only` | `.mcp.json` |
| Subagent tool allowlists (no `delete_note`) | `.claude/agents/` |
| Dashboard binds `127.0.0.1` only | `src/mcp_lab_ui/app.py` |
| Postgres port bound to `127.0.0.1` | `docker-compose.yml` |

`ci.yml` asserts the Postgres read-only boundary with a `grep` on the smoke-test
output. A security control nobody tests is one you are only hoping about.

The dashboard is **unauthenticated and can invoke every tool on every connected
server**, including the Docker write tools. That is acceptable only because it
is bound to loopback. Never change the bind address.

## Conventions

- Python 3.13, `from __future__ import annotations` at the top of each module.
- Line length 100. Ruff rules: `E`, `F`, `I`, `UP`, `B`; `E501` ignored because
  the prose comments wrap for readability.
- Comments explain *why*, and are written for a reader learning MCP. Match the
  existing voice: direct, second person, no marketing tone.
- Never `print()` to stdout in an MCP stdio server — stdout *is* the protocol
  channel. Use `ctx.info(...)` or write to stderr.
- `.env` is gitignored and must never be committed. `.env.example` is the
  committed template.
- Absolute paths never belong in committed config. `.mcp.json` uses
  `${MCP_LAB_ROOT:-.}`.

## Things that are intentional, not oversights

Before "fixing" any of these, read the comment that explains it:

- The `mcp[cli]>=1.28.1,<2` upper bound — `mcp` 2.0 removed
  `mcp.server.fastmcp`, which `server.py` imports.
- `e2e.yml` runs nightly, not on pull requests — it depends on `uvx` fetching
  third-party servers at run time, and a flaky required check teaches people to
  ignore CI.
- `ruff format` running with `continue-on-error: true`.
- Broad `except Exception` in `hub.py::_run_server` — a server failing to start
  must surface in the UI as a status, not crash the dashboard.
