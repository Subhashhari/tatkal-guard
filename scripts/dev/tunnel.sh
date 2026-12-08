#!/usr/bin/env bash
set -euo pipefail
# Expose Jenkins (:8090) to GitHub through ngrok and print the webhook URL (plan M12, R1).
# The free-plan URL changes whenever ngrok restarts: update the GitHub webhook each time.
if ! command -v ngrok >/dev/null 2>&1; then
  echo "ngrok is not installed (macOS: brew install ngrok; WSL2: see docs/runbook.md)" >&2
  exit 1
fi
if ! ngrok config check >/dev/null 2>&1; then
  echo "ngrok is not authenticated: run 'ngrok config add-authtoken <token>'" >&2
  exit 1
fi
ngrok http 8090 --log=stdout >/tmp/tatkalguard-ngrok.log 2>&1 &
NGROK_PID=$!
trap 'kill $NGROK_PID 2>/dev/null || true' INT TERM
url=""
for _ in $(seq 1 30); do
  url="$(curl -fs http://127.0.0.1:4040/api/tunnels 2>/dev/null \
    | sed -n 's/.*"public_url":"\(https:[^"]*\)".*/\1/p' | head -1)"
  [ -n "$url" ] && break
  sleep 1
done
if [ -z "$url" ]; then
  echo "could not read the ngrok URL; see /tmp/tatkalguard-ngrok.log" >&2
  exit 1
fi
echo "GitHub webhook URL: $url/github-webhook/"
echo "(content type application/json, 'Just the push event'). Ctrl-C stops the tunnel."
wait "$NGROK_PID"
