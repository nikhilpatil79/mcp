"""Tests for the connection hub -- config expansion, the frame log, and the tap.

None of these spawn a subprocess or touch the network. The parts of `hub.py`
worth pinning down are the pure ones: how `${VAR}` is resolved, how a frame gets
labelled, and whether `_tap` really passes messages through both ways while
recording them. Anything needing four live servers belongs in
`scripts/check_dashboard.py`, which the nightly e2e workflow runs.
"""

from __future__ import annotations

import asyncio
import json

import anyio
import pytest
from mcp.shared.message import SessionMessage
from mcp.types import ErrorData, JSONRPCError, JSONRPCMessage, JSONRPCRequest, JSONRPCResponse

from mcp_lab_ui import hub as hub_module
from mcp_lab_ui.hub import Hub, _expand, load_env, missing_vars


def request(method: str, msg_id: int = 1, **params) -> SessionMessage:
    return SessionMessage(
        message=JSONRPCMessage(
            JSONRPCRequest(jsonrpc="2.0", id=msg_id, method=method, params=params or None)
        )
    )


def response(msg_id: int = 1, **result) -> SessionMessage:
    return SessionMessage(
        message=JSONRPCMessage(JSONRPCResponse(jsonrpc="2.0", id=msg_id, result=result))
    )


def error(msg_id: int = 1, code: int = -32601, message: str = "nope") -> SessionMessage:
    return SessionMessage(
        message=JSONRPCMessage(
            JSONRPCError(jsonrpc="2.0", id=msg_id, error=ErrorData(code=code, message=message))
        )
    )


