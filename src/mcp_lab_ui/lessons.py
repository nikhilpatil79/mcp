"""Guided lessons: real MCP calls, narrated in plain English.

Nothing here is simulated. Each step runs an actual operation against an actual
running server, and the wire frames it produced are attached to the step. The
narration explains what just happened; the raw JSON is there if you want it.

That ordering is the whole point. Showing someone a JSON-RPC log and expecting
understanding to follow is backwards -- you need to know what you're looking at
before the log means anything.
"""

from __future__ import annotations

from typing import Any

from mcp_lab_ui.hub import Hub

# Each step: what to run, and what to say about it.
LESSONS: list[dict[str, Any]] = [
    {
        "id": "what-is-a-tool",
        "title": "What is a tool?",
        "hook": "Start here",
        "summary": (
            "A tool is a function on the server that Claude can decide to call. "
            "Watch Claude find out what's available, then use one."
        ),
        "server": "notes",
        "steps": [
            {
                "op": "list_tools",
                "title": "Claude asks: what can you do?",
                "explain": (
                    "When Claude Code connects to a server, the first thing it does is ask for a "
                    "list of tools. The server replies with a name, a description, and the shape "
                    "of the arguments for each one.\n\n"
                    "This is how Claude knows the tools exist at all. Nothing is hard-coded."
                ),
                "takeaway": "Claude discovers tools at runtime — it doesn't know them in advance.",
            },
            {
                "op": "call_tool",
                "tool": "add_note",
                "args": {
                    "title": "My first note",
                    "body": "Created from the guided lesson.",
                    "tags": ["lesson"],
                },
                "title": "Claude uses one",
                "explain": (
                    "Now Claude calls `add_note` with some arguments. The server runs the actual "
                    "Python function, saves the note to disk, and sends back a result.\n\n"
                    "Claude didn't write the note to disk. The server did. Claude only asked."
                ),
                "takeaway": "Claude asks; the server does the work and reports back.",
            },
            {
                "op": "call_tool",
                "tool": "search_notes",
                "args": {"query": "lesson"},
                "title": "And reads it back",
                "explain": (
                    "A second call, this time to search. The note we just created comes back.\n\n"
                    "Notice the result is structured data, not a sentence. The server returns "
                    "clean JSON so Claude doesn't have to guess at parsing prose."
                ),
                "takeaway": "That's the whole loop: ask → do → answer. Everything else is detail.",
            },
        ],
    },
    {
        "id": "who-decides",
        "title": "Tools vs resources vs prompts",
        "hook": "The one distinction that matters",
        "summary": (
            "MCP has three kinds of thing. They differ by ONE question: who decides to use it?"
        ),
        "server": "notes",
        "steps": [
            {
                "op": "call_tool",
                "tool": "search_notes",
                "args": {"query": ""},
                "title": "A TOOL — the model decides",
                "explain": (
                    "Claude chose to call this, on its own, in the middle of thinking about your "
                    "question. Nobody clicked anything.\n\n"
                    "Tools are for doing things, and they're allowed to have side effects — "
                    "writing files, sending email, changing a database."
                ),
                "takeaway": "TOOL = model-controlled. Claude reaches for it.",
            },
            {
                "op": "read_resource",
                "uri": "notes://stats",
                "title": "A RESOURCE — the application decides",
                "explain": (
                    "A resource is data with an address, like a file path. The *app* (Claude Code) "
                    "decides to load it and put it in Claude's context.\n\n"
                    "Reading one must never change anything — think of it like opening a file, "
                    "not running a command."
                ),
                "takeaway": "RESOURCE = app-controlled. Read-only, always safe to re-read.",
            },
            {
                "op": "get_prompt",
                "name": "weekly_review",
                "args": {"focus": "ideas"},
                "title": "A PROMPT — you decide",
                "explain": (
                    "A prompt is a saved template that *you* pick deliberately — in Claude Code "
                    "these show up as slash commands.\n\n"
                    "It's not something Claude triggers. It's a starting point you choose."
                ),
                "takeaway": "PROMPT = user-controlled. You pick it from a menu.",
            },
        ],
    },
    {
        "id": "when-it-fails",
        "title": "What happens when something goes wrong",
        "hook": "Why errors aren't crashes",
        "summary": "A failing tool doesn't crash anything. It hands Claude a note explaining the problem.",
        "server": "notes",
        "steps": [
            {
                "op": "call_tool",
                "tool": "delete_note",
                "args": {"note_id": 9999},
                "expect_error": True,
                "title": "Ask for something impossible",
                "explain": (
                    "We ask the server to delete note #9999, which doesn't exist.\n\n"
                    "Look at what comes back: the message is a perfectly normal, *successful* "
                    "reply. It isn't an exception or a broken connection. The payload just "
                    "carries a flag saying `isError`, plus a human-readable explanation."
                ),
                "takeaway": (
                    "Claude can read that message and correct itself — try a different ID, or ask "
                    "you. A crash would give it nothing to work with."
                ),
            },
        ],
    },
    {
        "id": "real-database",
        "title": "Talking to a real database",
        "hook": "A useful server, and a safety boundary",
        "summary": (
            "The same protocol, but the server is a real PostgreSQL database — "
            "deliberately locked to read-only."
        ),
        "server": "postgres",
        "steps": [
            {
                "op": "call_tool",
                "tool": "execute_sql",
                "args": {"sql": "SELECT repository, open_issues FROM open_issue_counts ORDER BY open_issues DESC;"},
                "title": "Run a real query",
                "explain": (
                    "This is a genuine SQL query against Postgres running in Docker on your "
                    "machine. The server executed it and returned real rows.\n\n"
                    "This is what makes MCP useful rather than just interesting — Claude can now "
                    "answer questions about data it could never have seen otherwise."
                ),
                "takeaway": "Same ask → do → answer loop. Only the server changed.",
            },
            {
                "op": "call_tool",
                "tool": "execute_sql",
                "args": {"sql": "DELETE FROM issues;"},
                "expect_error": True,
                "title": "Now try to destroy the data",
                "explain": (
                    "We ask it to delete every row. It refuses.\n\n"
                    "Two independent things stop this. The server was started in read-only mode, "
                    "so it rejects any statement that isn't a read. And separately, the database "
                    "user it logs in as has only been granted SELECT — so even if the server had "
                    "a bug, Postgres itself would refuse."
                ),
                "takeaway": (
                    "Giving Claude database access doesn't mean giving it write access. "
                    "You choose the boundary."
                ),
            },
        ],
    },
]

