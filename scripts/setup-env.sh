#!/usr/bin/env bash
# Create .env if it is missing, then print the exports your shell needs.
#
# The Windows equivalent is scripts/setup-env.ps1. The two differ in one
# important way, and it is not incidental:
#
#   PowerShell can write a *persistent* User environment variable, so the
#   Windows script sets things and you restart Claude Code.
#
#   There is no portable equivalent on Unix -- environment variables live in
#   whichever shell rc file you happen to use. So this script generates .env and
#   then tells you what to add, rather than guessing at your ~/.zshrc.
#
# Usage:
#   ./scripts/setup-env.sh                  # bootstrap .env, print exports
#   eval "$(./scripts/setup-env.sh --eval)" # bootstrap and export into THIS shell
#
# Note that `--eval` affects the current shell only. Launch Claude Code from
# that same shell, or add the lines to your rc file to make it stick.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/.env"
EXAMPLE="$ROOT/.env.example"

EVAL_MODE=0
[[ "${1:-}" == "--eval" ]] && EVAL_MODE=1

# Everything human-facing goes to stderr so that `--eval` output stays clean --
# stdout must contain nothing but the export lines, or eval chokes on it.
say() { [[ $EVAL_MODE -eq 1 ]] && echo "$*" >&2 || echo "$*"; }

new_secret() {
  # 32 URL-safe chars from the kernel CSPRNG. Falls back to openssl if the
  # coreutils/base64 combination is unavailable (some minimal containers).
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 24 | tr '+/=' 'xxx'
  else
    head -c 24 /dev/urandom | base64 | tr '+/=' 'xxx'
  fi
}

# --- 1. bootstrap .env ----------------------------------------------------
if [[ ! -f "$ENV_FILE" ]]; then
  if [[ ! -f "$EXAMPLE" ]]; then
    echo "error: .env.example is missing -- cannot generate .env." >&2
    exit 1
  fi
  say "[..] No .env found. Generating one with fresh random passwords."

  sed -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(new_secret)|" \
      -e "s|^MCP_RO_PASSWORD=.*|MCP_RO_PASSWORD=$(new_secret)|" \
      "$EXAMPLE" > "$ENV_FILE"

  chmod 600 "$ENV_FILE"   # it holds credentials; don't leave it world-readable
  say "[ok] Created .env (gitignored, mode 600)."
else
  say "[ok] .env already exists -- leaving it alone."
fi

# --- 2. read it back ------------------------------------------------------
RO_PASSWORD="$(sed -n 's/^MCP_RO_PASSWORD=\(.*\)$/\1/p' "$ENV_FILE" | head -1)"
if [[ -z "$RO_PASSWORD" ]]; then
  echo "error: MCP_RO_PASSWORD not found in $ENV_FILE. Delete the file and re-run." >&2
  exit 1
fi
say "[ok] MCP_RO_PASSWORD found (${#RO_PASSWORD} chars)"

TOKEN="${GITHUB_PERSONAL_ACCESS_TOKEN:-$(sed -n 's/^GITHUB_PERSONAL_ACCESS_TOKEN=\(.*\)$/\1/p' "$ENV_FILE" | head -1)}"
if [[ -n "$TOKEN" ]]; then
  say "[ok] GITHUB_PERSONAL_ACCESS_TOKEN found (${#TOKEN} chars)"
  say "     If the github server reports 'Bad credentials', the token has expired."
else
  say "[--] GITHUB_PERSONAL_ACCESS_TOKEN not set -- the github server will be skipped."
  say "     That is fine; everything else works. For a fine-grained READ-ONLY PAT:"
  say "       https://github.com/settings/personal-access-tokens"
fi

# --- 3. emit the exports --------------------------------------------------
if [[ $EVAL_MODE -eq 1 ]]; then
  printf 'export MCP_RO_PASSWORD=%q\n' "$RO_PASSWORD"
  [[ -n "$TOKEN" ]] && printf 'export GITHUB_PERSONAL_ACCESS_TOKEN=%q\n' "$TOKEN"
else
  echo
  echo "Add these to your shell rc file, or re-run with --eval to load them here:"
  echo
  printf '  export MCP_RO_PASSWORD=%q\n' "$RO_PASSWORD"
  [[ -n "$TOKEN" ]] && printf '  export GITHUB_PERSONAL_ACCESS_TOKEN=%q\n' "$TOKEN"
  echo
  echo "Then launch Claude Code from a shell that has them set."
fi
