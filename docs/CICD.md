# CI/CD, and where Claude Code sits in it

Two questions, asked at different moments:

| | Question | Trigger | Lives in |
| --- | --- | --- | --- |
| **CI** — continuous integration | *Is this change good?* | every push, every pull request | `.github/workflows/ci.yml` |
| **CD** — continuous delivery | *Make this version available.* | a human pushes a tag | `.github/workflows/release.yml` |

Everything else is detail. If a pipeline confuses you, work out which of those
two questions it is answering and it usually resolves.

The distinction people get wrong is that **CD is not "CI, but at the end"**. CI
runs constantly and is allowed to fail — that is its job. CD runs rarely,
deliberately, and touches the outside world. They have different triggers,
different permissions, and different consequences when they go wrong. This repo
keeps them in separate files for that reason.

> **The first run was red, and the reason is worth keeping.** Every job failed
> in about two seconds — before a line of project code ran — because the
> workflows referenced `astral-sh/setup-uv@v9`. That tag does not exist:
> astral-sh stopped publishing moving major aliases after `v7` and now ships
> only exact versions like `v9.0.0`. GitHub resolves every `uses:` before
> running a step, so an unresolvable ref kills the job instantly.
>
> Two things generalise from that. **A job that fails in seconds is almost never
> your code** — it is checkout, action resolution, or auth. And **`@v9` is a
> promise the publisher has to keep**: a major-version alias exists only if
> somebody maintains it, so verify the tag exists rather than assuming the
> convention holds.

> **Prefer to look at it than read about it?** Start the dashboard and open
> **<http://127.0.0.1:8765/pipeline>**. It lays the same material out visually,
> lets you run each CI stage locally and watch it pass, and puts the two Claude
> jobs side by side with what each can and cannot do. The triggers, permissions
> and tool flags shown there are parsed from the workflow files as the page
> loads, so they are the real ones.

---

## Step zero — get it onto GitHub

Nothing above happens until the code is on GitHub:

```bash
cd mcp       # wherever you cloned it
git add -A
git status       # confirm .env is NOT listed. It is gitignored; check anyway.
git commit -m "MCP teaching workspace: server, dashboard, docs, CI"
gh repo create mcp --public --source=. --push
```

Check `git status` before that first commit even though `.gitignore` covers
`.env`. A secret is cheap to keep out and expensive to remove — once it is in
the history, rotating the credential is the only real fix, because rewriting
history does not retract what anyone already cloned.

Then, on the repository's **Settings → Branches**, add a rule for `main`
requiring the `Lint`, `Protocol tests` and `Live MCP servers` checks to pass
before merging. A pipeline nobody is required to listen to is decoration —
branch protection is the thing that converts a green check into a gate.

---

## What is in the pipeline, and why

### `ci.yml` — four widening circles

```
lint          seconds     does it parse and follow house rules
test          ~1 min      does the server speak MCP correctly (two OSes)
integration   ~3 min      do the real servers start and answer
build         seconds     does it package
```

Ordered cheapest-first, and `integration` declares `needs: [lint, test]`. The
reason is not tidiness — it is that a broken build should tell you *quickly*.
Spending three minutes standing up Postgres to discover a syntax error is a
pipeline that people learn to ignore.

Three details in there worth stealing for any project:

**`uv sync --locked`, not `--frozen`.** `--locked` fails if `uv.lock` has
drifted from `pyproject.toml`. That catches "I added a dependency and forgot to
commit the lockfile" — a class of bug that otherwise only appears on somebody
else's machine, a week later.

**`docker compose up -d --wait`.** Blocks until the healthcheck in
`docker-compose.yml` passes. The alternative — a `sleep 10` — is the single
most common source of flaky CI in existence.

**The read-only assertion:**

```yaml
uv run python scripts/drive_servers.py postgres | tee smoke.log
grep -q "write refused: YES" smoke.log
```

A security control nobody tests is a security control you are *hoping* about.
`infra/postgres/init/02-readonly-role.sql` grants `mcp_ro` nothing but SELECT,
and `.mcp.json` starts the server with `--access-mode=restricted`. Both of
those are one careless edit away from being gone, and neither failure is
visible. This turns it into a red build.

That is a general principle, and it is the most transferable idea in this
document: **if a property matters, assert it in CI.** Not in a comment, not in
a runbook.

### `e2e.yml` — nightly, on purpose

It boots the whole stack and runs every dashboard lesson, checking that each
step behaved the way the lesson claims it behaves — including that the two
steps promising a refusal still get refused.

It runs on a schedule rather than on pull requests, and that choice is the
lesson. The job depends on `uvx` fetching `postgres-mcp` and `mcp-server-docker`
from PyPI at run time. When an upstream release breaks something, this job goes
red through no fault of the pull request that happened to be open.

> Fast deterministic gates block merges. Slow environment-dependent checks run
> on a timer.

Mixing the two gives you a pipeline that is red half the time for reasons
unrelated to the change, and a team that reflexively clicks "re-run". This
split is the usual cure.

### `release.yml` — the CD half

