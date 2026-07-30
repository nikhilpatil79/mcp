"""Route-level tests for the dashboard, plus the lesson runner's own logic.

The app's real `lifespan` connects to every server in `.mcp.json`, which means
four subprocesses and, for two of them, a network fetch from PyPI. So these
tests rebuild a Starlette app from the same route table **without** the
lifespan, and point the module-level `hub` at a fake. That keeps them fast and
hermetic while still exercising the actual handlers, serialisation and status
codes.

The live-stack equivalent is `scripts/check_dashboard.py`, run nightly by
e2e.yml.
"""

from __future__ import annotations

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from mcp_lab_ui import app as app_module
from mcp_lab_ui import lessons as lessons_module
from mcp_lab_ui.lessons import LESSONS, _outcome, catalogue, run_lesson


class FakeHub:
    """Stands in for Hub: same surface, no subprocesses.

    Records what it was asked to do so the tests can assert the routes pass
    arguments through rather than quietly dropping them.
    """

    def __init__(self, *, ready: bool = True) -> None:
        state = "ready" if ready else "failed"
        self.status = {
            "notes": {
                "state": state,
                "detail": "notes v1.0",
                "counts": {"tools": 4, "resources": 2, "prompts": 2},
            },
            "postgres": {"state": state, "detail": "", "counts": {}},
        }
        self.frames = [
            {
                "seq": 1,
                "ts": 0.0,
                "server": "notes",
                "direction": "out",
                "method": "tools/list",
                "id": 1,
                "payload": {"method": "tools/list", "jsonrpc": "2.0", "id": 1},
            }
        ]
        self.seq = 1
        self.calls: list[tuple] = []

    def frames_since(self, seq, server):
        return [f for f in self.frames if f["seq"] > seq and f["server"] == server]

    async def list_tools(self, server):
        self.calls.append(("list_tools", server))
        return [{"name": "add_note", "description": "Save a new note."}]

    async def call_tool(self, server, tool, args):
        self.calls.append(("call_tool", server, tool, args))
        if tool == "explode":
            raise RuntimeError("tool blew up")
        return {"isError": False, "text": "Saved note #1", "structured": {"id": 1}}

    async def read_resource(self, server, uri):
        self.calls.append(("read_resource", server, uri))
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": "{}"}]}

    async def get_prompt(self, server, name, args):
        self.calls.append(("get_prompt", server, name, args))
        return {"description": "d", "messages": [{"role": "user", "text": "hello"}]}


@pytest.fixture
def client(monkeypatch):
    fake = FakeHub()
    monkeypatch.setattr(app_module, "hub", fake)
    # Same routes, no lifespan -- so nothing is spawned.
    bare = Starlette(routes=app_module.app.routes)
    with TestClient(bare) as test_client:
        test_client.fake = fake
        yield test_client


# --- pages -------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/wire", "/pipeline"])
def test_pages_render(client, path):
    resp = client.get(path)
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert len(resp.text) > 500  # a real page, not an error stub


def test_the_landing_page_is_the_learning_view(client):
    """`/` is the guided view; the raw frame log lives at `/wire`.

    Landing someone on a JSON-RPC log teaches them nothing yet.
    """
    assert "lesson" in client.get("/").text.lower()


def test_static_files_are_mounted(client):
    assert client.get("/static/learn.html").status_code == 200


# --- server status -----------------------------------------------------------


def test_servers_route_reports_status(client):
    body = client.get("/api/servers").json()
    assert body["notes"]["state"] == "ready"
    assert body["notes"]["counts"]["tools"] == 4


def test_frames_route_returns_the_log(client):
    body = client.get("/api/frames").json()
    assert isinstance(body, list)
    assert body[0]["method"] == "tools/list"


# --- lesson catalogue --------------------------------------------------------


def test_lessons_route_lists_every_lesson(client):
    body = client.get("/api/lessons").json()
    assert len(body) == len(LESSONS)
    assert all({"id", "title", "summary", "ready", "steps"} <= set(item) for item in body)


def test_lessons_are_marked_ready_when_their_server_is(client):
    notes_lessons = [item for item in client.get("/api/lessons").json() if item["server"] == "notes"]
    assert notes_lessons
    assert all(item["ready"] for item in notes_lessons)
    assert all(item["blocked"] is None for item in notes_lessons)


