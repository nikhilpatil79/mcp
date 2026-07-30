# Security

## Scope, stated plainly

This is a **local teaching workspace**, not a hardened service. It is designed
to run on your own machine, bound to loopback, and nothing here is built to face
a network. Read this file before running it anywhere unusual.

The most important sentence in it:

> **The dashboard is unauthenticated and can invoke every tool on every
> connected server — including the Docker write tools, which can create,
> stop and remove containers.**

That is acceptable only because it binds to `127.0.0.1`. If you move it to
`0.0.0.0`, you have published a remote-code-execution endpoint on your network.
Don't.

## The deliberate boundaries

These are load-bearing. Each exists because the alternative is genuinely worse.

| Boundary | Where it lives | What it stops |
| --- | --- | --- |
| Read-only database role | `infra/postgres/init/02-readonly-role.sql` | The Postgres MCP server logs in as `mcp_ro`; `INSERT`/`UPDATE`/`DELETE`/`DROP` are refused by the database itself |
| `--access-mode=restricted` | `.mcp.json` | Second layer: the server refuses write SQL before it reaches Postgres |
| `--read-only` on the GitHub server | `.mcp.json` | No writes to your repositories, even with a token that would permit them |
| Subagent tool allowlists | `.claude/agents/*.md` | `notes-librarian` cannot call `delete_note` at all |
| Dashboard bind address | `src/mcp_lab_ui/app.py` | Loopback only |
| Postgres port bind | `docker-compose.yml` | `127.0.0.1:5432`, not `0.0.0.0:5432` |
| Claude Code permission allowlist | `.claude/settings.json` | Forces a human prompt on the 14 Docker write tools and `delete_note` |

Two of these deserve extra comment.

**The database boundary is two independent layers.** The `--access-mode`
flag is a well-behaved server choosing to refuse; the `mcp_ro` role is the
database refusing regardless of what the server tries. Neither is trusted alone,
and `ci.yml` asserts the combination holds by grepping the smoke-test output for
`write refused: YES`. A security control nobody tests is one you are only
hoping about.

**MCP tool annotations are not a security boundary.** `destructiveHint`,
`readOnlyHint` and friends are *advisory hints to the client UI*. A client may
use them to decide what needs a confirmation dialog. Nothing enforces them. The
enforcement in this repository comes from the subagent `tools:` allowlists and
the `.claude/settings.json` permission rules — and that distinction is one of
the things the repository exists to teach.

## Credentials

- `.env` is gitignored and holds generated local passwords. It is never
  committed. `.env.example` is the committed template.
- The generated passwords protect a database bound to loopback that exists for
  local experimentation. They are not shared with anything else — but they are
  still credentials, so `setup-env.sh` writes the file mode `600`.
- The GitHub PAT should be **fine-grained and read-only**. The server is
  additionally launched with `--read-only`; use both, not either.
- CI uses obviously-fake inline credentials
  (`ci-postgres-not-a-secret`) for a database that lives for about three
  minutes inside the runner and is never reachable from outside it. This is
  deliberate: it keeps the integration job runnable on forks, where repository
  secrets are unavailable. Do not copy that pattern for anything real.
- `ANTHROPIC_API_KEY` is read from repository secrets and the Claude workflows
  are inert without it — they check `if: env.ANTHROPIC_API_KEY != ''` before
  doing anything.

## If you find a problem

Open a regular issue for anything affecting the teaching material, the CI
configuration, or a boundary described above that does not hold as documented.

For something you believe is genuinely sensitive, use GitHub's private
reporting — **Security → Report a vulnerability** on the repository — rather
than a public issue.

Please include what you ran, what happened, and what you expected. Given the
scope above, "the dashboard let me call a Docker tool" is documented behaviour
rather than a vulnerability; "the read-only Postgres role accepted a write" very
much is one.

## Supported versions

The `main` branch is the only supported version. This is a teaching repository
with no backport policy — fixes land on `main` and go out in the next tag.
