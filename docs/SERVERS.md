# The four MCP servers in this workspace

`.mcp.json` registers four servers. One is the teaching server built in this
repo; three are real integrations.

| Server     | What it is                          | Access             | Runs as                        |
| ---------- | ----------------------------------- | ------------------ | ------------------------------ |
| `notes`    | The teaching server in `src/`       | Read-write (local) | `uv run python -m notes_server` |
| `postgres` | Postgres MCP Pro (`crystaldba`)     | **Read-only**      | `uvx postgres-mcp` on the host  |
| `github`   | Official GitHub server (by GitHub)  | **Read-only**      | container (exits cleanly)       |
| `docker`   | `mcp-server-docker`, 19 tools       | **Read + write**   | `uvx mcp-server-docker`         |

> **Why two of these run on the host rather than in containers.** The original
> plan was to containerise all three. Two didn't survive contact:
>
> - **`postgres-mcp` leaks containers.** It doesn't exit when its stdin closes,
>   so `docker run --rm` never fires `--rm` — a live container is left behind on
>   every server restart. Measured: 8 orphans accumulated during one testing
>   session. `--init` and `--stop-timeout` don't fix it. Running it on the host
>   against the published `127.0.0.1:5432` port has none of this problem.
> - **Docker's own catalog `docker` server is broken** in MCP Toolkit v0.20.0 —
>   see the `docker` section below.
>
> `github-mcp-server` *does* exit correctly on EOF (verified), so it stays
> containerised.

---

## Prerequisites, every time

Postgres and the two containerised servers need the Docker daemon. If Docker
Desktop isn't running, three of the four servers fail to start.

```powershell
docker compose up -d          # start Postgres
docker compose ps             # confirm healthy
```

---

## `postgres` — local Postgres, read-only

A `postgres:17` container defined in `docker-compose.yml`, seeded from
`infra/postgres/init/` with a small issue-tracker schema (authors,
repositories, issues, comments, plus a view) — shaped to have real joins and
index skew so the tuning tools have something to say.

Reachable on `127.0.0.1:5432` only. Data lives in the named volume
`mcp-lab-pgdata` and survives `docker compose down`; `down -v` destroys it.

**Nine tools:** `list_schemas`, `list_objects`, `get_object_details`,
`execute_sql`, `explain_query`, `analyze_db_health`, `analyze_query_indexes`,
`analyze_workload_indexes`, `get_top_queries`.

The image is built from `infra/postgres/Dockerfile` rather than stock
`postgres:17`, because two of those tools need extensions that aren't there by
default: **hypopg** (hypothetical indexes — lets the advisor ask "what would the
planner do if this index existed?") and **pg_stat_statements** (which also needs
`shared_preload_libraries`, set in `docker-compose.yml`). Without them,
`analyze_workload_indexes` and `get_top_queries` just report the extension is
missing.

The index advisor also refuses to run against stale statistics, so the seed
script ends with `ANALYZE;`. It reports "no recommendations" on a freshly seeded
database — that's correct, not a failure: it advises from recorded query
workload, so run some queries through `execute_sql` first and ask again.

### Why the launch command pins `mcp<2`

`.mcp.json` starts it as `uvx --with "mcp<2" --from postgres-mcp postgres-mcp`,
not plain `uvx postgres-mcp`. The `--with` is load-bearing.

`uvx` builds a throwaway environment and resolves dependencies fresh each time,
so it picks up the *newest* release of anything `postgres-mcp` doesn't pin.
`mcp` 2.0 removed `mcp.server.fastmcp`; `postgres-mcp` 0.3.0 still imports it.
The result is a server that dies at startup with:

```
ModuleNotFoundError: No module named 'mcp.server.fastmcp'
```

which surfaces in the dashboard as a `postgres` server stuck on *connecting*
forever, and in Claude Code as `/mcp` showing it failed. Pinning below 2.0
resolves it until upstream catches up.

Worth generalising: **`uvx` is convenient because it doesn't pin, and fragile
for exactly the same reason.** The same class of breakage can arrive at any time
for `docker` (also launched via `uvx`) without a single line of this repository
changing. That is the reasoning behind the nightly `e2e.yml` job in
[`CICD.md`](CICD.md) — it exists to find this on a schedule instead of the next
time you sit down to use the thing.

This repository's own `pyproject.toml` carries the same ceiling
(`mcp[cli]>=1.28.1,<2`) for the same reason: `src/notes_server/server.py`
imports `FastMCP` from that module.

### Two independent read-only guarantees

This is the part worth understanding, because one of them is real and the other
is a convenience:

1. **`--access-mode=restricted`** — the MCP server parses SQL and refuses
   anything that isn't a read. Enforced in *application code*. Verified:
   `DELETE FROM issues` and `DROP TABLE comments` both come back as
   `Error validating query`.
2. **The `mcp_ro` database role** — created by `init/02-readonly-role.sql` with
   `GRANT SELECT` and nothing else. Enforced by *Postgres itself*. Verified:
   `DELETE` as `mcp_ro` returns `permission denied for table issues`.

Layer 1 is a policy the server chooses to apply. Layer 2 is a boundary the
database enforces regardless of what the server does. If you swap the MCP
server, or someone drops the flag from `.mcp.json`, layer 2 still holds. Never
rely on layer 1 alone.

