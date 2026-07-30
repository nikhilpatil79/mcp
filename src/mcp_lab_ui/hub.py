"""Connection hub: owns one live MCP session per server, and taps the wire.

THE INTERESTING PART IS `_tap`.

`stdio_client` hands back two memory streams carrying `SessionMessage` objects.
Rather than wrap them, we insert our own pair of streams and pump messages
across, logging each one as it passes:

    server  --(sr)-->  [pump in ]  --(cr)-->  ClientSession
    server  <--(sw)--  [pump out]  <--(cw)--  ClientSession

Each `SessionMessage.message` is a `JSONRPCMessage` -- the literal JSON-RPC
frame. So the dashboard isn't showing a reconstruction or a summary of what the
protocol *would* look like; it's showing the actual bytes-on-the-wire content,
captured in transit.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.message import SessionMessage

ROOT = Path(__file__).resolve().parents[2]
CFG = ROOT / ".mcp.json"
ENV_FILE = ROOT / ".env"

VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
MAX_FRAMES = 500


def load_env() -> dict[str, str]:
    """Process env, with .env filling any gaps (see docs/SERVERS.md on why)."""
    env = dict(os.environ)
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                env.setdefault(key.strip(), value.strip())
    return env


def _expand(value: str, env: dict[str, str]) -> str:
    return VAR.sub(lambda m: env.get(m.group(1), m.group(2) or ""), value)


def missing_vars(values: list[str], env: dict[str, str]) -> list[str]:
    """Names referenced in `values` that have no value and no default.

    Checked *before* expansion, and this is the point: after expansion an unset
    variable is indistinguishable from a deliberate empty string. `postgres` in
    .mcp.json interpolates ${MCP_RO_PASSWORD} into its connection URI, so an
    unset password silently becomes `postgresql://mcp_ro:@127.0.0.1/...` and the
    server fails with an authentication error that says nothing about the real
    cause. Reporting the variable name instead is the difference between a
    two-minute fix and an afternoon.

    A `${VAR:-default}` reference is never missing -- that is what the default
    is for.
    """
    missing = []
    for value in values:
        for match in VAR.finditer(value):
            name, default = match.group(1), match.group(2)
            if default is None and not env.get(name) and name not in missing:
                missing.append(name)
    return sorted(missing)


class Hub:
    def __init__(self) -> None:
        self.env = load_env()
        self.servers: dict[str, dict] = json.loads(CFG.read_text(encoding="utf-8"))["mcpServers"]
        self.sessions: dict[str, ClientSession] = {}
        self.status: dict[str, dict[str, Any]] = {
            name: {"state": "connecting", "detail": "", "counts": {}} for name in self.servers
        }
        self.frames: deque[dict] = deque(maxlen=MAX_FRAMES)
        self._subscribers: set[asyncio.Queue] = set()
        self._seq = 0
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task] = []

    # ---- frame log ----------------------------------------------------

    def record(self, server: str, direction: str, payload: dict) -> None:
        """Add one frame to the log and fan it out to connected browsers."""
        self._seq += 1
        method = payload.get("method")
        if method is None:
            # A response carries no method; label it by what it answers.
            method = "result" if "result" in payload else "error" if "error" in payload else "?"
        frame = {
            "seq": self._seq,
            "ts": time.time(),
            "server": server,
            "direction": direction,  # "out" = client->server, "in" = server->client
            "method": method,
            "id": payload.get("id"),
            "payload": payload,
        }
        self.frames.append(frame)
        for q in list(self._subscribers):
            try:
                q.put_nowait(frame)
            except asyncio.QueueFull:
                pass  # a slow browser must not stall the protocol

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    # ---- the tap ------------------------------------------------------

    @asynccontextmanager
    async def _tap(self, name: str, server_read, server_write):
        """Sit between stdio_client and ClientSession, logging every frame."""
        cr_send, cr_recv = anyio.create_memory_object_stream[SessionMessage | Exception](64)
        cw_send, cw_recv = anyio.create_memory_object_stream[SessionMessage](64)

        def dump(msg: SessionMessage) -> dict:
            return json.loads(msg.message.model_dump_json(by_alias=True, exclude_none=True))

        async def pump_in() -> None:
            async for msg in server_read:
                if isinstance(msg, Exception):
                    self.record(name, "in", {"error": {"message": str(msg)}})
                else:
                    self.record(name, "in", dump(msg))
                await cr_send.send(msg)

        async def pump_out() -> None:
            async for msg in cw_recv:
                self.record(name, "out", dump(msg))
                await server_write.send(msg)

        async with anyio.create_task_group() as tg:
            tg.start_soon(pump_in)
            tg.start_soon(pump_out)
            try:
                yield cr_recv, cw_send
            finally:
                tg.cancel_scope.cancel()

    # ---- lifecycle ----------------------------------------------------

    async def _run_server(self, name: str, entry: dict) -> None:
        raw_args = entry.get("args", [])
        raw_env = entry.get("env") or {}

        # Look for unset variables in BOTH places. An `env` block with an empty
        # value is the obvious case; a variable interpolated into `args` is the
        # one that used to slip through and surface as an opaque failure.
        unset = missing_vars([*raw_args, *raw_env.values()], self.env)
        if unset:
            self.status[name] = {
                "state": "skipped",
                "detail": f"unset environment variable: {', '.join(unset)}",
                "counts": {},
            }
            return

        args = [_expand(a, self.env) for a in raw_args]
        overrides = {k: _expand(v, self.env) for k, v in raw_env.items()}

        try:
            params = StdioServerParameters(
                command=entry["command"], args=args, env={**self.env, **overrides}
            )
            async with stdio_client(params) as (sr, sw):
                async with self._tap(name, sr, sw) as (cr, cw):
                    async with ClientSession(cr, cw) as session:
                        init = await asyncio.wait_for(session.initialize(), timeout=180)
                        tools = (await session.list_tools()).tools
                        resources = (await session.list_resources()).resources
                        try:
                            templates = (await session.list_resource_templates()).resourceTemplates
                        except Exception:
                            templates = []
                        try:
                            prompts = (await session.list_prompts()).prompts
                        except Exception:
                            prompts = []

                        self.sessions[name] = session
                        self.status[name] = {
                            "state": "ready",
                            "detail": f"{init.serverInfo.name} v{init.serverInfo.version}",
                            "counts": {
                                "tools": len(tools),
                                "resources": len(resources) + len(templates),
                                "prompts": len(prompts),
                            },
                            "tools": [
                                {
                                    "name": t.name,
                                    "description": (t.description or "").strip(),
                                    "schema": t.inputSchema,
                                    "annotations": t.annotations.model_dump(exclude_none=True)
                                    if t.annotations
                                    else None,
                                }
                                for t in tools
                            ],
                            "resources": [
                                {"uri": str(r.uri), "name": r.name, "template": False}
                                for r in resources
                            ]
                            + [
                                {"uri": t.uriTemplate, "name": t.name, "template": True}
                                for t in templates
                            ],
                            "prompts": [
                                {
                                    "name": p.name,
                                    "description": (p.description or "").strip(),
                                    "arguments": [a.name for a in (p.arguments or [])],
                                }
                                for p in prompts
                            ],
                        }
                        await self._stop.wait()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 -- surface it in the UI
            self.sessions.pop(name, None)
            self.status[name] = {
                "state": "failed",
                "detail": f"{type(exc).__name__}: {exc}",
                "counts": {},
            }

    async def start(self) -> None:
        for name, entry in self.servers.items():
            self._tasks.append(asyncio.create_task(self._run_server(name, entry)))

    async def stop(self) -> None:
        self._stop.set()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: B014
                pass

    # ---- operations the UI drives -------------------------------------

    def frames_since(self, seq: int, server: str) -> list[dict]:
        """Frames recorded after `seq` for one server.

        Lets the lesson runner attach the exact wire traffic each narrated
        step produced, instead of guessing.
        """
        return [f for f in self.frames if f["seq"] > seq and f["server"] == server]

    @property
    def seq(self) -> int:
        return self._seq

    async def list_tools(self, server: str) -> list[dict]:
        session = self.sessions.get(server)
        if session is None:
            raise RuntimeError(f"server '{server}' is not connected")
        tools = (await session.list_tools()).tools
        return [{"name": t.name, "description": (t.description or "").strip()} for t in tools]

    async def call_tool(self, server: str, tool: str, args: dict) -> dict:
        session = self.sessions.get(server)
        if session is None:
            raise RuntimeError(f"server '{server}' is not connected")
        result = await asyncio.wait_for(session.call_tool(tool, args), timeout=120)
        return {
            "isError": bool(result.isError),
            "text": "\n".join(
                block.text for block in result.content if getattr(block, "type", "") == "text"
            ),
            "structured": result.structuredContent,
        }

    async def read_resource(self, server: str, uri: str) -> dict:
        session = self.sessions.get(server)
        if session is None:
            raise RuntimeError(f"server '{server}' is not connected")
        result = await asyncio.wait_for(session.read_resource(uri), timeout=60)
        return {
            "contents": [
                {"uri": str(c.uri), "mimeType": c.mimeType, "text": getattr(c, "text", None)}
                for c in result.contents
            ]
        }

    async def get_prompt(self, server: str, name: str, args: dict) -> dict:
        session = self.sessions.get(server)
        if session is None:
            raise RuntimeError(f"server '{server}' is not connected")
        result = await asyncio.wait_for(session.get_prompt(name, args), timeout=60)
        return {
            "description": result.description,
            "messages": [
                {"role": m.role, "text": getattr(m.content, "text", str(m.content))}
                for m in result.messages
            ],
        }
