#!/usr/bin/env bash
set -euo pipefail
# Expose Jenkins to GitHub through ngrok and print the webhook URL (plan M12, A15).
# ngrok runs as a container (tg-ngrok, official image pinned in deploy/versions.env) on the
# tg-infra network, so nothing is installed on the host and macOS and Windows behave the same.
#   bash scripts/dev/tunnel.sh          start (or restart) the tunnel and print the webhook URL
#   bash scripts/dev/tunnel.sh --stop   remove the tunnel
# The authtoken is read from ~/.tatkalguard/ngrok.env (NGROK_AUTHTOKEN=...). On first use, run
# with NGROK_AUTHTOKEN set in the environment and it is saved there (mode 600, outside the repo).
# Free ngrok accounts get one static dev domain, so the URL survives restarts: set the GitHub
# webhook once (re-check it only if you switch ngrok accounts).
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
cd "$TG_ROOT"
tg_load_versions
NAME=tg-ngrok
SECRETS_DIR="${TG_SECRETS_DIR:-$HOME/.tatkalguard}"
TOKEN_FILE="$SECRETS_DIR/ngrok.env"

docker rm -f "$NAME" >/dev/null 2>&1 || true
if [ "${1:-}" = "--stop" ]; then
  echo "tunnel: stopped"
  exit 0
fi

if [ ! -f "$TOKEN_FILE" ]; then
  if [ -z "${NGROK_AUTHTOKEN:-}" ]; then
    echo "tunnel: no ngrok authtoken. Copy it from https://dashboard.ngrok.com (Your Authtoken), then:" >&2
    echo "  NGROK_AUTHTOKEN=<token> bash scripts/dev/tunnel.sh" >&2
    exit 1
  fi
  mkdir -p "$SECRETS_DIR"
  chmod 700 "$SECRETS_DIR"
  (umask 077 && printf 'NGROK_AUTHTOKEN=%s\n' "$NGROK_AUTHTOKEN" > "$TOKEN_FILE")
  echo "tunnel: saved the authtoken to $TOKEN_FILE"
fi
if ! docker inspect tg-jenkins >/dev/null 2>&1; then
  echo "tunnel: Jenkins is not running; start it with 'make infra-up'" >&2
  exit 1
fi

env_file="$TOKEN_FILE"
if command -v cygpath >/dev/null 2>&1; then
  env_file="$(cygpath -w "$TOKEN_FILE")"   # Git Bash on Windows: docker.exe needs a Windows path
fi
docker image inspect "$NGROK_IMAGE" >/dev/null 2>&1 || docker pull -q "$NGROK_IMAGE" >/dev/null
docker run -d --name "$NAME" --restart unless-stopped --network tg-infra \
  --env-file "$env_file" "$NGROK_IMAGE" \
  http jenkins:8080 --log stdout --log-format logfmt >/dev/null

url=""
for _ in $(seq 1 30); do
  url="$(docker logs "$NAME" 2>&1 | sed -n 's/.*msg="started tunnel".*url=\(https:[^ ]*\).*/\1/p' | tail -1)"
  [ -n "$url" ] && break
  if [ "$(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null)" != "true" ]; then
    break
  fi
  sleep 1
done
if [ -z "$url" ]; then
  echo "tunnel: could not read the ngrok URL; last log lines:" >&2
  docker logs --tail 15 "$NAME" >&2 || true
  exit 1
fi
echo "GitHub webhook URL: $url/github-webhook/"
echo "(content type application/json, 'Just the push event'). Stop with: bash scripts/dev/tunnel.sh --stop"
