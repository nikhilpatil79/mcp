# MCP and subagents, explained through this repo

Two topics, related but distinct:

- **MCP** is a wire protocol for giving a model access to capabilities. It is
  about *what an agent can reach*.
- **Subagents** are a Claude Code feature for delegating work to a separate
  context window with its own instructions and tool allowlist. They are about
  *how work is divided up*.

They meet at one point: a subagent's `tools:` list can include MCP tools, which
is how you give a specialist agent a narrow, curated slice of a server.

---

## Part 1 — MCP

### The shape of it

MCP is JSON-RPC 2.0 plus an agreed vocabulary of method names. That is the
entire invention. The value is not technical novelty; it is that everyone agreed
on the same nouns, so a server written once works in every client.

```
┌──────────────────┐                          ┌─────────────────┐
│  HOST (Claude    │                          │                 │
│  Code, Desktop)  │                          │   MCP SERVER    │
│                  │   JSON-RPC over stdio    │   (this repo)   │
│  ┌────────────┐  │ ◄──────────────────────► │                 │
│  │ MCP CLIENT │  │      or HTTP             │  tools          │
│  └────────────┘  │                          │  resources      │
│                  │                          │  prompts        │
│   the model      │                          │                 │
│   lives HERE ────┼── never in the server ──► │  (no model)    │
└──────────────────┘                          └─────────────────┘
```

The single most common misconception is that an MCP server is an agent. It is
not. **There is no model in this repository.** The server never calls Claude; it
sits on the end of a pipe and answers questions. All the intelligence is on the
host side.

### The three primitives, and who controls each

This is the load-bearing distinction in MCP design:

| Primitive     | Who decides to invoke it | Side effects | Analogy               |
| ------------- | ------------------------ | ------------ | --------------------- |
| **Tool**      | The **model**, mid-task  | Expected     | A function call       |
| **Resource**  | The **application**      | None — like a GET | A file attachment |
| **Prompt**    | The **user**             | N/A          | A saved template      |

Choosing wrong is the most common design error. Symptoms:

- **A resource modelled as a tool** — the model calls it repeatedly, burning
  turns and tokens on something the app should have loaded once. If your tool
  name starts with `get_` and it just returns state, it probably wants to be a
  resource.
- **A prompt modelled as a tool** — the model triggers a whole workflow on its
  own initiative when the user meant to choose it deliberately.
- **A tool modelled as a resource** — reading it mutates something, which breaks
  every client that assumes reads are safe to cache or repeat.

In this repo: `search_notes` is a tool (the model decides when it needs to look
something up), `notes://stats` is a resource (cheap ambient context the app can
attach), `summarise_tag` is a prompt (the user picks it).

### What the model actually sees

Only three things reach the model for each tool:

1. The **name**
2. The **description** — which FastMCP takes from your docstring
3. The **input schema** — generated from your type hints

That's it. Not the implementation, not the comments, not your variable names.
Which is why the docstring is the highest-leverage text in the whole server:

```python
@mcp.tool()
def search_notes(query: str = "", tag: str | None = None) -> SearchResults:
    """Find notes matching a text query and/or a tag.

    An empty query with no tag returns every note. Use this before adding a
    note to avoid creating a near-duplicate.
    """
```

Note the second paragraph. It says *when to reach for the tool*, not just what
the tool does. Descriptions that only restate the name ("Searches notes.") are
the usual reason a tool exists but never gets called at the right moment.

To see exactly what the model sees, look at the client-side view in
`tests/test_server.py:test_tools_are_discoverable` — asserting on `list_tools()`
is the honest way to check your descriptions and schemas.

### Message flow for one tool call

```
client → server   initialize                 (handshake, capability exchange)
client → server   tools/list                 (once, at startup)
                  ── model now knows the tools exist ──
client → server   tools/call {name, args}    (model decided to call one)
server → client   notifications/progress     (optional, via ctx.report_progress)
server → client   notifications/message      (optional, via ctx.info)
server → client   result {content, isError}
```

`isError: true` is worth dwelling on. When a tool raises, FastMCP catches it and
returns a *successful* JSON-RPC response whose payload is flagged as an error.
The model sees the message and can correct itself. That is why `delete_note`
raises `ValueError("No note with ID 999. Use search_notes to list IDs.")` — the
error text is written for the model, telling it what to do next.

### Transports

- **stdio** — the client launches the server as a subprocess and talks over
  stdin/stdout. Right for anything local. Used by this repo.