BY_ID = {lesson["id"]: lesson for lesson in LESSONS}


def catalogue(hub: Hub) -> list[dict]:
    """Lesson list with an availability flag, so the UI can grey out what can't run."""
    out = []
    for lesson in LESSONS:
        server = lesson["server"]
        ready = hub.status.get(server, {}).get("state") == "ready"
        out.append(
            {
                "id": lesson["id"],
                "title": lesson["title"],
                "hook": lesson["hook"],
                "summary": lesson["summary"],
                "server": server,
                "steps": len(lesson["steps"]),
                "ready": ready,
                "blocked": None
                if ready
                else f"needs the '{server}' server (currently {hub.status.get(server, {}).get('state', 'unknown')})",
            }
        )
    return out


def _outcome(result: dict) -> str:
    """How did this call actually end?

    Servers don't agree on how to report a refusal, and pretending otherwise
    would teach the wrong thing:

      "error_flag"  the server set the protocol's `isError` flag (the notes
                    server does this -- FastMCP sets it when a tool raises)
      "error_text"  the call succeeded at the protocol level, but the server
                    wrote an error message into the text (postgres-mcp does
                    this when it refuses a write)
      "ok"          it worked
    """
    if result.get("kind") != "tool_result":
        return "ok"
    if result.get("isError"):
        return "error_flag"
    text = (result.get("text") or "").strip().lower()
    if text.startswith("error") or "validating query" in text:
        return "error_text"
    return "ok"


async def _run_step(hub: Hub, server: str, step: dict) -> dict:
    op = step["op"]
    if op == "list_tools":
        tools = await hub.list_tools(server)
        return {"kind": "tools", "tools": tools}
    if op == "call_tool":
        result = await hub.call_tool(server, step["tool"], step.get("args") or {})
        return {"kind": "tool_result", "call": {"tool": step["tool"], "args": step.get("args") or {}}, **result}
    if op == "read_resource":
        result = await hub.read_resource(server, step["uri"])
        return {"kind": "resource", "uri": step["uri"], **result}
    if op == "get_prompt":
        result = await hub.get_prompt(server, step["name"], step.get("args") or {})
        return {"kind": "prompt", "name": step["name"], **result}
    raise ValueError(f"unknown op: {op}")


async def run_lesson(hub: Hub, lesson_id: str) -> dict:
    """Execute every step, attaching narration and the wire frames each produced."""
    lesson = BY_ID.get(lesson_id)
    if lesson is None:
        raise ValueError(f"no lesson '{lesson_id}'")

    server = lesson["server"]
    if hub.status.get(server, {}).get("state") != "ready":
        raise RuntimeError(
            f"the '{server}' server isn't running, so this lesson can't run. "
            f"Try: docker compose up -d"
        )

    steps = []
    for spec in lesson["steps"]:
        before = hub.seq
        try:
            result = await _run_step(hub, server, spec)
            failed = None
        except Exception as exc:  # noqa: BLE001 -- show it in the lesson
            result, failed = {}, f"{type(exc).__name__}: {exc}"

        steps.append(
            {
                "title": spec["title"],
                "explain": spec["explain"],
                "takeaway": spec.get("takeaway"),
                "expect_error": spec.get("expect_error", False),
                "outcome": _outcome(result),
                "result": result,
                "failed": failed,
                # The actual protocol messages this step caused.
                "frames": hub.frames_since(before, server),
            }
        )

    return {
        "id": lesson["id"],
        "title": lesson["title"],
        "summary": lesson["summary"],
        "server": server,
        "steps": steps,
    }
