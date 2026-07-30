"""The teaching server: every MCP primitive, once, with commentary.

================================================================================
WHAT MCP ACTUALLY IS
================================================================================
The Model Context Protocol is JSON-RPC 2.0 with an agreed-on vocabulary. That's
the whole idea. A *client* (Claude Code, Claude Desktop, an IDE) launches or
connects to a *server* (this file) and they exchange JSON messages over a
transport (stdin/stdout, or HTTP).

The protocol defines a handful of methods -- `tools/list`, `tools/call`,
`resources/read`, `prompts/get`, and so on. FastMCP's job is to turn your Python
functions into handlers for those methods and to generate the JSON Schema that
`tools/list` has to return. You write functions; the decorator does the wiring.

Read that again, because it dissolves most confusion: **an MCP server is not an
agent, and it contains no model.** It never calls Claude. It is a capability
provider that sits on the other end of a pipe, waiting to be asked.

================================================================================
THE THREE PRIMITIVES -- AND WHO CONTROLS EACH
================================================================================
The single most useful mental model in MCP is *who decides when this runs*:

  TOOLS      -- model-controlled.  Claude decides to call one, on its own,
                mid-reasoning. Tools do things and can have side effects.
                Analogous to: a function the model may invoke.

  RESOURCES  -- application-controlled.  The *client app* decides to read one
                and put it in context. Reading a resource should be free of
                side effects, like an HTTP GET.
                Analogous to: a file the app may attach.

  PROMPTS    -- user-controlled.  The human picks one from a menu (in Claude
                Code these surface as slash commands).
                Analogous to: a saved template the user may run.

If you remember nothing else, remember that a tool is something Claude reaches
for, a resource is something the app hands over, and a prompt is something the
user chooses. Picking the wrong primitive is the most common design mistake --
a "get_config" that should be a resource, exposed as a tool, invites the model
to call it repeatedly instead of the app loading it once.

================================================================================
HOW TO READ THIS FILE
================================================================================
Sections are numbered. Each one introduces exactly one idea. Domain logic lives
in `store.py` so that nothing here distracts from the protocol.
"""

from __future__ import annotations

from typing import Annotated, Literal

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.prompts import base
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from notes_server.store import NoteStore

# =============================================================================
# 1. THE SERVER OBJECT
# =============================================================================
# `name` identifies the server to the client. `instructions` is a rarely-used
# but high-leverage field: the client may show it to the model as a preamble
# explaining what this server is for. Treat it as the server's own system
# prompt -- a place to establish conventions the tool descriptions can't.
mcp = FastMCP(
    name="notes",
    instructions=(
        "A personal notes store. Use `search_notes` before `add_note` so you "
        "don't create duplicates. Tags are lowercase single words. When the "
        "user asks what they have written about a topic, prefer searching over "
        "listing everything."
    ),
)

# One shared store for the process. An MCP server is a long-lived process that
# handles many calls, so module-level state is fine and normal here.
store = NoteStore()


# =============================================================================
# 2. A MINIMAL TOOL -- and where the schema comes from
# =============================================================================
# The decorator inspects the type hints and builds a JSON Schema for the input.
# `int`, `str`, `list[str]`, pydantic models, and dataclasses all work.
#
# THE DOCSTRING IS NOT A COMMENT. It is shipped to the model as the tool's
# description, and it is the single biggest lever on whether the tool gets
# called correctly. Write it for Claude, not for a human maintainer: say what
# the tool does, and -- crucially -- *when to reach for it*.
#
# `Annotated[..., Field(description=...)]` attaches per-parameter descriptions
# to the generated schema. Worth the noise for anything ambiguous.
@mcp.tool()
def add_note(
    title: Annotated[str, Field(description="Short one-line title.")],
    body: Annotated[str, Field(description="The note's full text content.")],
    tags: Annotated[
        list[str] | None,
        Field(description="Lowercase single-word tags, e.g. ['mcp', 'python']."),
    ] = None,
) -> str:
    """Save a new note.

    Call this when the user wants something written down, remembered, or
    captured for later. Search first if a similar note might already exist.
    """
    note = store.add(title=title, body=body, tags=tags)
    return f"Saved note #{note.id}: {note.title}"


