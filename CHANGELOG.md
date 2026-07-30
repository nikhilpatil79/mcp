# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Releases are cut by pushing a tag, which triggers `.github/workflows/release.yml`:

```bash
git tag v0.1.0
git push origin v0.1.0
```

## [Unreleased]

### Added
- MIT licence, and full package metadata in `pyproject.toml` (`license`,
  `authors`, `urls`, `classifiers`, `keywords`).
- `.env.example` as the committed credential template.
- `scripts/setup-env.sh` and `scripts/start-ui.sh` — macOS/Linux equivalents of
  the existing PowerShell scripts.
- Both `setup-env` scripts now generate `.env` with cryptographically random
  passwords when it does not exist, so a fresh clone works without manual setup.
- `CLAUDE.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`,
  `.editorconfig`, issue templates, and a pull request template.
- Test coverage for the dashboard: `tests/test_store.py`, `tests/test_hub.py`,
  `tests/test_pipeline.py`, `tests/test_app.py`.

### Fixed
- `hub.py` reported a server as `failed` with an opaque authentication error
  when a variable interpolated into `args` was unset. It only inspected a
  server's `env` block, so the `postgres` entry — whose password is
  interpolated into `args` — never got the clean `skipped` status. It now scans
  both.
- `.mcp.json` no longer hard-codes an absolute path to one developer's home
  directory, which leaked a username and broke on every other machine. It now
  uses `${MCP_LAB_ROOT:-.}`.
- `.gitignore` now covers `.ruff_cache/`, `.claude/settings.local.json` and
  `*.log`, all of which were previously committable.

## [0.1.0] — unreleased

Initial version: the teaching MCP server, the protocol dashboard with guided
lessons, four connected MCP servers, two subagents, and the CI/CD pipeline.

[Unreleased]: https://github.com/nikhilpatil79/mcp-lab/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/nikhilpatil79/mcp-lab/releases/tag/v0.1.0
