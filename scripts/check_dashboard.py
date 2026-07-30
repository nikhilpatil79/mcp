"""End-to-end check: is the dashboard telling the truth?

Every lesson step declares what it expects -- `expect_error: True` on the two
steps that are supposed to be refused, nothing on the rest. This script runs
each lesson for real and asserts that what happened matches what the lesson
claims happened.

That is a stronger check than "the page loads". A lesson that quietly starts
succeeding where it promised a refusal is worse than a broken one: it teaches
the wrong thing, confidently. This turns that into a failed build.

    uv run mcp-lab-ui --no-open &            # in one shell
    uv run python scripts/check_dashboard.py # in another

Exit code 0 means every lesson behaved as advertised.
"""

from __future__ import annotations

import argparse
import sys
import time

import httpx

# Steps flagged expect_error may end either way, because servers disagree about
# how to report a refusal -- see the _outcome() docstring in lessons.py.
REFUSED = {"error_flag", "error_text"}


def wait_for_servers(client: httpx.Client, timeout: float) -> dict:
    """Poll until the hub reports its servers, or give up.

    Servers are spawned in the background at startup, so an immediate request
    sees an empty or half-populated list. Polling beats a fixed sleep: fast
    when things are fast, patient when the runner is cold.
    """
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            servers = client.get("/api/servers").json()
            if any(s.get("state") == "ready" for s in servers.values()):
                return servers
        except httpx.HTTPError as exc:  # not up yet
            last = exc
        time.sleep(1)
    raise SystemExit(f"no server became ready within {timeout:.0f}s (last error: {last})")


def run_lesson(client: httpx.Client, meta: dict) -> list[str]:
    """Run one lesson; return a list of problems (empty means it passed)."""
    result = client.post(f"/api/lesson/{meta['id']}", timeout=180).json()
    if "error" in result:
        return [f"lesson refused to run: {result['error']}"]

    problems = []
    for n, step in enumerate(result["steps"], 1):
        where = f"step {n} ({step['title']})"
        if step.get("failed"):
            problems.append(f"{where}: raised {step['failed']}")
            continue

        outcome = step.get("outcome")
        if step.get("expect_error"):
            if outcome not in REFUSED:
                problems.append(
                    f"{where}: promised a refusal, got '{outcome}' -- "
                    f"the safety boundary this step teaches may be gone"
                )
        elif outcome != "ok":
            problems.append(f"{where}: expected success, got '{outcome}'")

        # A step with no wire frames renders an empty "show the actual
        # messages" panel, which is the one thing the dashboard exists for.
        if not step.get("frames"):
            problems.append(f"{where}: captured no protocol frames")

    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--timeout", type=float, default=120, help="seconds to wait for startup")
    args = parser.parse_args()

    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        servers = wait_for_servers(client, args.timeout)
        for name, info in sorted(servers.items()):
            print(f"  {name:10} {info.get('state')}")

        failures = 0
        skipped = 0
        for meta in client.get("/api/lessons").json():
            if not meta["ready"]:
                # Not a failure. github has no token in CI, so any lesson
                # needing it is legitimately unavailable.
                print(f"\nSKIP  {meta['title']} -- {meta['blocked']}")
                skipped += 1
                continue

            problems = run_lesson(client, meta)
            print(f"\n{'FAIL' if problems else 'PASS'}  {meta['title']}")
            for problem in problems:
                print(f"        {problem}")
            failures += bool(problems)

    print(f"\n{'=' * 60}")
    print(f"{failures} lesson(s) failed, {skipped} skipped")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