# =============================================================================
# 3. STRUCTURED OUTPUT -- returning data instead of prose
# =============================================================================
# Return a pydantic model (or dataclass, TypedDict, or a plain dict/list) and
# FastMCP emits an *output* schema alongside the text, so the client receives
# machine-readable `structuredContent` rather than a string the model has to
# re-parse. Prefer this for anything a program might consume.
#
# Returning a bare `str` (as in section 2) is the right call when the result is
# genuinely a human-readable confirmation. Don't stringify structured data.
class NoteSummary(BaseModel):
    """One note, trimmed for display in search results."""

    id: int
    title: str
    tags: list[str]
    preview: str = Field(description="First 120 characters of the body.")


class SearchResults(BaseModel):
    query: str
    count: int
    notes: list[NoteSummary]


@mcp.tool(
    # Annotations are *hints to the client UI*, not enforcement. A client may
    # use them to decide what to auto-approve vs. what needs a confirmation
    # dialog. They are advisory: never treat them as a security boundary.
    annotations=ToolAnnotations(
        title="Search notes",
        readOnlyHint=True,  # does not modify anything
        openWorldHint=False,  # touches only local state, not the internet
    )
)
def search_notes(
    query: Annotated[str, Field(description="Text to match in title or body.")] = "",
    tag: Annotated[str | None, Field(description="Optional tag filter.")] = None,
) -> SearchResults:
    """Find notes matching a text query and/or a tag.

    An empty query with no tag returns every note. Use this before adding a
    note to avoid creating a near-duplicate.
    """
    found = store.search(query, tag)
    return SearchResults(
        query=query,
        count=len(found),
        notes=[
            NoteSummary(
                id=n.id,
                title=n.title,
                tags=n.tags,
                preview=n.body[:120],
            )
            for n in found
        ],
    )


# =============================================================================
# 4. DESTRUCTIVE TOOLS -- annotations that change client behaviour
# =============================================================================
# `destructiveHint=True` tells the client this is not safely repeatable.
# `idempotentHint=False` says calling it twice is not the same as calling once.
# A well-behaved client uses these to gate on human approval.
@mcp.tool(
    annotations=ToolAnnotations(
        title="Delete note",
        readOnlyHint=False,
        destructiveHint=True,
        idempotentHint=False,
    )
)
def delete_note(note_id: Annotated[int, Field(description="ID of the note.")]) -> str:
    """Permanently delete a note by ID. Confirm with the user first."""
    if store.delete(note_id):
        return f"Deleted note #{note_id}."
    # Raising is the idiomatic way to signal a tool failure. FastMCP catches the
    # exception and returns a result flagged `isError: true`, which lets Claude
    # see what went wrong and self-correct -- far better than returning a string
    # like "error: not found" that looks to the model like a normal success.
    raise ValueError(f"No note with ID {note_id}. Use search_notes to list IDs.")


# =============================================================================
# 5. CONTEXT -- talking back to the client mid-call
# =============================================================================
# Declare a parameter annotated `Context` and FastMCP injects it. It is NOT
# part of the tool's schema -- the model never sees it, never fills it in.
#
# Context gives a long-running tool three things:
#   ctx.info/debug/warning/error  -> structured logs the client can display
#   ctx.report_progress(...)      -> a progress bar for multi-step work
#   ctx.read_resource(uri)        -> read this server's own resources
#
# Use progress reporting for anything that takes more than a second or two;
# without it the client just appears frozen.
@mcp.tool()
async def retag_notes(
    old_tag: Annotated[str, Field(description="Tag to replace.")],
    new_tag: Annotated[str, Field(description="Tag to replace it with.")],
    ctx: Context,
) -> str:
    """Rename a tag across every note that carries it."""
    targets = [n for n in store.all() if old_tag.lower() in n.tags]

    if not targets:
        await ctx.warning(f"No notes carry the tag '{old_tag}'.")
        return f"Nothing to do -- no notes tagged '{old_tag}'."

    await ctx.info(f"Retagging {len(targets)} note(s): {old_tag} -> {new_tag}")

    for i, note in enumerate(targets, start=1):
        note.tags = sorted({new_tag.lower() if t == old_tag.lower() else t for t in note.tags})
        # `total` lets the client render a determinate progress bar. If the
        # client didn't ask for progress, this call is a no-op -- safe to leave
        # in unconditionally.
        await ctx.report_progress(progress=i, total=len(targets), message=note.title)

    store.save()
    return f"Retagged {len(targets)} note(s) from '{old_tag}' to '{new_tag}'."


