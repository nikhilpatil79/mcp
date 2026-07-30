# mcp-lab

[![CI](https://github.com/nikhilpatil79/mcp-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/nikhilpatil79/mcp-lab/actions/workflows/ci.yml)
[![E2E](https://github.com/nikhilpatil79/mcp-lab/actions/workflows/e2e.yml/badge.svg)](https://github.com/nikhilpatil79/mcp-lab/actions/workflows/e2e.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](https://www.python.org/downloads/)
[![Checked with ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**Learn the Model Context Protocol by reading a working server, then watching the
protocol happen in your browser.**

MCP's problem as a learning subject is that it's invisible: things work, and you
never see why. This repository fixes that from two directions.

1. **A teaching server** built on the official Python SDK (`mcp` 1.x, FastMCP) —
   every MCP primitive exactly once, heavily commented, meant to be *read*. The
   domain is a notes store, chosen because tools, resources, and prompts each
   have an obvious distinct role in it.
2. **A local dashboard** that connects to real MCP servers as a real client,
   runs guided lessons against them, and shows you the actual JSON-RPC frames in
   transit — not a reconstruction.

> [!NOTE]
> The comments are the product. This is a repository to read, not a library to
> depend on. If you only open one file, open
> [`src/notes_server/server.py`](src/notes_server/server.py).

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python 3.13. Docker is optional — you
only need it for the Postgres server.

```bash
git clone https://github.com/nikhilpatil79/mcp-lab.git
cd mcp-lab
uv sync --group dev
uv run pytest -q          # all green, no Docker or network needed
```

Then generate your local credentials (this writes `.env` with fresh random
passwords on first run):

```bash
./scripts/setup-env.sh              # macOS / Linux
```
```powershell
.\scripts\setup-env.ps1             # Windows
```

And start it:

```bash
docker compose up -d --wait    # 1. Postgres
uv run mcp-lab-ui              # 2. dashboard + UI  → http://127.0.0.1:8765
```

Or one command: `./scripts/start-ui.sh` (`.\scripts\start-ui.ps1` on Windows).

It's an ordinary local web app — **no Claude account, no login, no browser
extension.** Any browser opens it. There is no separate backend: `mcp-lab-ui`
serves the API and the page, and launches the MCP servers as child processes.

Full walkthrough, how to verify each layer, and what to do when something
breaks: **[`docs/RUNNING.md`](docs/RUNNING.md)**.

## The dashboard

### `/` — guided walkthroughs (start here)

Four short lessons. Each runs **real** calls against the servers on your machine
and narrates what happened in plain English, one step at a time:

1. **What is a tool?** — Claude discovers what a server offers, then uses one
2. **Tools vs resources vs prompts** — the one distinction that matters: who decides to use it
3. **What happens when something goes wrong** — why a failed tool isn't a crash
4. **Talking to a real database** — a real SQL query, then a refused `DELETE`

Every step shows the plain-English explanation first, the result second, and the
raw JSON-RPC messages last — behind a *"show the actual messages"* toggle. That
ordering is deliberate: a protocol log only teaches you something once you
already know what you're looking at.

Lesson 4 surfaces something genuinely worth knowing — **servers don't agree on
how to report a refusal.** The notes server raises, so the protocol's `isError`
flag gets set. `postgres-mcp` returns a normal result with an error message in
the text. The UI labels each case distinctly rather than flattening them.

### `/pipeline` — what CI/CD runs, and where Claude sits in it

The four CI stages, each with a **run it now** button that executes the local
equivalent so you can watch it pass or fail — then the two Claude Code jobs,
side by side, showing what each one *does* and what it *cannot* do.

The flags, triggers and permissions on that page are parsed out of
`.github/workflows/*.yml` when you load it, so the page can't drift from the
YAML. The commentary is hand-written, because parsing never produces an
explanation.

### `/wire` — the raw protocol dashboard

For once you know what you're looking at: every capability across all servers,
an inspector to invoke anything, and a live JSON-RPC frame log.

The wire log is not a reconstruction. [`hub.py::_tap`](src/mcp_lab_ui/hub.py)
inserts a pair of memory streams between `stdio_client` and `ClientSession` and
pumps messages across, logging each `SessionMessage` in transit — so you read
the literal frame:

```json
{ "method": "tools/call",
  "params": { "name": "search_notes", "arguments": { "query": "mcp" } },
  "jsonrpc": "2.0", "id": 7 }
```

> [!WARNING]
> The dashboard is unauthenticated and can invoke **every** tool on every
> connected server, including the Docker write tools. It binds to `127.0.0.1`
> deliberately — don't put it on a network interface. The
> `.claude/settings.json` allowlist governs *Claude Code*, not this UI. See
> [`SECURITY.md`](SECURITY.md).

## The connected servers

| Server | What | Access |
| --- | --- | --- |
| `notes` | The teaching server in `src/` | Read-write (local file) |
| `postgres` | Postgres MCP Pro → local `postgres:17` container | **Read-only**, two enforced layers |
| `github` | Official GitHub server | **Read-only**, needs a PAT |
| `docker` | `mcp-server-docker`, 19 tools | **Read + write** ⚠️ |

The GitHub server is optional — leave the token unset and it reports as
`skipped` rather than failing. Full setup, security model, and troubleshooting:
**[`docs/SERVERS.md`](docs/SERVERS.md)**.

```bash
docker compose up -d --wait                 # start Postgres
./scripts/setup-env.sh                      # or .\scripts\setup-env.ps1
uv run python scripts/drive_servers.py      # smoke-test all four
# then FULLY restart Claude Code, and check /mcp
```

`drive_servers.py` connects to each server as a real MCP client and exercises
it, so you get the actual error instead of `/mcp`'s connected/failed. It's also
wrapped as a project skill (`.claude/skills/run-mcp-servers/`) — just ask Claude
to run the MCP servers.

### Permissions

`.claude/settings.json` pre-approves the read-only tools (all 9 Postgres, the 5
Docker `list_*`/`fetch_*`) and forces a prompt on the 14 Docker write tools and
`delete_note`. The Docker server has no read-only mode, so this allowlist is
the control — see [`docs/SERVERS.md`](docs/SERVERS.md).

## Use it from Claude Code

`.mcp.json` is already wired up. Open this project in Claude Code, approve the
servers when prompted, then:

```
> what MCP tools do you have available?
> save a note titled "MCP basics" saying MCP is JSON-RPC with agreed nouns, tag it mcp
> what have I written about mcp?
```

Check connection status any time with `/mcp`.

### Poke at it in the Inspector

The fastest way to build intuition — a web UI that speaks the protocol, so you
can list tools, call them, and read resources by hand:

```bash
uv run mcp dev src/notes_server/server.py
```

## What's in the server

**Tools** (model-controlled — Claude decides to call these)
- `add_note` — the minimal case; shows how docstring and type hints become the schema
- `search_notes` — structured output via a pydantic model, plus `readOnlyHint`
- `delete_note` — destructive annotations, and raising to signal failure
- `retag_notes` — `Context` injection for progress reporting and logging

**Resources** (application-controlled — the app loads these into context)
- `notes://stats` — a static resource
- `notes://note/{note_id}` — a resource *template*: one declaration, many URIs

**Prompts** (user-controlled — surface as slash commands)
- `summarise_tag` — the simple single-string form
- `weekly_review` — multi-message scaffolding

## Subagents

Two, in `.claude/agents/`:

- **`mcp-explainer`** — answers MCP concept questions from this repo's own code
  and docs. Read-only tools; grounded answers with `file:line` citations.
- **`notes-librarian`** — operates the notes store through the MCP server. Its
  allowlist includes search/add/retag but **deliberately excludes
  `delete_note`** — destructive operations stay with the main agent where you
  can confirm them.

That exclusion is the point worth noticing: MCP tool annotations
(`destructiveHint`) are an advisory hint to the client, while a subagent's
`tools:` allowlist is actual enforcement. `docs/CONCEPTS.md` § Part 2 covers the
distinction.

## CI/CD

`.github/workflows/` holds a working pipeline, written to be read:

| Workflow | Runs when | Does |
| --- | --- | --- |
| `ci.yml` | every push and PR | lint → protocol tests (Ubuntu + Windows) → live MCP servers against real Postgres → build |
| `e2e.yml` | nightly | boots the whole stack, runs every dashboard lesson, checks each behaved as advertised |
| `release.yml` | you push a `v*` tag | re-verifies the tag, publishes the wheel, pushes the Postgres image to GHCR |
| `claude.yml` | someone types `@claude` | Claude Code as a job, interactive mode |
| `claude-review.yml` | a PR opens | Claude Code as a job, automation mode, read-only |

The integration job asserts the read-only Postgres boundary with a `grep` — a
security control nobody tests is one you're only hoping about.

**[`docs/CICD.md`](docs/CICD.md)** explains all of it: the CI/CD split, how to
test an MCP server properly, the three kinds of credential in a pipeline, and
what changes about Claude Code's permission model when there's no human to
approve a tool call.

## What to read, in order

| File | What it teaches |
| --- | --- |
| **[`src/notes_server/server.py`](src/notes_server/server.py)** | **Start here.** All three primitives, one numbered section each, with the reasoning inline |
| [`docs/CONCEPTS.md`](docs/CONCEPTS.md) | The prose companion — architecture, message flow, primitive selection, and subagents |
| [`docs/CICD.md`](docs/CICD.md) | The pipeline — CI/CD concepts, testing MCP servers, and running Claude Code as a job |
| [`tests/test_server.py`](tests/test_server.py) | The same server seen from the *client* side — what the model actually receives |
| [`src/mcp_lab_ui/hub.py`](src/mcp_lab_ui/hub.py) | How to be an MCP *client*, and how to tap the wire |
| [`src/notes_server/store.py`](src/notes_server/store.py) | Plain storage, no MCP. Separate on purpose: an MCP server is a thin wrapper over capabilities you already have |

## Layout

```
src/notes_server/
  server.py     ← the annotated reference implementation
  store.py      ← plain JSON-backed storage, no MCP
  __main__.py   ← `python -m notes_server`
src/mcp_lab_ui/
  app.py        ← Starlette routes; thin adapters over Hub
  hub.py        ← one live MCP session per server, and the wire tap
  lessons.py    ← the guided lessons, and how a refusal is classified
  pipeline.py   ← parses .github/workflows/ so the page can't drift
  static/       ← learn.html, index.html, pipeline.html
tests/          ← protocol tests, store, hub, pipeline and route tests
docs/
  CONCEPTS.md   ← MCP concepts + subagents, explained
  SERVERS.md    ← the four connected servers, setup and security model
  RUNNING.md    ← starting and stopping it by hand
  CICD.md       ← the pipeline, and Claude Code running as a job
infra/postgres/init/
  01-schema.sql        ← seeded demo database
  02-readonly-role.sql ← the mcp_ro role the Postgres server logs in as
scripts/
  setup-env.{ps1,sh}   ← generate .env, sync secrets into the environment
  start-ui.{ps1,sh}    ← Postgres + dashboard in one command
  drive_servers.py     ← smoke-test every server in .mcp.json as a real client
  check_dashboard.py   ← run every lesson, assert each behaved as advertised
.github/
  dependabot.yml       ← grouped weekly updates for actions and dependencies
  workflows/           ← ci, nightly e2e, release, and two Claude Code jobs
  ISSUE_TEMPLATE/      ← bug report and unclear-explanation forms
.claude/
  settings.json                    ← permission allowlist (read vs write tools)
  agents/                          ← mcp-explainer, notes-librarian
  skills/run-mcp-servers/SKILL.md  ← how to run and debug the servers
CLAUDE.md            ← guidance for Claude Code working in this repo
docker-compose.yml   ← local Postgres
.mcp.json            ← registers all four servers with Claude Code
.env.example         ← credential template; .env itself is gitignored
```

Notes persist to `notes.json` at the project root; override with the
`NOTES_DB_PATH` environment variable.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). The review bar has one unusual item on
it: because the comments are the product, a change that improves the code but
degrades the explanation is a regression.

## License

[MIT](LICENSE).
