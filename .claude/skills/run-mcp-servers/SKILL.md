---
name: run-mcp-servers
description: Launch and drive the MCP servers in this workspace (notes, postgres, github, docker), or start the protocol dashboard UI. Use when asked to run, start, smoke-test, or verify the MCP servers, to see the app or UI, to watch the JSON-RPC traffic, when /mcp shows a server as failed, or after editing .mcp.json, docker-compose.yml, or the server code.
---

# Running the MCP servers

An MCP server's user is a protocol client, so "running" it means completing a
handshake and calling tools — not importing the module, not `pytest`. Drive it
the way Claude Code will.

Two ways, same underlying client:

- **`scripts/drive_servers.py`** — headless smoke test, exits non-zero on
  failure. Use for verification.
- **`uv run mcp-lab-ui`** — the dashboard at <http://127.0.0.1:8765>. Use when
  the user wants to *see* it, or when explaining how MCP works.

## The dashboard

```powershell
docker compose up -d          # Postgres first, or 3 of 4 servers fail
uv run mcp-lab-ui             # http://127.0.0.1:8765
```

Long-running — start it in the background and tell the user the URL; do not
wait on it. Servers connect asynchronously, so the page fills in over a few
seconds; it polls until nothing is `connecting`.

Panes: servers (grouped by control model), inspector (invoke anything; shows the
input schema the model receives), wire log (live JSON-RPC frames, click to
expand). The tap lives in `src/mcp_lab_ui/hub.py::_tap` — memory streams spliced
between `stdio_client` and `ClientSession`, logging each `SessionMessage` as it
passes. Frames are genuine, not reconstructed.

It's unauthenticated and can call every tool on every connected server,
including Docker writes. Localhost only — never bind it outward.

## The one command

```powershell
docker compose up -d                              # Postgres must be up first
uv run python scripts/drive_servers.py            # all four
uv run python scripts/drive_servers.py postgres   # just one
```

Exit code 0 = every configured server responded. It reads `.mcp.json` directly,
so it tests the real config rather than a copy that can drift.

Expected output: `notes` 4 tools, `postgres` 9 tools with **`write refused:
YES`**, `docker` 19 tools, `github` skipped unless a PAT is set.

**`write refused: NO` is the one result that matters most.** It means the
read-only Postgres setup has regressed — treat it as a failure even though the
server responded. Both layers are described in `docs/SERVERS.md`.

## Why not just use /mcp

`/mcp` reports connected/failed with no detail, and only reflects config as of
the last Claude Code restart. The script runs now, prints the actual exception,
and works before restarting.

## Gotchas that will cost you an hour

**Env vars are inherited at process start.** `scripts/setup-env.ps1` writes to
the registry (`setup-env.sh` on macOS/Linux only affects the shell that ran it);
a Claude Code (or shell) already running keeps its old, empty environment.
Postgres then fails with a misleading `no password supplied`. The dashboard
sidesteps this by falling back to reading `.env` — but Claude Code itself does
not, so a **full restart** is still required for `/mcp` to work.

**No `.env` at all?** Run `scripts/setup-env.ps1` (or `scripts/setup-env.sh`) —
it generates one with random passwords. `docker compose up` hard-fails without
it, because `docker-compose.yml` uses `${POSTGRES_PASSWORD:?...}`.

**`skipped` is not `failed`.** A server reported as `skipped` names the unset
environment variable it needs, and was never launched. `failed` means it started
and something went wrong. The distinction is deliberate — don't debug a
`skipped` server as though it crashed.

**Docker must be running.** Three of the four servers need the daemon. If
`docker compose ps` is empty, start Docker Desktop and wait for the daemon —
`docker info` fails until it's ready.

**Postgres init scripts only run on first volume creation.** After editing
anything in `infra/postgres/init/`, changes do not apply until:
```powershell
docker compose down -v; docker compose up -d --build     # DESTROYS the data
```
Omitting `--build` after touching the Dockerfile silently keeps the old image.

**`postgres-mcp` leaks containers if run via `docker run`.** It ignores stdin
EOF, so `--rm` never fires. That's why `.mcp.json` runs it on the host via
`uvx`. Don't "fix" it back into a container. Stray ones:
```powershell
docker ps -aq --filter ancestor=crystaldba/postgres-mcp | ForEach-Object { docker rm -f $_ }
```

## Adding a server

Add it to `.mcp.json`, then add a `check_*` function and a `CHECKS` entry in
`scripts/drive_servers.py`. Without a check it still verifies handshake and
tool count, which is most of the value.

Prefer a **behavioural assertion** over a tool count — the `write refused` check
catches a broken security boundary that a handshake test would sail past.