- **streamable-http** — the server is a network service many clients connect to.
  Right for a shared, remotely-hosted server.

**The one rule of stdio servers: never `print()` to stdout.** Stdout *is* the
protocol channel. A stray print injects text into the JSON-RPC stream and the
client dies with a parse error that gives no hint about the real cause. This is
the number one cause of "my server won't connect". Log via `ctx.info()` or to
stderr.

### Where state lives

The server process is long-lived and handles many calls, so module-level state
(`store = NoteStore()` in `server.py`) is normal. But the client launches the
process — you don't control its working directory, which is why `store.py`
resolves its path from an env var or an absolute location rather than a relative
one. Relative paths in an MCP server are a reliable source of "works when I run
it, breaks under Claude Code".

### What this server does not cover

Deliberately out of scope, so the file stays readable. Worth knowing they exist:

- **Sampling** — the server asking the *client* to run a model completion on its
  behalf. Inverts the usual direction; lets a server use intelligence without
  holding an API key.
- **Elicitation** — the server asking the user a question mid-tool-call
  (`ctx.elicit`, which is available in this SDK version).
- **Roots** — the client telling the server which directories it may operate in.
- **Completions** — argument autocomplete for prompts and resource templates.
- **Auth** — OAuth flows for remote HTTP servers.

---

## Part 2 — Subagents

### What they are

A subagent is a separate Claude instance with its own context window, its own
system prompt, and its own tool allowlist. The main agent delegates a task,
the subagent works through it, and only its **final answer** returns — all the
intermediate file reads, tool calls, and dead ends stay in the subagent's
context and never touch the main thread's.

That last point is the whole reason they exist. Two benefits:

1. **Context economy.** A search across forty files costs the main thread one
   paragraph of conclusion instead of forty files of content.
2. **Focus.** A subagent given one job and four tools behaves more predictably
   than one general agent given thirty tools and a vague brief.

### How they're defined

A Markdown file in `.claude/agents/` with YAML frontmatter. From this repo:

```markdown
---
name: notes-librarian
description: Use for anything involving the notes store — searching, saving...
tools: mcp__notes__search_notes, mcp__notes__add_note, mcp__notes__retag_notes, Read
model: sonnet
---

You are a librarian for the user's personal notes store...
```

| Field         | Purpose                                                         |
| ------------- | --------------------------------------------------------------- |
| `name`        | Identifier used to invoke it                                     |
| `description` | **How the main agent decides to delegate.** Write it as trigger conditions, not a job title |
| `tools`       | Allowlist. Omit the field entirely to inherit everything         |
| `model`       | Optional override — `haiku` for cheap mechanical work, `opus` for hard reasoning |

`description` is to a subagent what a docstring is to a tool: it is the only
thing the delegating agent reads when deciding whether this is the right
specialist. "Use when the user asks X, Y, or Z" beats "A notes expert."

Project-level agents live in `.claude/agents/`; personal ones in
`~/.claude/agents/`. Project-level wins on a name collision.

### Where MCP and subagents meet

MCP tools are addressable in a subagent's allowlist as
`mcp__<server-name>__<tool-name>`. The server name comes from the key in
`.mcp.json` — here, `notes`.

This is the useful composition. `notes-librarian` gets `search_notes`,
`add_note`, and `retag_notes` — but **not** `delete_note`. Destruction stays
with the main agent, where the user is present to confirm it. The allowlist is
a real capability boundary, not a suggestion, and it's a cleaner place to
enforce that policy than a sentence in a prompt asking the model to be careful.

Note the layering: `ToolAnnotations(destructiveHint=True)` on the server side is
an *advisory hint* to whatever client connects. Leaving the tool out of a
subagent's allowlist is *enforcement*. Use both; rely on the second.

### When not to use one

Delegation costs a round trip and the subagent starts with no knowledge of the
conversation so far — you have to brief it. Not worth it for work the main agent
could finish in two or three tool calls. Subagents pay off on breadth (searching
many files, checking many candidates) and on genuinely independent tracks that
can run in parallel.

---

## Try it

```bash
# See the protocol in a UI — the fastest way to build intuition
uv run mcp dev src/notes_server/server.py

# See what the model sees
uv run pytest tests/test_server.py::test_tools_are_discoverable -v
```

Then in Claude Code, with this project open: ask *"what MCP tools do you have?"*
to confirm the server connected, and ask the `mcp-explainer` subagent a
conceptual question to watch delegation happen.
