#!/usr/bin/env bash
set -euo pipefail
# Zero-downtime probe (plan M13): hit /version.json and /api/booking/v1/trains every 100 ms and
# count non-2xx answers. Runs until DURATION_S elapses or until the file named by STOP_FILE
# exists. Failures only count once the app has answered successfully at least once (the very
# first deploy starts from nothing). Exits 1 if any counted request failed.
APP_URL="${APP_URL:-http://localhost:8088}"
DURATION_S="${DURATION_S:-600}"
STOP_FILE="${STOP_FILE:-}"
ok=0
fail=0
seen_up=0
versions=""
start="$(date +%s)"
while :; do
  now="$(date +%s)"
  [ $((now - start)) -ge "$DURATION_S" ] && break
  [ -n "$STOP_FILE" ] && [ -f "$STOP_FILE" ] && break
  for path in /version.json /api/booking/v1/trains; do
    code="$(curl -s -o /tmp/tg-probe.body -w '%{http_code}' --max-time 5 "$APP_URL$path" || echo 000)"
    case "$code" in
      2??) ok=$((ok + 1)); seen_up=1 ;;
      *)
        if [ "$seen_up" -eq 1 ]; then
          fail=$((fail + 1))
          echo "probe: $path -> $code" >&2
        fi
        ;;
    esac
    if [ "$path" = /version.json ]; then
      v="$(sed -n 's/.*"git_sha":"\([^"]*\)".*/\1/p' /tmp/tg-probe.body 2>/dev/null || true)"
      case " $versions " in *" $v "*) ;; *) [ -n "$v" ] && versions="$versions $v" ;; esac
    fi
  done
  sleep 0.1
done
echo "probe: $ok ok, $fail failed; versions seen:$versions"
[ "$fail" -eq 0 ]
