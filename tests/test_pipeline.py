"""Tests for the pipeline page's workflow parsing.

The page's whole claim is that it cannot drift from `.github/workflows/*.yml`,
because it parses them rather than restating them. These tests hold that claim
up: the parser is exercised against synthetic YAML for the awkward shapes, and
then against the repository's own real workflow files.

`run_check` is only tested on the paths that do not shell out. Actually running
lint or pytest from inside pytest is the nightly e2e job's business.
"""

from __future__ import annotations

import subprocess

import pytest
import yaml

from mcp_lab_ui import pipeline
from mcp_lab_ui.pipeline import CHECKS, NOTES, _claude_args, _tail, _triggers, catalogue, describe


def load(text: str) -> dict:
    return yaml.safe_load(text)


# --- trigger parsing ---------------------------------------------------------


def test_bare_on_key_parsed_as_boolean_true_is_handled():
    """PyYAML reads an unquoted `on:` as the boolean True.

    Genuinely surprising, and the reason _triggers looks up both keys. If this
    regresses, every workflow's triggers silently render as empty.
    """
    wf = load("on:\n  push:\n    branches: [main]\n")
    assert True in wf or "on" in wf  # whichever PyYAML gave us
    assert _triggers(wf) == ["push: branches main"]


def test_quoted_on_key_also_works():
    wf = load('"on":\n  push:\n    branches: [main]\n')
    assert _triggers(wf) == ["push: branches main"]


def test_tags_are_distinguished_from_branches():
    """`push: tags: [v*]` is a completely different trigger from bare `push`.

    Collapsing them would misrepresent release.yml as running on every push.
    """
    wf = load('on:\n  push:\n    tags: ["v*"]\n')
    assert _triggers(wf) == ["push: tags v*"]


def test_types_are_reported():
    wf = load("on:\n  pull_request:\n    types: [opened, synchronize]\n")
    assert _triggers(wf) == ["pull_request: types opened, synchronize"]


def test_schedule_reports_the_cron_expression():
    wf = load('on:\n  schedule:\n    - cron: "0 3 * * *"\n')
    assert _triggers(wf) == ["schedule: 0 3 * * *"]


def test_an_event_with_no_detail_is_just_named():
    wf = load("on:\n  workflow_dispatch:\n")
    assert _triggers(wf) == ["workflow_dispatch"]


def test_several_events_are_all_reported():
    wf = load("on:\n  push:\n    branches: [main]\n  pull_request:\n  workflow_dispatch:\n")
    assert _triggers(wf) == ["push: branches main", "pull_request", "workflow_dispatch"]


def test_a_string_event_is_accepted():
    wf = {"on": "push"}
    assert _triggers(wf) == ["push"]


def test_a_list_of_events_is_accepted():
    wf = {"on": ["push", "pull_request"]}
    assert _triggers(wf) == ["push", "pull_request"]


def test_a_workflow_with_no_triggers_returns_empty():
    assert _triggers({}) == []


# --- claude_args extraction --------------------------------------------------


def test_claude_args_are_pulled_off_the_action_step():
    wf = load(
        """
jobs:
  review:
    steps:
      - uses: actions/checkout@v7
      - uses: anthropics/claude-code-action@v1
        with:
          claude_args: |
            --max-turns 15
            --model claude-sonnet-5
            --disallowedTools "Edit,Write"
"""
    )
    assert _claude_args(wf) == [
        "--max-turns 15",
        "--model claude-sonnet-5",
        '--disallowedTools "Edit,Write"',
    ]


def test_claude_args_is_empty_for_a_workflow_without_the_action():
    wf = load("jobs:\n  lint:\n    steps:\n      - run: ruff check .\n")
    assert _claude_args(wf) == []


def test_claude_args_handles_a_step_with_no_with_block():
    wf = load("jobs:\n  r:\n    steps:\n      - uses: anthropics/claude-code-action@v1\n")
    assert _claude_args(wf) == []


def test_claude_args_handles_a_job_with_no_steps():
    assert _claude_args(load("jobs:\n  empty:\n    runs-on: ubuntu-latest\n")) == []


# --- describe() against the real workflow files ------------------------------


def test_describe_reads_every_expected_workflow():
    files = {w["file"] for w in describe()}
    assert files == {"ci.yml", "e2e.yml", "claude-review.yml", "claude.yml", "release.yml"}


def test_every_described_workflow_has_commentary():
    """Structure comes from YAML; the explanation is hand-written. Both required."""
    for wf in describe():
        assert wf["headline"], f"{wf['file']} has no headline"
        assert wf["why"], f"{wf['file']} has no why"


def test_ci_jobs_are_linked_to_runnable_checks():
    ci = next(w for w in describe() if w["file"] == "ci.yml")
    linked = {j["check"] for j in ci["jobs"] if j["check"]}
    assert linked == {"lint", "test", "integration", "build"}


def test_ci_job_dependencies_are_read_from_the_yaml():
    ci = next(w for w in describe() if w["file"] == "ci.yml")
    integration = next(j for j in ci["jobs"] if j["id"] == "integration")
    assert set(integration["needs"]) == {"lint", "test"}


