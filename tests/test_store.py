"""Tests for the storage layer, with no MCP in sight.

`store.py` deliberately contains no protocol code, so it is testable as plain
Python -- which is the easiest argument for keeping that separation. These cover
the paths that are easy to get wrong and invisible when they break: recovering
from a corrupt file, not clobbering it, and the tag/id bookkeeping.
"""

from __future__ import annotations

import json

import pytest

from notes_server.store import Note, NoteStore, _default_db_path


@pytest.fixture
def store(tmp_path):
    return NoteStore(path=tmp_path / "notes.json")


# --- ids and normalisation ---------------------------------------------------


def test_ids_increment_and_do_not_reuse(store):
    """A deleted id must not be handed out again.

    Reuse would silently repoint any note:// resource URI or saved id at
    different content, which is worse than a gap in the sequence.
    """
    a = store.add("A", "body")
    b = store.add("B", "body")
    assert (a.id, b.id) == (1, 2)

    store.delete(b.id)
    c = store.add("C", "body")
    assert c.id == 3


def test_tags_are_lowercased_deduped_and_sorted(store):
    note = store.add("T", "body", tags=["MCP", "python", "mcp", "  Python  "])
    assert note.tags == ["mcp", "python"]


def test_blank_and_whitespace_tags_are_dropped(store):
    note = store.add("T", "body", tags=["", "   ", "real"])
    assert note.tags == ["real"]


def test_created_at_is_set_and_utc(store):
    note = store.add("T", "body")
    # isoformat with a UTC offset -- not a naive local timestamp, which would be
    # ambiguous the moment the store is read on another machine.
    assert note.created_at.endswith("+00:00")


# --- persistence -------------------------------------------------------------


def test_notes_survive_a_reload(tmp_path):
    path = tmp_path / "notes.json"
    first = NoteStore(path=path)
    first.add("Kept", "still here", tags=["x"])

    second = NoteStore(path=path)
    reloaded = second.all()
    assert [n.title for n in reloaded] == ["Kept"]
    assert reloaded[0].tags == ["x"]
    # The next id continues from what was on disk rather than restarting at 1.
    assert second.add("Next", "b").id == 2


def test_corrupt_file_does_not_stop_the_server_starting(tmp_path):
    """A truncated or hand-edited store must not crash startup.

    An MCP server is launched by the client, so an exception here surfaces as an
    opaque "server failed" with no clue what went wrong.
    """
    path = tmp_path / "notes.json"
    path.write_text("{ this is not json", encoding="utf-8")

    store = NoteStore(path=path)
    assert store.all() == []
    # And it is still usable, not wedged.
    assert store.add("Recovered", "body").id == 1


def test_missing_file_is_not_an_error(tmp_path):
    store = NoteStore(path=tmp_path / "does-not-exist.json")
    assert store.all() == []


def test_save_leaves_no_temp_file_behind(store):
    """The write goes via a .tmp then replaces, so neither should linger."""
    store.add("A", "body")
    leftovers = list(store.path.parent.glob("*.tmp"))
    assert leftovers == []
    assert store.path.exists()


def test_on_disk_shape_is_stable(store):
    """The file format is a documented surface -- notes.json is readable by hand."""
    store.add("A", "body", tags=["t"])
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    assert list(payload) == ["notes"]
    assert set(payload["notes"][0]) == {"id", "title", "body", "tags", "created_at"}


def test_in_place_mutation_needs_an_explicit_save(tmp_path):
    """The retag tool mutates Note objects directly, then calls save().

    This pins the contract that makes that safe: mutation alone does not
    persist, so a half-finished retag cannot leave the file inconsistent.
    """
    path = tmp_path / "notes.json"
    store = NoteStore(path=path)
    store.add("A", "body", tags=["old"])

    store.all()[0].tags = ["new"]
    assert NoteStore(path=path).all()[0].tags == ["old"]  # not yet written

    store.save()
    assert NoteStore(path=path).all()[0].tags == ["new"]


# --- queries -----------------------------------------------------------------


def test_search_matches_title_and_body_case_insensitively(store):
    store.add("MCP basics", "JSON-RPC with agreed nouns", tags=["mcp"])
    store.add("Groceries", "milk and eggs", tags=["home"])

    assert [n.title for n in store.search("mcp")] == ["MCP basics"]
    assert [n.title for n in store.search("JSON")] == ["MCP basics"]
    assert [n.title for n in store.search("EGGS")] == ["Groceries"]


def test_empty_query_returns_everything(store):
    store.add("A", "x")
    store.add("B", "y")
    assert len(store.search("")) == 2


def test_tag_filter_combines_with_the_query(store):
    store.add("Alpha", "shared word", tags=["mcp"])
    store.add("Beta", "shared word", tags=["home"])

    assert [n.title for n in store.search("shared", tag="mcp")] == ["Alpha"]
    assert [n.title for n in store.search("", tag="home")] == ["Beta"]
    assert store.search("shared", tag="nonexistent") == []


def test_tag_histogram_is_ordered_by_count_then_name(store):
    store.add("A", "x", tags=["mcp", "python"])
    store.add("B", "y", tags=["mcp"])
    store.add("C", "z", tags=["mcp", "alpha"])

    # mcp first (3), then the two singletons alphabetically.
    assert list(store.tags()) == ["mcp", "alpha", "python"]
    assert store.tags()["mcp"] == 3


def test_delete_reports_whether_it_did_anything(store):
    store.add("A", "x")
    assert store.delete(1) is True
    assert store.delete(1) is False  # already gone
    assert store.delete(999) is False


def test_get_returns_none_rather_than_raising(store):
    assert store.get(999) is None


def test_all_is_sorted_by_id(store):
    for title in "ABCD":
        store.add(title, "x")
    store.delete(2)
    assert [n.id for n in store.all()] == [1, 3, 4]


# --- configuration -----------------------------------------------------------


def test_db_path_honours_the_env_var(monkeypatch, tmp_path):
    """An MCP server is launched by the client, so it cannot trust its cwd.

    NOTES_DB_PATH is the supported override, and CI relies on it.
    """
    target = tmp_path / "elsewhere" / "notes.json"
    monkeypatch.setenv("NOTES_DB_PATH", str(target))
    assert _default_db_path() == target


def test_db_path_expands_a_tilde(monkeypatch):
    monkeypatch.setenv("NOTES_DB_PATH", "~/mcp-notes.json")
    assert "~" not in str(_default_db_path())


def test_db_path_falls_back_to_the_project_root(monkeypatch):
    monkeypatch.delenv("NOTES_DB_PATH", raising=False)
    assert _default_db_path().name == "notes.json"


def test_note_to_dict_roundtrips(store):
    """`Note(**item)` on load has to accept exactly what to_dict() emits."""
    original = store.add("A", "body", tags=["t"])
    assert Note(**original.to_dict()) == original
