#!/usr/bin/env bash
# Shared helpers for CI scripts. Source it; do not execute it.
set -euo pipefail

TG_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
export TG_ROOT

tg_log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }

tg_git_sha() {
  if [ -n "${GIT_SHA:-}" ]; then
    printf '%s\n' "$GIT_SHA"
  else
    git -C "$TG_ROOT" rev-parse --short HEAD 2>/dev/null || printf 'dev\n'
  fi
}

# Load pinned versions (NAME=version lines) into the environment.
tg_load_versions() {
  local line
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|'#'*) continue ;;
      *=*) export "${line?}" ;;
    esac
  done < "$TG_ROOT/deploy/versions.env"
}