def test_lessons_are_blocked_with_a_reason_when_the_server_is_not_ready():
    """The UI greys these out, so the reason has to name the server."""
    for item in catalogue(FakeHub(ready=False)):
        assert item["ready"] is False
        assert item["server"] in item["blocked"]


def test_every_lesson_id_is_unique():
    ids = [lesson["id"] for lesson in LESSONS]
    assert len(ids) == len(set(ids))


def test_every_lesson_step_has_narration():
    """The narration is the product; a step without it is a broken lesson."""
    for lesson in LESSONS:
        assert lesson["steps"], f"{lesson['id']} has no steps"
        for step in lesson["steps"]:
            assert step["title"], f"{lesson['id']} step missing title"
            assert step["explain"], f"{lesson['id']} step missing explain"


# --- running a lesson --------------------------------------------------------


def test_running_a_lesson_returns_narrated_steps(client):
    resp = client.post("/api/lesson/what-is-a-tool")
    assert resp.status_code == 200

    body = resp.json()
    assert body["id"] == "what-is-a-tool"
    assert len(body["steps"]) == 3
    first = body["steps"][0]
    assert first["explain"]
    assert first["failed"] is None
    assert "frames" in first  # the wire traffic that step produced


def test_an_unknown_lesson_is_a_400_not_a_500(client):
    resp = client.post("/api/lesson/no-such-lesson")
    assert resp.status_code == 400
    assert "no lesson" in resp.json()["error"]


async def test_a_lesson_whose_server_is_down_explains_why():
    with pytest.raises(RuntimeError, match="isn't running"):
        await run_lesson(FakeHub(ready=False), "what-is-a-tool")


async def test_a_failing_step_is_captured_not_raised(monkeypatch):
    """One broken step must not abort the whole lesson.

    The narration for the remaining steps is still worth showing.
    """
    fake = FakeHub()
    lesson = {
        "id": "synthetic",
        "title": "T",
        "summary": "S",
        "server": "notes",
        "steps": [
            {"op": "call_tool", "tool": "explode", "title": "boom", "explain": "e"},
            {"op": "call_tool", "tool": "add_note", "title": "fine", "explain": "e"},
        ],
    }
    monkeypatch.setitem(lessons_module.BY_ID, "synthetic", lesson)

    result = await run_lesson(fake, "synthetic")
    assert "tool blew up" in result["steps"][0]["failed"]
    assert result["steps"][1]["failed"] is None  # it carried on


async def test_an_unknown_op_is_rejected():
    fake = FakeHub()
    with pytest.raises(ValueError, match="unknown op"):
        await lessons_module._run_step(fake, "notes", {"op": "telepathy"})


# --- the refusal-reporting distinction --------------------------------------
#
# Lesson 4's genuinely useful observation: servers do not agree on how to report
# a refusal, and flattening the two cases would teach the wrong thing.


def test_a_raised_tool_error_is_classified_as_the_protocol_flag():
    """FastMCP sets isError when a tool raises -- the notes server's behaviour."""
    assert _outcome({"kind": "tool_result", "isError": True, "text": "No note with ID 999"}) == (
        "error_flag"
    )


def test_an_error_written_into_the_text_is_classified_separately():
    """postgres-mcp returns a normal result with the refusal in the text."""
    assert _outcome({"kind": "tool_result", "isError": False, "text": "Error: read-only"}) == (
        "error_text"
    )


def test_the_postgres_validation_phrasing_is_recognised():
    result = {"kind": "tool_result", "isError": False, "text": "Error validating query: no writes"}
    assert _outcome(result) == "error_text"


def test_a_successful_call_is_ok():
    assert _outcome({"kind": "tool_result", "isError": False, "text": "Saved note #1"}) == "ok"


def test_non_tool_results_are_ok_by_definition():
    assert _outcome({"kind": "tools", "tools": []}) == "ok"
    assert _outcome({"kind": "resource"}) == "ok"


# --- the inspector routes ----------------------------------------------------


def test_call_route_passes_arguments_through(client):
    resp = client.post(
        "/api/call",
        json={"server": "notes", "tool": "add_note", "args": {"title": "T", "body": "B"}},
    )
    assert resp.status_code == 200
    assert resp.json()["text"] == "Saved note #1"
    assert ("call_tool", "notes", "add_note", {"title": "T", "body": "B"}) in client.fake.calls