Triggered by `git push origin v0.1.0`, not by a merge. It:

1. **re-verifies the tagged commit.** "It passed CI on main" is not the same
   statement as "this tag is good" — a tag can point anywhere.
2. **publishes the wheel** to a GitHub Release, using the preinstalled `gh`
   CLI rather than a third-party action. Every `uses:` you add is somebody
   else's code running with your token; not adding one is a security decision.
3. **pushes the Postgres image** to GHCR, authenticating with the per-run
   `GITHUB_TOKEN`. No stored secret is involved.

It also names an `environment: release`. On its own that does nothing; add
required reviewers under **Settings → Environments** and the same job becomes a
manual approval gate. Worth knowing the hook exists before you need it.

---

## How you test an MCP server

This is the part that generalises to any MCP work you do later. Four layers,
each answering a question the layer below cannot:

| Layer | Where | Question it answers | Needs |
| --- | --- | --- | --- |
| **Protocol tests** | `tests/test_server.py` | does the server say the right things over MCP? | nothing |
| **Integration** | `scripts/drive_servers.py` | do the real servers start, authenticate, answer? | Docker |
| **Boundary assertion** | the `grep` in `ci.yml` | is the security control still there? | Docker |
| **End-to-end** | `scripts/check_dashboard.py` | does the whole product still tell the truth? | everything |

The first layer is the one people get wrong. The temptation is to import the
tool function and call it:

```python
from notes_server.server import add_note
assert add_note("t", "b", []) == ...          # tests almost nothing
```

That tests your Python and skips the entire protocol. It cannot tell you
whether the docstring became a usable description, whether `ctx` leaked into
the input schema, or whether `readOnlyHint` survived. Those are the things the
model actually sees.

The SDK ships an in-memory transport for exactly this — no subprocess, no
sockets, real protocol:

```python
async with create_connected_server_and_client_session(mcp) as client:
    result = await client.list_tools()
```

**Test the surface the model sees, not the function you wrote.** That is what
makes those six tests fast enough to run on Ubuntu and Windows on every push,
with no Docker anywhere.

---

## Secrets and identity

Three kinds of credential appear in this pipeline, and confusing them is where
CI security accidents come from.

**Invented, ephemeral.** `POSTGRES_PASSWORD` and `MCP_RO_PASSWORD` in the
integration job are plain text in the YAML. That is correct. The database
exists for three minutes, on one runner, reachable by nothing else. Making them
repository secrets would add ceremony and also break the job on forks, where
secrets are unavailable — so pull requests from contributors would fail for
reasons that look like their fault.

**Minted per run.** `GITHUB_TOKEN` is created when the job starts, scoped to
this repository, and expires when the job ends. It is what `gh release create`
and the GHCR push use. Nothing to store, nothing to rotate, nothing to leak.

**Genuinely secret.** `ANTHROPIC_API_KEY` — long-lived, costs money, works from
anywhere. Repository secret, referenced as `${{ secrets.ANTHROPIC_API_KEY }}`,
never echoed.

Two rules that follow:

- **`.env` never goes near CI.** It is gitignored and stays that way. CI builds
  its own throwaway credentials; that is why the integration job sets them as
  job-level `env` instead of writing a `.env` file.
- **Set `permissions:` at the top of every workflow.** Default repository
  settings can grant read-write to everything. Declaring `contents: read` at
  the top and widening it only on the one job that needs `contents: write`
  means an accident in the other jobs cannot push code. Both `ci.yml` and
  `release.yml` do this.

---

## Claude Code *in* the pipeline

This is the part that matters for thinking of yourself as an architect of these
systems rather than a user of them. Claude Code is not only something you run
in a terminal — it runs as a job, and the design questions change when it does.

Two workflows here, and their difference is the whole idea:

| | `claude.yml` | `claude-review.yml` |
| --- | --- | --- |
| Trigger | someone types `@claude` | a PR opens or is pushed to |
| `prompt:` input | **omitted** | **supplied** |
| Resulting mode | interactive — the comment is the instruction | automation — runs immediately |
| `contents` permission | `write` (it may push a fix) | `read` (a reviewer must not rewrite what it reviews) |

Supplying `prompt:` is what flips `anthropics/claude-code-action@v1` between
those modes. Same action, same key, opposite philosophy.

### The permission model changes when the human leaves

Interactively, the permission prompt is your safety net. You see
`Bash(rm -rf ...)` and you say no. In CI **there is no prompt**, and the agent
holds a token that can write to your repository.

So the flags in `claude_args` stop being convenience settings and become the
security model:

```yaml
claude_args: |
  --max-turns 15
  --model claude-sonnet-5
  --disallowedTools "Edit,Write,NotebookEdit,Bash"
```

Things worth knowing about that:

- **`--disallowedTools` beats `--allowedTools` for a reviewer.** A bare tool
  name removes the tool entirely; a scoped rule like `Bash(rm *)` leaves the
  tool available and denies matching calls. Allow-listing looks safer but
  breaks the moment the action needs a tool you did not think of — deny-listing
  what *mutates* is both tighter and more robust.
