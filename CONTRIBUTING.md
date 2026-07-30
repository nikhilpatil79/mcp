# Contributing

Thanks for looking. This is a teaching repository, which changes what a good
contribution looks like — read the first section before opening a pull request.

## The comments are the product

People come here to learn what MCP is by reading the code. So:

- A change that makes the code cleaner but the explanation worse is a
  regression, and will be asked to change.
- If you change behaviour, change the surrounding prose in the same commit.
- A stale comment is treated as a bug, not as untidiness.

That is the whole review bar. Ordinary correctness matters too, but this is the
part that is easy to get wrong here and nowhere else.

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.13. Docker is optional —
you only need it for the Postgres server and the integration tests.

```bash
git clone https://github.com/nikhilpatil79/mcp.git
cd mcp
uv sync --group dev

# Generates .env with random passwords on first run.
./scripts/setup-env.sh          # macOS/Linux
.\scripts\setup-env.ps1         # Windows
```

## Before you open a pull request

```bash
uv run ruff check .    # must pass -- CI gates on this
uv run pytest -q       # must pass -- runs on Ubuntu and Windows in CI
```

Those two are the whole local gate. If they pass, CI almost certainly will; when
it does not, the difference is nearly always environmental — a path, a missing
variable, an assumption about Windows.

Optionally, if you have Docker and touched anything server-related:

```bash
docker compose up -d --wait
uv run python scripts/drive_servers.py     # exercises every server for real
docker compose down -v
```

### On `ruff format`

It runs in CI as **advisory only** (`continue-on-error: true`) and you are not
required to satisfy it. Some layout in the teaching files is hand-tuned for
readability and the formatter disagrees with it. Please do not submit a pull
request that reformats the codebase to please it.

## Security boundaries

Several deliberate constraints are load-bearing, documented in
[`SECURITY.md`](SECURITY.md) and listed in [`CLAUDE.md`](CLAUDE.md). A pull
request that loosens one — the read-only Postgres role, the `--read-only` and
`--access-mode=restricted` flags, the subagent allowlists, the `127.0.0.1`
binds — needs to say so explicitly in its description and explain why. CI
asserts the Postgres boundary with a `grep`, so weakening it turns the build red.

**Never commit `.env`.** It is gitignored; check `git status` anyway.

## Tests

`tests/` drives the MCP server the way a real client does, through the SDK's
in-memory transport rather than by calling the decorated functions:

```python
async with create_connected_server_and_client_session(mcp) as client:
    result = await client.list_tools()
```

That exercises the actual protocol — schema generation, annotations, error
wrapping — which is the part that breaks. New server tests should follow it.

Dashboard tests (`test_hub.py`, `test_pipeline.py`, `test_app.py`) run without
Docker or network by design. Keep them that way; anything needing a live stack
belongs in `scripts/check_dashboard.py`, which the nightly `e2e.yml` runs.

## Commits and pull requests

- Present tense, imperative: "Add resource template test", not "Added".
- Explain *why* in the body when the reason is not obvious from the diff.
- One logical change per pull request.

## Publishing your own copy

If you forked this to publish your own, point the URLs and badges at your own
account. They appear in `pyproject.toml` (`[project.urls]`), the README badges,
`CHANGELOG.md`, and `.github/ISSUE_TEMPLATE/config.yml` — one command does all
of them:

```bash
# macOS/Linux -- replace OWNER/REPO with your own
grep -rl 'nikhilpatil79/mcp' --exclude-dir=.git . |
  xargs sed -i 's|nikhilpatil79/mcp|OWNER/REPO|g'
```

```powershell
# Windows -- replace OWNER/REPO with your own
Get-ChildItem -Recurse -File -Exclude .git | Select-String -List 'nikhilpatil79/mcp' |
  ForEach-Object { (Get-Content $_.Path -Raw) -replace 'nikhilpatil79/mcp','OWNER/REPO' |
  Set-Content $_.Path -Encoding utf8 }
```

Note that the Python package is named `mcp-lab` (in `pyproject.toml`) while the
repository is named `mcp`. Those are independent — renaming one does not require
renaming the other.
