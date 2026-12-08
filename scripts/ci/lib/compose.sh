#!/usr/bin/env bash
set -euo pipefail
# Compose helpers for CI scripts (plan §6.7). Source it; bash 3.2 compatible.
#
#   tg_compose_up <project> <file>...   start the stack, wait for health, export endpoint URLs
#   tg_compose_down <project>           disconnect this container (container mode) and tear down
#
# Host mode (default): endpoints are published localhost ports (plan §0.3).
# Container mode (TG_IN_CONTAINER=1, set in the Jenkins image): this container is attached to the
# project's network and endpoints use service DNS names, because without host networking
# "localhost" inside Jenkins is not the Docker host on any OS.

TG_COMPOSE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
TG_SELF_CONTAINER="${TG_SELF_CONTAINER:-tg-jenkins}"
TG_DB_CREDS="${TG_DB_CREDS:-tatkal:tatkal}"

tg_compose_files() {
  local args="" f
  for f in "$@"; do
    args="$args -f $f"
  done
  printf '%s' "$args"
}

tg_compose_env_args() {
  local args="--env-file $TG_COMPOSE_ROOT/deploy/versions.env"
  if [ -n "${TG_COMPOSE_ENV_FILE:-}" ] && [ -f "$TG_COMPOSE_ENV_FILE" ]; then
    args="$args --env-file $TG_COMPOSE_ENV_FILE"
  fi
  printf '%s' "$args"
}

tg_export_endpoints() {
  # $1 = host|container
  if [ "$1" = "container" ]; then
    export DATABASE_URL="postgresql+asyncpg://${TG_DB_CREDS}@postgres:5432/tatkal"
    export REDIS_URL="redis://redis:6379/0"
    export BOOKING_URL="http://booking-api:8000"
    export QUEUE_URL="http://queue-service:8001"
    export BOT_URL="http://bot-detector:8002"
    export PAYMENT_URL="http://payment-mock:8003"
    export WEB_URL="http://web:8080"
    export ES_URL="http://elasticsearch:9200"
    export KIBANA_URL="http://kibana:5601"
  else
    export DATABASE_URL="postgresql+asyncpg://${TG_DB_CREDS}@localhost:55432/tatkal"
    export REDIS_URL="redis://localhost:56379/0"
    # Only web (8080) and booking-api (18000, gate only) are published (plan §0.3).
    export BOOKING_URL="http://localhost:18000"
    export QUEUE_URL="http://localhost:8080/api/queue"
    export BOT_URL=""
    export PAYMENT_URL=""
    export WEB_URL="http://localhost:8080"
    export ES_URL="http://localhost:9200"
    export KIBANA_URL="http://localhost:5601"
  fi
}

tg_compose_up() {
  local project="$1"
  shift
  # shellcheck disable=SC2046
  docker compose -p "$project" $(tg_compose_env_args) $(tg_compose_files "$@") up -d --wait
  if [ "${TG_IN_CONTAINER:-0}" = "1" ]; then
    docker network connect "${project}_default" "$TG_SELF_CONTAINER" 2>/dev/null || true
    tg_export_endpoints container
  else
    tg_export_endpoints host
  fi
}

tg_compose_down() {
  local project="$1"
  if [ "${TG_IN_CONTAINER:-0}" = "1" ]; then
    docker network disconnect "${project}_default" "$TG_SELF_CONTAINER" 2>/dev/null || true
  fi
  docker compose -p "$project" down -v --remove-orphans >/dev/null 2>&1 || true
}
