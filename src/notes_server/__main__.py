"""Entrypoint so the server can be started as `python -m notes_server`.

An MCP client launches this process and speaks JSON-RPC over stdin/stdout, so
there is nothing to see when you run it by hand -- it will simply sit waiting
for a client to say hello. That silence means it works. Ctrl-C to exit, or use
`uv run mcp dev src/notes_server/server.py` to drive it from the Inspector UI.
"""

from notes_server.server import run


def main() -> None:
    run()


if __name__ == "__main__":
    main()