def test_the_claude_workflows_are_labelled_as_such():
    claude = [w for w in describe() if w["kind"] == "claude"]
    assert {w["file"] for w in claude} == {"claude.yml", "claude-review.yml"}


def test_the_two_claude_workflows_are_in_opposite_modes():
    """The teaching point of the pair: same action, opposite trigger philosophy."""
    by_file = {w["file"]: w for w in describe()}
    assert by_file["claude.yml"]["mode"] == "interactive"
    assert by_file["claude-review.yml"]["mode"] == "automation"


def test_the_reviewer_really_is_denied_write_tools():
    """A boundary claim the page makes. Assert it rather than trust the prose."""
    review = next(w for w in describe() if w["file"] == "claude-review.yml")
    joined = " ".join(review["claude_args"])
    assert "--disallowedTools" in joined
    for tool in ("Edit", "Write", "Bash"):
        assert tool in joined
    assert review["permissions"].get("contents") == "read"


def test_release_is_triggered_by_a_tag_not_a_branch():
    release = next(w for w in describe() if w["file"] == "release.yml")
    assert any("tags" in t for t in release["triggers"])
    assert not any("branches" in t for t in release["triggers"])


def test_e2e_runs_on_a_schedule():
    e2e = next(w for w in describe() if w["file"] == "e2e.yml")
    assert any(t.startswith("schedule:") for t in e2e["triggers"])


def test_every_notes_entry_points_at_a_workflow_that_exists():
    """Guards against commentary for a workflow someone deleted."""
    for filename in NOTES:
        assert (pipeline.WORKFLOWS / filename).exists(), f"NOTES mentions missing {filename}"


def test_job_check_ids_in_notes_all_exist_in_checks():
    for filename, note in NOTES.items():
        for job_id, check_id in (note.get("jobs") or {}).items():
            assert check_id in CHECKS, f"{filename}:{job_id} -> unknown check {check_id}"


def test_a_missing_workflow_file_is_skipped_not_fatal(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "WORKFLOWS", tmp_path)
    assert describe() == []


# --- catalogue ---------------------------------------------------------------


def test_catalogue_shape():
    cat = catalogue()
    assert set(cat) == {"workflows", "ideas", "python"}
    assert cat["workflows"]
    assert cat["python"].count(".") >= 1


def test_ideas_are_clearly_separate_from_real_workflows():
    """The page must not blur 'this runs' with 'this could run'."""
    cat = catalogue()
    for idea in cat["ideas"]:
        assert set(idea) == {"title", "trigger", "what"}
    idea_titles = {i["title"] for i in cat["ideas"]}
    real_names = {w["name"] for w in cat["workflows"]}
    assert not (idea_titles & real_names)


# --- run_check ---------------------------------------------------------------


def test_run_check_rejects_an_unknown_id():
    """No user input reaches a shell -- ids are looked up in a fixed table."""
    with pytest.raises(ValueError, match="no check"):
        pipeline.run_check("; rm -rf /")


def test_every_check_declares_an_argv_list_not_a_string():
    """A list argv cannot be word-split by a shell. A string could be."""
    for check_id, check in CHECKS.items():
        assert isinstance(check["local"], list), f"{check_id} local must be a list"
        assert all(isinstance(part, str) for part in check["local"])
        assert isinstance(check["timeout"], int)
        assert check["note"]


def test_run_check_reports_a_failure_without_raising(monkeypatch):
    def fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(args=[], returncode=1, stdout="it failed", stderr="why")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    result = pipeline.run_check("lint")

    assert result["ok"] is False
    assert result["exit_code"] == 1
    assert "it failed" in result["output"]
    assert "why" in result["output"]  # stderr appended when the check failed


def test_run_check_keeps_stderr_out_of_the_body_on_success(monkeypatch):
    """Concatenating the streams buries the answer under MCP server logging."""

    def fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(
            args=[], returncode=0, stdout="all good", stderr="chatty log noise"
        )

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    result = pipeline.run_check("lint")

    assert result["ok"] is True
    assert result["output"] == "all good"
    assert "chatty log noise" not in result["output"]
    assert result["stderr"] == "chatty log noise"


def test_run_check_handles_a_timeout(monkeypatch):
    def fake_run(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    result = pipeline.run_check("test")

    assert result["ok"] is False
    assert result["exit_code"] == 124
    assert "timed out" in result["output"]


def test_run_check_handles_a_missing_executable(monkeypatch):
    def fake_run(*_args, **_kwargs):
        raise FileNotFoundError("uv not on PATH")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    result = pipeline.run_check("build")

    assert result["ok"] is False
    assert result["exit_code"] == 127
    assert "could not start it" in result["output"]


def test_silent_success_says_something_useful(monkeypatch):
    """Ruff prints nothing when happy. A blank panel reads as broken."""

    def fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    assert "passed quietly" in pipeline.run_check("lint")["output"]


# --- output truncation -------------------------------------------------------


def test_tail_leaves_short_output_alone():
    assert _tail("one\ntwo", 10) == "one\ntwo"


def test_tail_keeps_the_end_and_says_what_it_hid():
    out = _tail("\n".join(str(i) for i in range(100)), 10)
    assert "90 earlier lines hidden" in out
    assert out.strip().endswith("99")
    # The tail is what matters -- the failure is at the bottom.
    assert "\n0\n" not in out
