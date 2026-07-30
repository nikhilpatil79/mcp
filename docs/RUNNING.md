# Running it manually

Every command here is run by you, one at a time, no scripts. Run them from the
project root:

```bash
cd mcp-lab       # wherever you cloned it
```

---

## First, what the pieces actually are

There is **no separate "backend server" and "UI server"**. One Python process
serves both the JSON API and the HTML page. Worth knowing up front, because
looking for a second thing to start will waste your time.

Three layers, started bottom-up:

```
  ┌─ 3. Browser ────────────────────────────────┐   you open this
  │      http://127.0.0.1:8765                  │
  └──────────────────┬──────────────────────────┘
                     │ HTTP
  ┌─ 2. Python app ──▼──────────────────────────┐   you start this
  │   serves the API + the HTML page            │   (this IS the backend)
  │   and spawns the MCP servers as children:   │
  │     notes     -> python -m notes_server     │
  │     postgres  -> uvx postgres-mcp           │
  │     docker    -> uvx mcp-server-docker      │
  │     github    -> docker run ... (needs PAT) │
  └──────────────────┬──────────────────────────┘
                     │ SQL
  ┌─ 1. Postgres ────▼──────────────────────────┐   you start this
  │      docker container on 127.0.0.1:5432     │
  └─────────────────────────────────────────────┘
```

**You never start the MCP servers yourself.** Layer 2 launches them as child
processes and talks to them over stdin/stdout. That's how MCP works — the client
owns the server's lifetime. Starting one by hand just gives you a process
waiting silently for a client that never arrives.

---

## Starting it — step by step

### Step 1 — Docker Desktop

Launch Docker Desktop from the Start menu and wait for the whale icon to stop
animating. Then confirm the daemon is actually up:

```powershell
docker info --format "{{.ServerVersion}}"
```

Expect a version number like `28.4.0`. An error means it's still starting — wait
and retry. Everything below except the `notes` server depends on this.

### Step 2 — Postgres

```powershell
docker compose up -d
```

Confirm it's healthy before moving on (it takes a few seconds):

```powershell
docker compose ps
```

Expect `mcp-postgres` with status `Up ... (healthy)`. If it says `starting`,
wait and re-run.

### Step 3 — the backend (the Python app)

```powershell
uv run mcp-lab-ui
```

This is the one that matters. It:

- serves the API and the web page on port 8765
- launches all four MCP servers as child processes
- opens your browser automatically

You should see:

```
  MCP Lab dashboard  ->  http://127.0.0.1:8765
  Servers connect in the background; the page fills in as they do.
  Ctrl-C to stop.
```

**Leave this window open.** Closing it stops the dashboard. Some log lines from
the MCP servers will scroll past — that's normal, not errors.

Variations:

```powershell
uv run mcp-lab-ui --no-open       # don't launch a browser
uv run mcp-lab-ui --port 9000     # if 8765 is taken
```

### Step 4 — the UI

If it didn't open by itself, go to **<http://127.0.0.1:8765>** in any browser.

It's an ordinary local web page. No Claude account, no login, no extension.

Servers connect over a few seconds, so the page fills in progressively. Four
lesson cards appear; greyed-out ones say which server they're waiting on.

Three pages, linked from each other's header:

| Page | What it is |
| --- | --- |
| `/` | Guided MCP walkthroughs — start here |
| `/pipeline` | The CI/CD pipeline, and what Claude does in it. Each CI stage has a **run it now** button |
| `/wire` | The raw JSON-RPC dashboard, for once you know what you're looking at |

---

## Checking it worked

In a **second** terminal window (leave the app running in the first):

```bash
cd mcp-lab       # wherever you cloned it
uv run python scripts/drive_servers.py
```

This connects to each server independently and exercises it. Expect:

```
notes     -> 4 tools
postgres  -> 9 tools, write refused: YES
docker    -> 19 tools
github    -> SKIPPED (no PAT)
All servers responded.
```

`write refused: YES` is the important line — it means the read-only Postgres
setup is intact. Exit code 0 means everything passed.

---

## Stopping it

In reverse order:

| Stop | How |
| --- | --- |
| The backend + UI | **Ctrl-C** in the window running `uv run mcp-lab-ui` |
| Postgres | `docker compose down` |
| Everything, including data | `docker compose down -v` ⚠️ **destroys the database** |

`docker compose down` keeps your data — it lives in a Docker volume called
`mcp-lab-pgdata` and survives restarts and reboots. Only `-v` deletes it.

To confirm nothing is left running:

```powershell
docker ps
Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
```

Both should return nothing.

---

## When something doesn't work

**"port 8765 is already in use"** — an old copy is still running:

```powershell
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8765 -State Listen).OwningProcess -Force
```

**Page loads but every lesson is greyed out** — the servers didn't connect.
Almost always Docker isn't running. Check `docker compose ps`, then restart the
app.

**"Talking to a real database" stays greyed out, "currently connecting"** —
the container is fine; the *MCP server* died at startup. Get the real error:

```powershell
uv run python scripts/drive_servers.py postgres
```

If it says `No module named 'mcp.server.fastmcp'`, `uvx` resolved `mcp` 2.0,
which removed that module. `.mcp.json` pins `mcp<2` to prevent it — see
`docs/SERVERS.md`. Restart the dashboard after any `.mcp.json` change; it reads
the file once, at startup.

**Postgres lesson fails with `no password supplied`** — the app reads
`MCP_RO_PASSWORD` from your environment, falling back to the `.env` file. If
`.env` is missing, the password was never generated. Recreate it:

```powershell
docker compose down -v      # destroys data
docker compose up -d        # regenerates from infra/postgres/init/
```

**The `github` server always says skipped** — expected until you add a token.
It needs a fine-grained read-only PAT; see `docs/SERVERS.md`.

**Stray `postgres-mcp` containers pile up** — only happens if `.mcp.json` was
changed to run it via `docker run`. Clear them:

```powershell
docker ps -aq --filter ancestor=crystaldba/postgres-mcp | ForEach-Object { docker rm -f $_ }
```

---

## The short version

```bash
cd mcp-lab                    # wherever you cloned it
docker compose up -d          # 1. database
uv run mcp-lab-ui             # 2. backend + UI  (Ctrl-C to stop)
                              # 3. browser opens at http://127.0.0.1:8765
```