- **`--max-turns` is a cost control and a runaway control.** Both matter when
  nobody is watching.
- **`--strict-mcp-config`** makes it ignore every MCP config except the one you
  pass with `--mcp-config`. In a repository like this one — which ships a
  `.mcp.json` pointing at Docker and a database — that is how you stop a CI job
  inheriting tools you never meant it to have.
- **`.claude/` comes along.** `CLAUDE.md`, the subagents in `.claude/agents/`,
  and the skills in `.claude/skills/` are all in the checkout, so the agent in
  CI behaves like the agent on your machine. The `notes-librarian` subagent
  excludes `delete_note` from its allowlist; that exclusion holds in CI too.
  Repository configuration *is* deployment configuration.

### Headless, without the action

The action is a wrapper. Underneath it is the CLI in print mode, which you can
run in any pipeline — GitLab, Jenkins, a cron job on a box:

```bash
claude -p "Summarise what changed in the last 10 commits" \
  --max-turns 5 \
  --disallowedTools "Edit,Write,Bash" \
  --model claude-sonnet-5
```

Exit code and stdout, like any other command. If you are designing an
automation and GitHub Actions is not where it lives, this is the primitive.

### Cost

Every run spends tokens and runner minutes. `concurrency` with
`cancel-in-progress` (in `claude-review.yml`) means a fast follow-up push
cancels the review of the commit nobody is looking at any more. `timeout-minutes`
caps the damage from a stuck job. Neither is optional in a repository with more
than one person pushing to it.

---

## Running the checks locally

The pipeline runs nothing you cannot run yourself. This is the same sequence,
in order:

```powershell
uv sync --group dev --locked            # what CI installs
uv run ruff check .                     # the lint job
uv run pytest -q                        # the test job

docker compose up -d --wait             # the integration job
uv run python scripts/drive_servers.py  # ...and its real work
docker compose down

uv run mcp-lab-ui --no-open             # the e2e job, in one shell...
uv run python scripts/check_dashboard.py  # ...and another
```

If those pass locally they will almost certainly pass in CI, and when they do
not, the difference is nearly always the environment — a path, a missing
variable, an assumption about Windows. Which is the other reason the `test` job
runs on both Ubuntu and Windows.

> The `.mcp.json` `notes` entry used to hard-code an absolute path to one
> developer's home directory. That works forever on one machine and nowhere
> else — it leaks a username into a public repository and breaks for everyone
> who clones it. It now reads `${MCP_LAB_ROOT:-.}`, which resolves to whatever
> directory the MCP client launched from, and CI overrides it explicitly with
> `${{ github.workspace }}`.
>
> Portability bugs like that are precisely what a pipeline exists to find. The
> lesson generalises: any absolute path in a committed config file is a bug
> waiting for its second machine.

---

## The concepts, as a checklist

If you want a list to test yourself against:

**Pipeline design**
- [ ] CI answers *is this good*; CD answers *ship it*. Different triggers.
- [ ] Cheap gates first; expensive ones behind `needs:`.
- [ ] `concurrency` + `cancel-in-progress` to stop queueing dead runs.
- [ ] Deterministic checks block merges; flaky environment-dependent ones go on a schedule.
- [ ] Branch protection is what makes a check a gate.

**Correctness**
- [ ] Lockfile asserted current (`--locked`), not silently regenerated.
- [ ] Health checks and polling, never `sleep`.
- [ ] Security properties asserted, not documented.
- [ ] Test the interface a consumer sees — for MCP, the protocol, not the function.
- [ ] Diagnostics on failure (`if: failure()`), cleanup always (`if: always()`).

**Security**
- [ ] `permissions:` declared least-privilege at the top, widened per job.
- [ ] Ephemeral invented credentials for ephemeral infrastructure.
- [ ] `GITHUB_TOKEN` for anything inside GitHub; no stored secret needed.
- [ ] Real secrets in repository secrets, and workflows inert without them.
- [ ] Every `uses:` is third-party code holding your token — pin, minimise, and update via Dependabot.

**Agents in CI**
- [ ] `prompt:` present ⇒ automation mode; absent ⇒ responds to `@claude`.
- [ ] No human means no permission prompt: the tool rules *are* the control.
- [ ] A reviewing agent gets `contents: read` and no mutating tools.
- [ ] `--strict-mcp-config` so CI does not inherit MCP servers by accident.
- [ ] `--max-turns` and `timeout-minutes` bound cost and runaway.
- [ ] `.claude/` is deployment configuration, not local preference.

---

## Files

```
.github/
  dependabot.yml            weekly action + dependency updates, grouped
  workflows/
    ci.yml                  lint -> test -> integration -> build
    e2e.yml                 nightly full-stack check of the dashboard lessons
    release.yml             on a v* tag: verify, publish wheel, push image
    claude.yml              @claude in comments (interactive mode)
    claude-review.yml       automatic PR review (automation mode)
scripts/
  drive_servers.py          integration: drives every server over real stdio
  check_dashboard.py        e2e: runs every lesson, asserts it behaved as claimed
```
