"""Starlette app serving the MCP protocol dashboard.

Thin by design: every route is a small adapter over `Hub`. The interesting
code is in hub.py.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from sse_starlette.sse import EventSourceResponse
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route
from starlette.staticfiles import StaticFiles

from mcp_lab_ui import pipeline
from mcp_lab_ui.hub import Hub
from mcp_lab_ui.lessons import catalogue, run_lesson

STATIC = Path(__file__).parent / "static"
hub = Hub()


@asynccontextmanager
async def lifespan(app: Starlette):
    await hub.start()
    try:
        yield
    finally:
        await hub.stop()


async def index(request: Request) -> FileResponse:
    """The learning view — what you land on."""
    return FileResponse(STATIC / "learn.html")


async def wire(request: Request) -> FileResponse:
    """The raw protocol dashboard, for once you know what you're looking at."""
    return FileResponse(STATIC / "index.html")


async def lessons_list(request: Request) -> JSONResponse:
    return JSONResponse(catalogue(hub))


async def lesson_run(request: Request) -> JSONResponse:
    try:
        return JSONResponse(await run_lesson(hub, request.path_params["lesson_id"]))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


async def pipeline_page(request: Request) -> FileResponse:
    """What CI/CD runs, and where Claude sits in it."""
    return FileResponse(STATIC / "pipeline.html")


async def pipeline_catalogue(request: Request) -> JSONResponse:
    # Parsed from .github/workflows/ on every request, so the page cannot
    # describe a pipeline that no longer exists.
    return JSONResponse(pipeline.catalogue())


async def pipeline_run(request: Request) -> JSONResponse:
    """Run one job's local equivalent.

    In a thread: it shells out to pytest or Docker and would otherwise block
    the event loop, freezing the live frame stream for everyone.
    """
    try:
        return JSONResponse(
            await run_in_threadpool(pipeline.run_check, request.path_params["check_id"])
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


async def servers(request: Request) -> JSONResponse:
    return JSONResponse(hub.status)


async def frames(request: Request) -> JSONResponse:
    return JSONResponse(list(hub.frames))


async def stream(request: Request) -> EventSourceResponse:
    """Live frame feed. One SSE event per JSON-RPC frame."""
    queue = hub.subscribe()

    async def gen():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield {"event": "ping", "data": "{}"}
                    continue
                yield {"event": "frame", "data": json.dumps(frame)}
        finally:
            hub.unsubscribe(queue)

    return EventSourceResponse(gen())


def _error(exc: Exception) -> JSONResponse:
    return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)


async def call_tool(request: Request) -> JSONResponse:
    body = await request.json()
    try:
        return JSONResponse(
            await hub.call_tool(body["server"], body["tool"], body.get("args") or {})
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


async def read_resource(request: Request) -> JSONResponse:
    body = await request.json()
    try:
        return JSONResponse(await hub.read_resource(body["server"], body["uri"]))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


async def get_prompt(request: Request) -> JSONResponse:
    body = await request.json()
    try:
        return JSONResponse(
            await hub.get_prompt(body["server"], body["name"], body.get("args") or {})
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


app = Starlette(
    lifespan=lifespan,
    routes=[
        Route("/", index),
        Route("/wire", wire),
        Route("/pipeline", pipeline_page),
        Route("/api/lessons", lessons_list),
        Route("/api/lesson/{lesson_id}", lesson_run, methods=["POST"]),
        Route("/api/pipeline", pipeline_catalogue),
        Route("/api/pipeline/run/{check_id}", pipeline_run, methods=["POST"]),
        Route("/api/servers", servers),
        Route("/api/frames", frames),
        Route("/api/stream", stream),
        Route("/api/call", call_tool, methods=["POST"]),
        Route("/api/resource", read_resource, methods=["POST"]),
        Route("/api/prompt", get_prompt, methods=["POST"]),
    ],
)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def main() -> None:
    """Start the dashboard and open it in the default browser.

    This is an ordinary local web app -- any browser can open it. It has no
    connection to Claude, to a Claude account, or to the Chrome extension.
    """
    parser = argparse.ArgumentParser(description="MCP Lab protocol dashboard")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--no-open", action="store_true", help="don't launch a browser"
    )
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"

    if not args.no_open:
        # Open slightly after uvicorn binds. A browser that arrives a beat
        # early just shows a connection error and needs a manual refresh.
        def _open() -> None:
            time.sleep(1.5)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    print(f"\n  MCP Lab dashboard  ->  {url}")
    print("  Servers connect in the background; the page fills in as they do.")
    print("  Ctrl-C to stop.\n")

    # Bound to localhost on purpose: the dashboard can invoke every tool on
    # every connected server, including the Docker write tools, and it has no
    # authentication. Do not move this to 0.0.0.0.
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    except OSError as exc:
        # errno 98 on Linux, 10048 on Windows. Uvicorn's own message is a
        # WinError traceback that buries the one thing you need to know: an
        # older copy is still running.
        if exc.errno not in (48, 98, 10048):
            raise
        print(f"\n  Port {args.port} is already in use — a dashboard is probably still running.")
        print(f"  Open http://127.0.0.1:{args.port} to use it, or free the port:\n")
        print(
            "    Stop-Process -Id (Get-NetTCPConnection -LocalPort "
            f"{args.port} -State Listen).OwningProcess -Force\n"
        )
        print(f"  Or start this one somewhere else:  uv run mcp-lab-ui --port {args.port + 1}\n")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