# =============================================================================
# 6. RESOURCES -- context the application loads, not the model
# =============================================================================
# A resource is addressed by URI and returns data. The scheme (`notes://`) is
# yours to invent; it is an identifier, not a network address.
#
# Reading a resource must be side-effect-free. If your function mutates
# anything, it is a tool wearing the wrong hat.
#
# The return type drives the MIME type: return a `str` for text, `bytes` for
# binary, or set `mime_type=` explicitly as below.
@mcp.resource("notes://stats", mime_type="application/json")
def notes_stats() -> dict:
    """Counts and tag histogram for the whole store.

    Cheap, stable, useful as ambient context -- exactly what a resource is for.
    """
    notes = store.all()
    return {
        "total_notes": len(notes),
        "tags": store.tags(),
        "latest": notes[-1].title if notes else None,
    }


# --- Resource templates ------------------------------------------------------
# A `{placeholder}` in the URI makes this a *template*: one declaration that
# serves a whole family of URIs. The client discovers the pattern via
# `resources/templates/list` and fills in the blank.
#
# Template parameters arrive as strings -- FastMCP coerces them to your
# annotated type, so `note_id: int` gets you an int.
@mcp.resource("notes://note/{note_id}", mime_type="text/markdown")
def note_by_id(note_id: int) -> str:
    """Render a single note as Markdown."""
    note = store.get(note_id)
    if note is None:
        raise ValueError(f"No note with ID {note_id}")
    tags = " ".join(f"#{t}" for t in note.tags) or "_untagged_"
    return f"# {note.title}\n\n{tags}\n\n{note.body}\n\n---\n_Created {note.created_at}_"


# =============================================================================
# 7. PROMPTS -- reusable templates the user invokes
# =============================================================================
# Returning a plain string is the simple form: it becomes a single user message.
# The parameters become the prompt's arguments, which the client collects from
# the user before sending.
@mcp.prompt(title="Summarise notes by tag")
def summarise_tag(tag: str) -> str:
    """Ask Claude to synthesise everything filed under one tag."""
    return (
        f"Read every note tagged '{tag}' using the notes server, then write a "
        f"short synthesis: the recurring themes, anything contradictory, and "
        f"what looks unfinished. Cite note IDs inline."
    )


# For multi-turn scaffolding, return a list of messages instead. This seeds the
# conversation with a specific shape -- useful when you want to pre-commit the
# model to a role or format before the user's real input lands.
@mcp.prompt(title="Weekly review")
def weekly_review(
    focus: Literal["all", "unfinished", "ideas"] = "all",
) -> list[base.Message]:
    """A two-turn scaffold that primes a structured review session."""
    return [
        base.UserMessage(
            f"Let's do my weekly notes review. Focus: {focus}. "
            f"Start by reading notes://stats to see what I've got."
        ),
        base.AssistantMessage(
            "I'll pull your stats first, then walk the notes and group them "
            "into: worth acting on, worth keeping, and safe to delete. "
            "I won't delete anything without asking."
        ),
    ]


# =============================================================================
# 8. RUNNING IT
# =============================================================================
# `stdio` is the transport for a locally-launched server: the client starts this
# process and speaks JSON-RPC over stdin/stdout.
#
# ==> THE ONE RULE OF STDIO SERVERS <==
# NEVER `print()` to stdout. Stdout *is* the protocol channel; a stray print
# injects garbage into the JSON-RPC stream and the client drops the connection
# with a confusing parse error. Use `ctx.info(...)`, or log to stderr.
#
# Use `streamable-http` instead when the server is a remote service that many
# clients connect to over the network.
def run() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    run()
