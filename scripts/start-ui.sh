#!/usr/bin/env bash
# Start everything and open the MCP dashboard in your browser.
#
# One command: brings up Postgres, waits for it to be healthy, then starts the
# dashboard on http://127.0.0.1:8765.
#
# The dashboard is an ordinary local web app. It does not require a Claude
# subscription, a login, or a browser extension -- any browser can open it.
#
# The Windows equivalent is scripts/start-ui.ps1.
#
# Usage:
#   ./scripts/start-ui.sh
#   ./scripts/start-ui.sh --port 9000
#   ./scripts/start-ui.sh --no-open

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT=8765
NO_OPEN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)    PORT="$2"; shift 2 ;;
    --no-open) NO_OPEN=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

# --- already running? ----------------------------------------------------
# Cheap check against a real API route. Saves the confusing "port in use"
# traceback when you forgot a dashboard was already up in another terminal.
if curl -fsS --max-time 3 "http://127.0.0.1:$PORT/api/servers" >/dev/null 2>&1; then
  echo "[ok] Dashboard is already running -> http://127.0.0.1:$PORT"
  [[ $NO_OPEN -eq 0 ]] && { command -v open >/dev/null && open "http://127.0.0.1:$PORT" \
                            || command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:$PORT"; } || true
  exit 0
fi

# --- .env ----------------------------------------------------------------
# docker-compose.yml hard-fails without it, and the error it prints is less
# helpful than this one.
if [[ ! -f .env ]]; then
  echo "[!!] No .env file. Run ./scripts/setup-env.sh first -- it generates one." >&2
  exit 1
fi

# --- Docker --------------------------------------------------------------
echo "[..] Checking Docker..."
if ! docker info --format '{{.ServerVersion}}' >/dev/null 2>&1; then
  echo "[!!] Docker daemon isn't reachable."
  echo "     Start Docker, wait for it to finish starting, then re-run."
  echo "     (The 'notes' server still works without it; postgres and docker won't.)"
else
  echo "[..] Starting Postgres..."
  # --wait blocks on the healthcheck in docker-compose.yml, which is more
  # reliable than polling docker inspect ourselves.
  docker compose up -d --wait >/dev/null
  echo "[ok] Postgres healthy."
fi

# --- dashboard -----------------------------------------------------------
echo "[..] Starting dashboard on port $PORT ..."
echo

ui_args=(run mcp-lab-ui --port "$PORT")
[[ $NO_OPEN -eq 1 ]] && ui_args+=(--no-open)

# Foreground, so Ctrl-C stops it cleanly and `exec` keeps the signal path short.
exec uv "${ui_args[@]}"