@pytest.fixture
def hub(monkeypatch, tmp_path):
    """A Hub built from a throwaway .mcp.json rather than the real one."""
    cfg = tmp_path / ".mcp.json"
    cfg.write_text(
        json.dumps({"mcpServers": {"alpha": {"command": "echo", "args": ["hi"]}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(hub_module, "CFG", cfg)
    monkeypatch.setattr(hub_module, "ENV_FILE", tmp_path / ".env")
    return Hub()


# --- variable expansion ------------------------------------------------------


def test_expand_substitutes_a_set_variable():
    assert _expand("hello ${NAME}", {"NAME": "world"}) == "hello world"


def test_expand_uses_the_default_when_unset():
    assert _expand("${MISSING:-fallback}", {}) == "fallback"


def test_expand_prefers_the_real_value_over_the_default():
    assert _expand("${NAME:-fallback}", {"NAME": "real"}) == "real"


def test_expand_of_an_unset_variable_with_no_default_is_empty():
    """The behaviour that made the old bug invisible -- see missing_vars."""
    assert _expand("postgresql://u:${GONE}@host", {}) == "postgresql://u:@host"


def test_expand_handles_several_variables_in_one_string():
    out = _expand("${A}/${B}/${C:-three}", {"A": "one", "B": "two"})
    assert out == "one/two/three"


# --- the bug fix: unset variables interpolated into args ---------------------


def test_missing_vars_finds_a_bare_reference():
    assert missing_vars(["${MCP_RO_PASSWORD}"], {}) == ["MCP_RO_PASSWORD"]


def test_missing_vars_ignores_a_reference_with_a_default():
    assert missing_vars(["${MCP_LAB_ROOT:-.}"], {}) == []


def test_missing_vars_ignores_a_reference_that_is_set():
    assert missing_vars(["${TOKEN}"], {"TOKEN": "abc"}) == []


def test_missing_vars_treats_an_empty_value_as_unset():
    """An exported-but-empty variable is the same problem as an absent one."""
    assert missing_vars(["${TOKEN}"], {"TOKEN": ""}) == ["TOKEN"]


def test_missing_vars_finds_one_embedded_in_a_uri():
    """The regression this exists for.

    .mcp.json interpolates the password into the postgres connection string
    rather than passing it via an env block, so the old check -- which only
    looked at `env` -- never saw it.
    """
    uri = "postgresql://mcp_ro:${MCP_RO_PASSWORD}@127.0.0.1:5432/mcplab"
    assert missing_vars([uri], {}) == ["MCP_RO_PASSWORD"]


def test_missing_vars_deduplicates_and_sorts():
    values = ["${B}", "${A}", "${B}"]
    assert missing_vars(values, {}) == ["A", "B"]


def test_missing_vars_returns_empty_for_plain_strings():
    assert missing_vars(["--read-only", "stdio"], {}) == []


# --- .env loading ------------------------------------------------------------


def test_load_env_reads_the_dotenv_file(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("FOO=bar\nBAZ=qux\n", encoding="utf-8")
    monkeypatch.setattr(hub_module, "ENV_FILE", env_file)

    env = load_env()
    assert env["FOO"] == "bar"
    assert env["BAZ"] == "qux"


def test_load_env_lets_the_process_environment_win(monkeypatch, tmp_path):
    """setdefault, not overwrite. An explicit export must beat the file."""
    env_file = tmp_path / ".env"
    env_file.write_text("SHARED=from-file\n", encoding="utf-8")
    monkeypatch.setattr(hub_module, "ENV_FILE", env_file)
    monkeypatch.setenv("SHARED", "from-process")

    assert load_env()["SHARED"] == "from-process"


def test_load_env_skips_comments_and_blank_lines(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# a comment\n\nREAL=yes\n   \n", encoding="utf-8")
    monkeypatch.setattr(hub_module, "ENV_FILE", env_file)

    env = load_env()
    assert env["REAL"] == "yes"
    assert not any(k.startswith("#") for k in env)


def test_load_env_keeps_equals_signs_in_the_value(monkeypatch, tmp_path):
    """A base64 password can contain '='. Splitting on the first one only."""
    env_file = tmp_path / ".env"
    env_file.write_text("TOKEN=abc==def\n", encoding="utf-8")
    monkeypatch.setattr(hub_module, "ENV_FILE", env_file)

    assert load_env()["TOKEN"] == "abc==def"


def test_load_env_survives_a_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(hub_module, "ENV_FILE", tmp_path / "nope.env")
    assert isinstance(load_env(), dict)


# --- the frame log -----------------------------------------------------------


def test_record_labels_a_request_by_its_method(hub):
    hub.record("alpha", "out", {"method": "tools/call", "id": 3})
    frame = hub.frames[-1]
    assert frame["method"] == "tools/call"
    assert frame["direction"] == "out"
    assert frame["id"] == 3


def test_record_labels_a_response_as_result(hub):
    """A response carries no method, so it is labelled by what it answers."""
    hub.record("alpha", "in", {"result": {"tools": []}, "id": 3})
    assert hub.frames[-1]["method"] == "result"


def test_record_labels_an_error_as_error(hub):
    hub.record("alpha", "in", {"error": {"code": -1, "message": "x"}, "id": 3})
    assert hub.frames[-1]["method"] == "error"


def test_record_labels_an_unrecognisable_frame(hub):
    hub.record("alpha", "in", {"id": 3})
    assert hub.frames[-1]["method"] == "?"


def test_sequence_numbers_increase_monotonically(hub):
    for i in range(5):
        hub.record("alpha", "out", {"method": f"m{i}"})
    assert [f["seq"] for f in hub.frames] == [1, 2, 3, 4, 5]
    assert hub.seq == 5


def test_frame_log_is_bounded(hub, monkeypatch):
    """The deque has a maxlen so a long session cannot exhaust memory."""
    assert hub.frames.maxlen == hub_module.MAX_FRAMES
    for i in range(hub_module.MAX_FRAMES + 50):
        hub.record("alpha", "out", {"method": "m", "id": i})
    assert len(hub.frames) == hub_module.MAX_FRAMES
    # The oldest were dropped, not the newest.
    assert hub.frames[-1]["payload"]["id"] == hub_module.MAX_FRAMES + 49


def test_frames_since_filters_by_sequence_and_server(hub):
    hub.record("alpha", "out", {"method": "first"})
    mark = hub.seq
    hub.record("alpha", "out", {"method": "second"})
    hub.record("beta", "out", {"method": "other-server"})

    got = hub.frames_since(mark, "alpha")
    assert [f["method"] for f in got] == ["second"]


# --- subscribers -------------------------------------------------------------


def test_a_subscriber_receives_frames(hub):
    queue = hub.subscribe()
    hub.record("alpha", "out", {"method": "tools/list"})
    assert queue.get_nowait()["method"] == "tools/list"


def test_unsubscribe_stops_delivery(hub):
    queue = hub.subscribe()
    hub.unsubscribe(queue)
    hub.record("alpha", "out", {"method": "tools/list"})
    assert queue.empty()


def test_a_full_subscriber_queue_does_not_break_recording(hub):
    """A browser that stopped reading must not stall the protocol.

    The frames still land in the log; only that one slow subscriber misses them.
    """
    queue = hub.subscribe()
    for i in range(queue.maxsize + 10):
        hub.record("alpha", "out", {"method": "m", "id": i})

    assert queue.full()
    assert len(hub.frames) == queue.maxsize + 10


def test_unsubscribing_twice_is_harmless(hub):
    queue = hub.subscribe()
    hub.unsubscribe(queue)
    hub.unsubscribe(queue)  # discard, not remove


# --- the tap ----------------------------------------------------------------


async def test_tap_passes_messages_through_and_records_them(hub):
    """The interesting part of hub.py: a pump in both directions that logs.

    Verifies the tap is transparent -- what the server sends arrives at the
    client unchanged, and what the client sends reaches the server -- while
    both directions land in the frame log.
    """
    sr_send, sr_recv = anyio.create_memory_object_stream[SessionMessage | Exception](8)
    sw_send, sw_recv = anyio.create_memory_object_stream[SessionMessage](8)

    async with hub._tap("alpha", sr_recv, sw_send) as (client_read, client_write):
        # server -> client
        await sr_send.send(response(msg_id=1, tools=[]))
        received = await client_read.receive()
        assert received.message.root.id == 1

        # client -> server
        await client_write.send(request("tools/call", msg_id=2, name="search_notes"))
        forwarded = await sw_recv.receive()
        assert forwarded.message.root.method == "tools/call"

    directions = [(f["direction"], f["method"]) for f in hub.frames]
    assert ("in", "result") in directions
    assert ("out", "tools/call") in directions


async def test_tap_records_the_real_frame_contents(hub):
    """Not a reconstruction -- the logged payload is the serialised message."""
    sr_send, sr_recv = anyio.create_memory_object_stream[SessionMessage | Exception](8)
    sw_send, sw_recv = anyio.create_memory_object_stream[SessionMessage](8)

    async with hub._tap("alpha", sr_recv, sw_send) as (_, client_write):
        await client_write.send(request("tools/call", msg_id=7, name="search_notes"))
        await sw_recv.receive()

    frame = next(f for f in hub.frames if f["direction"] == "out")
    assert frame["payload"] == {
        "method": "tools/call",
        "params": {"name": "search_notes"},
        "jsonrpc": "2.0",
        "id": 7,
    }


async def test_tap_records_an_exception_from_the_read_stream(hub):
    """stdio_client can yield an Exception instead of a message.

    It has to be logged as an error frame rather than crashing the pump.
    """
    sr_send, sr_recv = anyio.create_memory_object_stream[SessionMessage | Exception](8)
    sw_send, _sw_recv = anyio.create_memory_object_stream[SessionMessage](8)

    async with hub._tap("alpha", sr_recv, sw_send) as (client_read, _):
        await sr_send.send(ValueError("malformed frame"))
        passed_on = await client_read.receive()
        assert isinstance(passed_on, Exception)

    assert hub.frames[-1]["method"] == "error"
    assert "malformed frame" in hub.frames[-1]["payload"]["error"]["message"]


async def test_tap_records_an_error_response(hub):
    sr_send, sr_recv = anyio.create_memory_object_stream[SessionMessage | Exception](8)
    sw_send, _ = anyio.create_memory_object_stream[SessionMessage](8)

    async with hub._tap("alpha", sr_recv, sw_send) as (client_read, _):
        await sr_send.send(error(msg_id=4, code=-32601, message="method not found"))
        await client_read.receive()

    frame = hub.frames[-1]
    assert frame["method"] == "error"
    assert frame["payload"]["error"]["code"] == -32601


# --- the skip path (the other half of the bug fix) ---------------------------


async def test_a_server_needing_an_unset_var_is_skipped_not_failed(hub):
    """Reported as `skipped` with the variable named, not `failed` with a
    connection error. This is what the missing_vars fix buys."""
    hub.env = {}
    entry = {
        "command": "uvx",
        "args": ["postgresql://mcp_ro:${MCP_RO_PASSWORD}@127.0.0.1:5432/mcplab"],
    }
    hub.status["pg"] = {"state": "connecting", "detail": "", "counts": {}}

    await hub._run_server("pg", entry)

    assert hub.status["pg"]["state"] == "skipped"
    assert "MCP_RO_PASSWORD" in hub.status["pg"]["detail"]


async def test_an_unset_env_block_variable_is_also_skipped(hub):
    hub.env = {}
    entry = {
        "command": "docker",
        "args": ["run", "ghcr.io/github/github-mcp-server"],
        "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_PERSONAL_ACCESS_TOKEN}"},
    }
    hub.status["gh"] = {"state": "connecting", "detail": "", "counts": {}}

    await hub._run_server("gh", entry)

    assert hub.status["gh"]["state"] == "skipped"
    assert "GITHUB_PERSONAL_ACCESS_TOKEN" in hub.status["gh"]["detail"]


# --- operations against a server that is not connected ----------------------


@pytest.mark.parametrize(
    ("call", "args"),
    [
        ("call_tool", ("nope", "some_tool", {})),
        ("read_resource", ("nope", "notes://stats")),
        ("get_prompt", ("nope", "some_prompt", {})),
        ("list_tools", ("nope",)),
    ],
)
async def test_operations_on_a_disconnected_server_raise_clearly(hub, call, args):
    """The message names the server, so the UI can say which one is down."""
    with pytest.raises(RuntimeError, match="nope"):
        await getattr(hub, call)(*args)


async def test_stop_is_safe_with_no_tasks_running(hub):
    await hub.stop()  # must not raise


def test_initial_status_is_connecting_for_every_configured_server(hub):
    assert hub.status == {"alpha": {"state": "connecting", "detail": "", "counts": {}}}


# --- the real .mcp.json ------------------------------------------------------


def test_the_committed_mcp_json_is_valid_and_portable():
    """Guards the sanitisation: no absolute paths back in the committed config.

    An absolute path here leaks a username into a public repository and breaks
    on every other machine.
    """
    config = json.loads(hub_module.CFG.read_text(encoding="utf-8"))
    servers = config["mcpServers"]
    assert set(servers) == {"notes", "postgres", "github", "docker"}

    blob = json.dumps(servers)
    assert "C:\\\\Users" not in blob and "C:\\Users" not in blob
    assert "/home/" not in blob and "/Users/" not in blob


def test_the_notes_server_resolves_without_any_environment():
    """It must start on a fresh clone with nothing exported."""
    config = json.loads(hub_module.CFG.read_text(encoding="utf-8"))
    notes = config["mcpServers"]["notes"]
    assert missing_vars([*notes.get("args", []), *(notes.get("env") or {}).values()], {}) == []


def test_the_read_only_flags_are_still_present():
    """A boundary documented in SECURITY.md, asserted here so removing it is loud."""
    config = json.loads(hub_module.CFG.read_text(encoding="utf-8"))
    assert "--access-mode=restricted" in config["mcpServers"]["postgres"]["args"]
    assert "--read-only" in config["mcpServers"]["github"]["args"]


def test_asyncio_queue_maxsize_matches_what_the_test_assumed(hub):
    """Sanity check on the subscriber backpressure test above."""
    queue = hub.subscribe()
    assert isinstance(queue, asyncio.Queue)
    assert queue.maxsize > 0
