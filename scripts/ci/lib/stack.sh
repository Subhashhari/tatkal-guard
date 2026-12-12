#!/usr/bin/env bash
set -euo pipefail
# Shared setup for scripts that run the full compose stack (e2e, concurrency gate, dev up).
# Source after lib/common.sh. Exports compose variables and test credentials.

tg_stack_env() {
  local env_file="$TG_ROOT/deploy/compose/.env.example"
  if [ -f "$TG_ROOT/deploy/compose/.env" ]; then
    env_file="$TG_ROOT/deploy/compose/.env"
  fi
  # Values set by the caller (Jenkins, make) win over the env file.
  local caller_registry="${REGISTRY:-}" caller_image="${IMAGE_TAG:-}" caller_model="${MODEL_TAG:-}"
  set -a
  # shellcheck source=/dev/null
  . "$env_file"
  set +a
  export TG_COMPOSE_ENV_FILE="$env_file"
  GIT_SHA="$(tg_git_sha)"
  export GIT_SHA
  export REGISTRY="${caller_registry:-local}"
  export IMAGE_TAG="${caller_image:-$GIT_SHA}"
  export MODEL_TAG="${caller_model:-$GIT_SHA}"
  export TG_DB_CREDS="${POSTGRES_USER}:${POSTGRES_PASSWORD}"
}
