"""Launch every server in .mcp.json over real stdio and exercise it.

This is the smoke test for the *workspace*, not for the teaching server --
`pytest` covers that. Here we care whether the things Claude Code will actually
spawn come up, authenticate, and answer.

    uv run python scripts/drive_servers.py            # all servers
    uv run python scripts/drive_servers.py postgres   # just one

Why a script and not `/mcp`: this runs without restarting Claude Code, prints
the real error when something fails, and resolves ${VAR} the same way Claude
Code does -- but falls back to reading .env, so it works even in a shell that
predates `scripts/setup-env.ps1` (see the env-inheritance note in
docs/SERVERS.md).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import textwrap
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
CFG = ROOT / ".mcp.json"
ENV_FILE = ROOT / ".env"

VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def load_env() -> dict[str, str]:
    """Process env, with .env as a fallback for anything unset.

    Claude Code itself only reads the process environment. We additionally read
    .env so this script isn't hostage to whether the shell was started before
    or after setup-env.ps1 ran.
    """
    env = dict(os.environ)
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            env.setdefault(key.strip(), value.strip())
    return env


def expand(value: str, env: dict[str, str]) -> str:
    return VAR.sub(lambda m: env.get(m.group(1), m.group(2) or ""), value)


def show(label: str, result, limit: int = 400) -> None:
    body = result.content[0].text if result.content else "(no content)"
    flag = "  [isError]" if result.isError else ""
    print(f"\n  > {label}{flag}")
    text = textwrap.shorten(str(body).replace("\n", " "), limit, placeholder=" ...")
    print(textwrap.indent(text, "      "))


# --- per-server smoke checks ------------------------------------------------
# Each returns without raising; anything unexpected propagates and is caught by
# the caller so one broken server doesn't hide the others.

async def check_notes(s: ClientSession) -> None:
    show("add_note", await s.call_tool("add_note", {
        "title": "smoke test", "body": "written by drive_servers.py", "tags": ["smoke"]}))
    res = await s.call_tool("search_notes", {"query": "smoke"})
    print(f"      structuredContent: {json.dumps(res.structuredContent)[:200]}")
    rr = await s.read_resource("notes://stats")
    print(f"      resource notes://stats: {rr.contents[0].text[:120]}")


async def check_postgres(s: ClientSession) -> None:
    show("execute_sql (read)", await s.call_tool(
        "execute_sql", {"sql": "SELECT repository, open_issues FROM open_issue_counts LIMIT 3;"}))
    # The point of the read-only setup: this must fail.
    res = await s.call_tool("execute_sql", {"sql": "DELETE FROM issues;"})
    ok = "validating query" in str(res.content[0].text)
    print(f"\n  > write refused: {'YES' if ok else 'NO -- READ-ONLY IS NOT WORKING'}")
    show("analyze_db_health", await s.call_tool("analyze_db_health", {}), 300)


async def check_docker(s: ClientSession) -> None:
    res = await s.call_tool("list_containers", {"all": False})
    for c in json.loads(res.content[0].text):
        tag = c["image"]["tags"][0] if c["image"]["tags"] else c["short_id"]
        print(f"      {c['name']:24} {tag:36} {c['status']}")


async def check_github(s: ClientSession) -> None:
    tools = [t.name for t in (await s.list_tools()).tools]
    writes = [t for t in tools if re.match(r"(create|push|merge|delete|update)_", t)]
    print(f"      {len(tools)} tools; write tools exposed: {writes or 'NONE (--read-only holds)'}")
    show("get_me", await s.call_tool("get_me", {}), 240)


CHECKS = {
    "notes": check_notes,
    "postgres": check_postgres,
    "docker": check_docker,
    "github": check_github,
}


async def drive(name: str, entry: dict, env: dict[str, str]) -> bool:
    args = [expand(a, env) for a in entry.get("args", [])]
    overrides = {k: expand(v, env) for k, v in (entry.get("env") or {}).items()}

    missing = sorted(k for k, v in overrides.items() if not v)
    if missing:
        print(f"\n=== {name}: SKIPPED — unset: {', '.join(missing)} ===")
        return True  # not a failure; just unconfigured

    print(f"\n=== {name} ===")
    try:
        params = StdioServerParameters(
            command=entry["command"], args=args, env={**env, **overrides}
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await asyncio.wait_for(session.initialize(), timeout=180)
                print(f"  connected: {init.serverInfo.name} v{init.serverInfo.version}")
                tools = (await session.list_tools()).tools
                print(f"  tools: {len(tools)}")
                if check := CHECKS.get(name):
                    await check(session)
        return True
    except Exception as exc:  # noqa: BLE001 -- report, don't abort the sweep
        print(f"  FAILED: {type(exc).__name__}: {str(exc)[:300]}")
        return False


async def main() -> int:
    servers = json.loads(CFG.read_text(encoding="utf-8"))["mcpServers"]
    env = load_env()
    wanted = sys.argv[1:] or list(servers)

    unknown = [n for n in wanted if n not in servers]
    if unknown:
        print(f"unknown server(s): {', '.join(unknown)}")
        print(f"available: {', '.join(servers)}")
        return 2

    results = {n: await drive(n, servers[n], env) for n in wanted}
    failed = [n for n, ok in results.items() if not ok]
    print("\n" + "=" * 70)
    print("FAILED: " + ", ".join(failed) if failed else "All servers responded.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