def test_call_route_defaults_missing_args_to_empty(client):
    resp = client.post("/api/call", json={"server": "notes", "tool": "add_note"})
    assert resp.status_code == 200
    assert ("call_tool", "notes", "add_note", {}) in client.fake.calls


def test_call_route_reports_a_tool_failure_as_400(client):
    resp = client.post("/api/call", json={"server": "notes", "tool": "explode"})
    assert resp.status_code == 400
    assert "tool blew up" in resp.json()["error"]


def test_call_route_rejects_a_body_missing_required_keys(client):
    """A KeyError must surface as a 400, not an unhandled 500."""
    resp = client.post("/api/call", json={"server": "notes"})
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_resource_route(client):
    resp = client.post("/api/resource", json={"server": "notes", "uri": "notes://stats"})
    assert resp.status_code == 200
    assert resp.json()["contents"][0]["uri"] == "notes://stats"


def test_prompt_route_passes_arguments_through(client):
    resp = client.post(
        "/api/prompt",
        json={"server": "notes", "name": "summarise_tag", "args": {"tag": "mcp"}},
    )
    assert resp.status_code == 200
    assert resp.json()["messages"][0]["role"] == "user"
    assert ("get_prompt", "notes", "summarise_tag", {"tag": "mcp"}) in client.fake.calls


def test_error_responses_name_the_exception_type(client):
    """`RuntimeError: ...` is a far better bug report than a bare message."""
    body = client.post("/api/call", json={"server": "notes", "tool": "explode"}).json()
    assert body["error"].startswith("RuntimeError:")


# --- the pipeline API --------------------------------------------------------


def test_pipeline_route_returns_the_catalogue(client):
    body = client.get("/api/pipeline").json()
    assert {"workflows", "ideas", "python"} == set(body)
    assert body["workflows"]


def test_pipeline_run_rejects_an_unknown_check(client):
    resp = client.post("/api/pipeline/run/not-a-check")
    assert resp.status_code == 400
    assert "no check" in resp.json()["error"]


# --- the security property that matters -------------------------------------


def test_the_dashboard_binds_to_loopback_only(monkeypatch):
    """Asserted because it is the only thing making the lack of authentication
    acceptable -- the dashboard can invoke every tool on every connected server,
    including the Docker write tools. See SECURITY.md.

    Checks the host actually passed to uvicorn rather than grepping the source,
    which would trip over the comment warning against 0.0.0.0.
    """
    seen = {}

    def fake_run(_app, **kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(app_module.uvicorn, "run", fake_run)
    monkeypatch.setattr("sys.argv", ["mcp-lab-ui", "--no-open"])

    app_module.main()

    assert seen["host"] == "127.0.0.1"


def test_the_port_flag_is_honoured(monkeypatch):
    seen = {}
    monkeypatch.setattr(app_module.uvicorn, "run", lambda _app, **kw: seen.update(kw))
    monkeypatch.setattr("sys.argv", ["mcp-lab-ui", "--no-open", "--port", "9111"])

    app_module.main()

    assert seen["port"] == 9111
    assert seen["host"] == "127.0.0.1"  # still loopback on a custom port


def test_a_busy_port_exits_with_advice_not_a_traceback(monkeypatch, capsys):
    """Uvicorn's own error is a WinError traceback that buries the one useful
    fact: an older dashboard is still running."""

    def fake_run(_app, **_kwargs):
        raise OSError(10048, "address in use")

    monkeypatch.setattr(app_module.uvicorn, "run", fake_run)
    monkeypatch.setattr("sys.argv", ["mcp-lab-ui", "--no-open"])

    with pytest.raises(SystemExit) as exc:
        app_module.main()

    assert exc.value.code == 1
    assert "already in use" in capsys.readouterr().out


def test_an_unrelated_oserror_is_not_swallowed(monkeypatch):
    """Only the address-in-use errnos get the friendly treatment."""

    def fake_run(_app, **_kwargs):
        raise OSError(13, "permission denied")

    monkeypatch.setattr(app_module.uvicorn, "run", fake_run)
    monkeypatch.setattr("sys.argv", ["mcp-lab-ui", "--no-open"])

    with pytest.raises(OSError, match="permission denied"):
        app_module.main()
