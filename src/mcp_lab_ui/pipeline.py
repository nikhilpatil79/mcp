"""The pipeline view: what runs on every push, and where Claude fits into it.

Two sources of truth, deliberately separated:

  * The **structure** -- jobs, triggers, permissions, the flags passed to
    Claude -- is parsed out of `.github/workflows/*.yml` at request time. It
    cannot drift from the YAML, because it *is* the YAML.
  * The **commentary** -- why a job exists, what Claude is doing there, what it
    is deliberately not allowed to touch -- is written here by hand, because no
    amount of YAML parsing produces an explanation.

The runnable checks are the same idea as the lessons: reading that CI runs
`ruff` teaches you less than pressing a button and watching it pass.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


# --- the checks you can actually run from the page --------------------------
#
# A fixed table, looked up by id. Nothing from the request reaches a shell:
# the page sends "lint", it does not send a command. That matters because this
# dashboard has no authentication.
#
# `local` is not identical to `ci`. CI starts from a clean checkout and runs
# `uv sync --locked` first; here we pass --no-sync, because the dashboard you
# are reading this in is holding the virtualenv open and a sync would fail.
# That gap between "works locally" and "works in CI" is itself worth seeing.

CHECKS: dict[str, dict[str, Any]] = {
    "lint": {
        "ci": "uv sync --group dev --locked && uv run ruff check .",
        "local": ["uv", "run", "--no-sync", "ruff", "check", "."],
        "timeout": 120,
        "note": "Style and real bugs -- unused imports, undefined names, mutable defaults.",
    },
    "test": {
        "ci": "uv run pytest -q          # on Ubuntu and Windows",
        "local": ["uv", "run", "--no-sync", "pytest", "-q"],
        "timeout": 300,
        # Deliberately no test count here. A number in prose goes stale the
        # first time someone adds a test, and pytest prints the real one anyway.
        "note": "Drives the server over the SDK's in-memory transport, plus the dashboard's own units. No Docker, no network.",
    },
    "integration": {
        "ci": "uv run python scripts/drive_servers.py postgres | tee smoke.log\ngrep -q 'write refused: YES' smoke.log",
        "local": ["uv", "run", "--no-sync", "python", "scripts/drive_servers.py", "postgres"],
        "timeout": 400,
        "needs": "Postgres running -- docker compose up -d",
        "note": "Spawns the real server over stdio and asserts the read-only boundary still refuses a DELETE.",
    },
    "build": {
        "ci": "uv build",
        "local": ["uv", "build"],
        "timeout": 300,
        "note": "Proves the package still builds. release.yml is what actually ships it.",
    },
}


# --- what each workflow is for, and what Claude does in it ------------------

NOTES: dict[str, dict[str, Any]] = {
    "ci.yml": {
        "kind": "automation",
        "headline": "Four widening circles of confidence, cheapest first.",
        "why": (
            "Ordered so a broken build tells you quickly. Spending three minutes standing up "
            "Postgres to discover a syntax error is a pipeline people learn to ignore."
        ),
        "jobs": {
            "lint": "lint",
            "test": "test",
            "integration": "integration",
            "build": "build",
        },
    },
    "e2e.yml": {
        "kind": "automation",
        "headline": "Nightly. Boots everything and checks the lessons still tell the truth.",
        "why": (
            "Not wired to pull requests on purpose: it depends on uvx fetching third-party "
            "servers from PyPI at run time. When an upstream release breaks something -- as "
            "mcp 2.0 did to postgres-mcp -- this goes red through no fault of the change that "
            "happened to be open."
        ),
        "jobs": {},
    },
    "release.yml": {
        "kind": "automation",
        "headline": "The CD half. Fires on a version tag, never on a merge.",
        "why": (
            "Tagging is the deliberate act. It re-verifies the tagged commit first, because "
            "'it passed CI on main' is not the same statement as 'this tag is good'."
        ),
        "jobs": {},
    },
    "claude.yml": {
        "kind": "claude",
        "headline": "Claude Code as a job, answering when someone types @claude.",
        "why": (
            "Same agent as your terminal, same CLAUDE.md, same .claude/ directory. The one "
            "difference is that nobody is there to approve a tool call."
        ),
        "mode": "interactive",
        "mode_why": (
            "No `prompt:` input. Leave it out for comment events and the comment itself becomes "
            "the instruction. Supplying one would switch it to automation mode and ignore what "
            "the person actually asked."
        ),
        "does": [
            "Reads the issue or PR thread it was mentioned in, plus the repository.",
            "Answers questions about the code, in the thread.",
            "Implements a change when asked, commits it, and pushes a branch.",
            "Opens a pull request for the work.",
        ],
        "cannot": [
            "`rm`, force-push, or any `docker` command -- denied in claude_args.",
            "Run at all unless a comment actually contains @claude -- the job's `if:` guard.",
            "Exceed 20 turns, or 20 minutes of runner time.",
        ],
        "jobs": {},
    },
    "claude-review.yml": {
        "kind": "claude",
        "headline": "Claude Code as a job, reviewing every pull request unasked.",
        "why": (
            "The mirror image of claude.yml: same action, same key, opposite trigger "
            "philosophy. Supplying `prompt:` is what flips it from 'wait to be mentioned' to "
            "'run now'."
        ),
        "mode": "automation",
        "mode_why": (
            "A `prompt:` is supplied, so it runs the moment a PR opens or is pushed to. "
            "The prompt names the specific failure modes that matter in this repository -- "
            "'review this PR' produces a wall of generic advice."
        ),
        "does": [
            "Reads the diff against the base commit.",
            "Checks whether the change weakens a named security boundary: the mcp_ro GRANT, "
            "the --access-mode/--read-only flags, the subagent allowlists, the 127.0.0.1 bind.",
            "Checks that .env never appears in the diff.",
            "Checks the explanatory comments still match the code -- in this repo a stale "
            "comment is a bug, because the comments are the product.",
            "Posts its findings as a PR review.",
        ],
        "cannot": [
            "Edit, Write, or run any Bash -- all denied in claude_args.",
            "Change the code it is reviewing: the job takes `contents: read`.",
            "Review the same commit twice -- concurrency cancels the superseded run.",
        ],
        "jobs": {},
    },
}

# Ideas that are not wired up. Shown as ideas, clearly labelled -- a page that
# blurs "this runs" with "this could run" is worse than one that shows less.
IDEAS = [
    ("Triage new issues", "issues: [opened]", "Label, find duplicates, ask for the missing repro steps."),
    ("Explain a red build", "workflow_run: [completed]", "Read the failing job's log and comment with the actual cause."),
    ("Draft release notes", "push: tags", "Turn the commit range into notes written for humans."),
    ("Nightly dependency report", "schedule", "Read what Dependabot opened and say which upgrades are risky."),
]


def _claude_args(wf: dict) -> list[str]:
    """Pull the flags out of the claude-code-action step -- the real security model."""
    for job in (wf.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            uses = step.get("uses") or ""
            if "claude-code-action" in uses:
                raw = (step.get("with") or {}).get("claude_args") or ""
                return [ln.strip() for ln in str(raw).splitlines() if ln.strip()]
    return []


def _triggers(wf: dict) -> list[str]:
    # PyYAML parses a bare `on:` key as the boolean True. Genuinely surprising,
    # and the reason this looks up both.
    on = wf.get("on", wf.get(True)) or {}
    if isinstance(on, str):
        return [on]
    if isinstance(on, list):
        return [str(x) for x in on]
    out = []
    for event, cfg in on.items():
        if event == "schedule" and cfg:
            out.append(f"schedule: {cfg[0].get('cron')}")
            continue
        detail = None
        if isinstance(cfg, dict):
            # `push: tags: [v*]` is a very different trigger from bare `push`,
            # and losing that distinction would misrepresent release.yml.
            for key in ("types", "tags", "branches"):
                if cfg.get(key):
                    detail = f"{key} {', '.join(cfg[key])}"
                    break
        out.append(f"{event}: {detail}" if detail else str(event))
    return out


def describe() -> list[dict]:
    """Read the workflow files and merge them with the commentary above."""
    out = []
    order = ["ci.yml", "e2e.yml", "claude-review.yml", "claude.yml", "release.yml"]
    for filename in order:
        path = WORKFLOWS / filename
        if not path.exists():
            continue
        wf = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        note = NOTES.get(filename, {})

        jobs = []
        for job_id, job in (wf.get("jobs") or {}).items():
            check_id = note.get("jobs", {}).get(job_id)
            jobs.append(
                {
                    "id": job_id,
                    "name": job.get("name") or job_id,
                    "needs": job.get("needs") or [],
                    "runs_on": job.get("runs-on"),
                    "permissions": job.get("permissions") or {},
                    "check": check_id,
                    "ci_command": CHECKS[check_id]["ci"] if check_id else None,
                    "needs_env": CHECKS[check_id].get("needs") if check_id else None,
                    "note": CHECKS[check_id]["note"] if check_id else None,
                }
            )

        out.append(
            {
                "file": filename,
                "name": wf.get("name") or filename,
                "kind": note.get("kind", "automation"),
                "headline": note.get("headline", ""),
                "why": note.get("why", ""),
                "triggers": _triggers(wf),
                "permissions": wf.get("permissions") or {},
                "jobs": jobs,
                "mode": note.get("mode"),
                "mode_why": note.get("mode_why"),
                "does": note.get("does", []),
                "cannot": note.get("cannot", []),
                "claude_args": _claude_args(wf),
            }
        )
    return out


def catalogue() -> dict:
    return {
        "workflows": describe(),
        "ideas": [{"title": t, "trigger": g, "what": w} for t, g, w in IDEAS],
        "python": sys.version.split()[0],
    }


def run_check(check_id: str) -> dict:
    """Run one job's local equivalent. Fixed table lookup -- no user input reaches a shell."""
    check = CHECKS.get(check_id)
    if check is None:
        raise ValueError(f"no check '{check_id}'")

    try:
        proc = subprocess.run(  # noqa: S603 -- argv from the table above, never from the request
            check["local"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=check["timeout"],
        )
        out, err, code = proc.stdout.strip(), proc.stderr.strip(), proc.returncode
    except subprocess.TimeoutExpired:
        out, err, code = "", f"timed out after {check['timeout']}s", 124
    except FileNotFoundError as exc:
        out, err, code = "", f"could not start it: {exc}", 127

    # Keep the two streams apart. Concatenating them buries the result: the
    # answer is on stdout, while the MCP servers' own logging arrives on
    # stderr and is far longer. Truncating the merged text hides the summary
    # behind log noise -- which is precisely what this panel must not do.
    body = _tail(out, 60)
    if err and (code != 0 or not out):
        body = f"{body}\n\n--- stderr ---\n{_tail(err, 25)}".strip()

    return {
        "id": check_id,
        "ok": code == 0,
        "exit_code": code,
        "command": shlex.join(check["local"]),
        "ci_command": check["ci"],
        "output": body or "(no output — that means it passed quietly)",
        "stderr": _tail(err, 25) if err else "",
    }


def _tail(text: str, keep: int) -> str:
    lines = text.splitlines()
    if len(lines) <= keep:
        return text
    return "\n".join([f"… {len(lines) - keep} earlier lines hidden …", *lines[-keep:]])
