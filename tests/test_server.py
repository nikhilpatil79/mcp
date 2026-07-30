"""Tests that drive the server the way a real client does.

The SDK ships an in-memory transport (`create_connected_server_and_client_session`)
that wires a ClientSession straight to the server with no subprocess and no
sockets. This is the right way to test an MCP server: you exercise the actual
protocol -- `list_tools`, `call_tool`, `read_resource` -- rather than calling
the underlying Python functions and hoping the decorators did their job.
"""

from __future__ import annotations

import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from notes_server.server import mcp
from notes_server.store import NoteStore


@pytest.fixture(autouse=True)
def temp_store(tmp_path, monkeypatch):
    """Point the server's store at a throwaway file for each test.

    The tool functions resolve the module-level `store` name at call time, so
    swapping the module attribute is enough -- no need to touch the decorators.
    """
    fresh = NoteStore(path=tmp_path / "notes.json")
    monkeypatch.setattr("notes_server.server.store", fresh)
    return fresh


async def test_tools_are_discoverable():
    """`tools/list` is what the model actually sees -- assert on it."""
    async with create_connected_server_and_client_session(mcp) as client:
        result = await client.list_tools()
        names = {t.name for t in result.tools}
        assert names == {"add_note", "search_notes", "delete_note", "retag_notes"}

        search = next(t for t in result.tools if t.name == "search_notes")
        # The docstring became the description the model reads.
        assert "Find notes" in (search.description or "")
        # Annotations survive the round trip.
        assert search.annotations is not None
        assert search.annotations.readOnlyHint is True
        # `ctx` must NOT appear in the schema -- it is injected, not supplied.
        retag = next(t for t in result.tools if t.name == "retag_notes")
        assert "ctx" not in retag.inputSchema.get("properties", {})


async def test_add_and_search_roundtrip():
    async with create_connected_server_and_client_session(mcp) as client:
        await client.call_tool("add_note", {"title": "MCP basics", "body": "JSON-RPC", "tags": ["mcp"]})
        await client.call_tool("add_note", {"title": "Groceries", "body": "milk", "tags": ["home"]})

        result = await client.call_tool("search_notes", {"query": "json"})
        # Because search_notes returns a pydantic model, the client gets
        # machine-readable structured content, not just text to re-parse.
        assert result.structuredContent is not None
        assert result.structuredContent["count"] == 1
        assert result.structuredContent["notes"][0]["title"] == "MCP basics"

        by_tag = await client.call_tool("search_notes", {"query": "", "tag": "home"})
        assert by_tag.structuredContent["count"] == 1


async def test_tool_error_is_reported_not_raised():
    """A failing tool comes back as isError, so the model can self-correct."""
    async with create_connected_server_and_client_session(mcp) as client:
        result = await client.call_tool("delete_note", {"note_id": 999})
        assert result.isError is True
        assert "No note with ID 999" in result.content[0].text


async def test_static_resource():
    async with create_connected_server_and_client_session(mcp) as client:
        await client.call_tool("add_note", {"title": "A", "body": "x", "tags": ["t"]})

        result = await client.read_resource("notes://stats")
        payload = json.loads(result.contents[0].text)
        assert payload["total_notes"] == 1
        assert payload["tags"] == {"t": 1}


async def test_resource_template():
    """One declaration, a whole family of URIs."""
    async with create_connected_server_and_client_session(mcp) as client:
        await client.call_tool("add_note", {"title": "Templated", "body": "hello", "tags": []})

        templates = await client.list_resource_templates()
        assert any(t.uriTemplate == "notes://note/{note_id}" for t in templates.resourceTemplates)

        result = await client.read_resource("notes://note/1")
        assert "# Templated" in result.contents[0].text


async def test_prompts():
    async with create_connected_server_and_client_session(mcp) as client:
        listed = await client.list_prompts()
        assert {p.name for p in listed.prompts} == {"summarise_tag", "weekly_review"}

        single = await client.get_prompt("summarise_tag", {"tag": "mcp"})
        assert len(single.messages) == 1
        assert "tagged 'mcp'" in single.messages[0].content.text

        multi = await client.get_prompt("weekly_review", {"focus": "ideas"})
        assert [m.role for m in multi.messages] == ["user", "assistant"]
