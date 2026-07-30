<!--
Thanks for contributing. This is a teaching repository, so the review bar has
one unusual item on it: the explanations have to stay true. See CONTRIBUTING.md.

Delete any section below that does not apply.
-->

## What this changes

<!-- One or two sentences. What is different after this merges? -->

## Why

<!-- The reason, if it is not obvious from the diff. What was wrong before? -->

## Checks

- [ ] `uv run ruff check .` passes
- [ ] `uv run pytest -q` passes
- [ ] Comments and docs still match the code after this change
- [ ] No credentials, tokens, or `.env` contents in the diff

## Teaching impact

<!--
The point of this repository is that reading it teaches you MCP. If this change
touches explanatory comments, a doc, or a dashboard lesson, say what a reader
learns differently now. Write "none" if it genuinely does not apply.
-->

## Security boundaries

<!--
Tick only if relevant. These are load-bearing and CI asserts one of them:
the read-only Postgres role, --access-mode=restricted / --read-only in
.mcp.json, the subagent tool allowlists, the 127.0.0.1 binds.
See SECURITY.md.
-->

- [ ] This pull request changes one of the documented security boundaries

If ticked, explain which one and why:

## Related issues

<!-- "Closes #12", or delete this section. -->