The `mcp` superuser role also exists, for `psql` and migrations. It is not the
role the MCP server uses.

### Things to ask Claude

```
> what tables are in the mcplab database?
> which repositories have the most open issues?
> analyze the database health and tell me what's wrong
> the issues table has no index on state — would adding one help?
```

That last one is the interesting one: the seed data deliberately omits indexes
on `issues.state` and `issues.opened_at`.

---

## `github` — read-only, requires a PAT

The official server (`ghcr.io/github/github-mcp-server`, same digest Docker's
catalog pins) launched with `stdio --read-only`.

### One-time setup

1. Create a **fine-grained** PAT at
   <https://github.com/settings/personal-access-tokens>
   - Repository access: only the repos you want reachable
   - Permissions, all **Read-only**: Contents, Issues, Pull requests, Metadata
   - Set an expiry
2. Register it:
   ```powershell
   .\scripts\setup-env.ps1 -GithubToken github_pat_11ABC...
   ```
   On macOS/Linux, add it to `.env` instead and re-run the setup script:
   ```bash
   echo 'GITHUB_PERSONAL_ACCESS_TOKEN=github_pat_11ABC...' >> .env
   eval "$(./scripts/setup-env.sh --eval)"
   ```
3. **Fully restart Claude Code.**

Skipping this entirely is fine — with no token the `github` server reports as
`skipped` and everything else works.

### Two layers again

`--read-only` makes the server advertise only read tools — the ~15 write tools
in its catalogue (`create_branch`, `push_files`, `merge_pull_request`,
`delete_file`, …) are never exposed. But that is the *server's* choice.

Scoping the PAT to read-only is the boundary GitHub enforces. Do both. A
read-write PAT behind a `--read-only` server is one config edit away from being
a write-capable agent.

To go read-write later, drop `--read-only` from `.mcp.json` **and** re-scope the
PAT. Prefer `--toolsets` to enable only the groups you need rather than all of
them.

---

## `docker` — container management, 19 tools ⚠️

`mcp-server-docker`, run via `uvx`. Talks to the Docker daemon over the local
socket.

**5 read tools:** `list_containers`, `list_images`, `list_networks`,
`list_volumes`, `fetch_container_logs`.

**14 write tools:** `create_container`, `run_container`, `recreate_container`,
`start_container`, `stop_container`, `remove_container`, `pull_image`,
`push_image`, `build_image`, `remove_image`, `create_network`,
`remove_network`, `create_volume`, `remove_volume`.

### Why not Docker's own catalog server

Docker MCP Toolkit ships a `docker` server that wraps the Docker CLI, and it is
**broken in v0.20.0** — worth documenting so nobody re-derives it:

- The gateway advertises the tool with an empty schema (`{"type": "object"}`),
  even though the catalog defines a required `args: string[]`.
- Calls fail with an empty error string for every argument shape, including
  Docker's own `docker mcp tools call docker ps`.
- The gateway log shows it launching `docker:cli` with **no command appended** —
  the catalog's `"command": ["{{args|into}}"]` template never expands. Gateway
  `--version 1` fails differently (`calling "initialize": EOF`).

`mcp-server-docker` is also the better shape regardless: discrete named tools
can be allowlisted individually, which a single passthrough tool cannot.

### Holding it safely

The Docker daemon runs with host-level privileges — `run_container` with a bind
mount of `C:\` reads your whole drive. Unlike Postgres, there is **no read-only
mode** here.

- Keep Claude Code's approval prompts **on** for the 14 write tools. Because
  they're named, you can be surgical — allow `mcp__docker__list_*` and
  `mcp__docker__fetch_container_logs`, prompt for everything else.
- Note it bypasses the Postgres read-only work entirely: `run_container` can
  start a psql container and connect as the `mcp` superuser. Those guarantees
  describe the `postgres` server, not this one.

### Things to ask Claude

```
> what containers are running?
> show me the logs for mcp-postgres
> how much disk are my docker volumes using?
```

---

## Troubleshooting

**`no password supplied` from Postgres, but the variable is set.**
Environment variables are inherited at process start. `setup-env.ps1` writes to
the registry (and `setup-env.sh` only affects the shell you ran it in); a Claude
Code that was already running keeps its old, empty environment. Fully restart it
— not just a new tab.

**A server shows as `skipped`, naming an environment variable.**
That is the intended report, not a failure: the variable it needs is unset or
empty, so the hub does not even try to launch it. Set the variable, restart, and
it will connect. This is deliberately distinct from `failed`, which means the
server was launched and something went wrong.

**A server shows as failed in `/mcp`.**
Check the daemon first (`docker compose ps`). Then run the exact command from
`.mcp.json` by hand in a terminal — the error is almost always visible there
and invisible through the client.

**`analyze_db_health` reports permission errors.**
The `mcp_ro` grants are missing something. `init/` scripts only run when the
volume is first created, so after editing them:
`docker compose down -v; docker compose up -d` (this destroys the data).

**Orphaned `crystaldba/postgres-mcp` containers.**
Left over from the containerised configuration (see the note at the top). Clear
them with:
```powershell
docker ps -aq --filter ancestor=crystaldba/postgres-mcp | ForEach-Object { docker rm -f $_ }
```

**Changed `.mcp.json`?** Restart Claude Code; it reads the file at startup.
