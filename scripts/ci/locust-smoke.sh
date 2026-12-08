#!/usr/bin/env bash
set -euo pipefail
# Locust smoke (plan M10): 100 simulated users for 60 s against the full compose stack.
# Asserts: failure ratio < 1 % (expected 403/409/425/429 count as success), >= 1 confirmed
# booking, >= 1 bot blocked, and >= 90 % of bot_blocked log events carry a bot sim_actor.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/compose.sh
. "$(dirname "$0")/lib/compose.sh"
# shellcheck source=lib/stack.sh
. "$(dirname "$0")/lib/stack.sh"
cd "$TG_ROOT"
mkdir -p reports
tg_stack_env

PROJECT="${TG_PROJECT:-tg-ci-sim}"
USERS="${SMOKE_USERS:-100}"
DURATION="${SMOKE_DURATION:-60s}"
if [ "${TG_REUSE_STACK:-0}" = "1" ]; then
  tg_export_endpoints "$([ "${TG_IN_CONTAINER:-0}" = "1" ] && echo container || echo host)"
else
  if [ "${TG_KEEP_STACK:-0}" != "1" ]; then
    trap 'tg_compose_down "$PROJECT"' EXIT
  fi
  tg_compose_down "$PROJECT"
  tg_compose_up "$PROJECT" deploy/compose/docker-compose.yml deploy/compose/docker-compose.e2e.yml
fi

TRAIN_ID="SIM-$(date +%H%M%S)"
WEB_URL="$WEB_URL" uv run python - "$TRAIN_ID" <<'PY'
import datetime as dt, json, os, sys, urllib.request
now = dt.datetime.now(dt.UTC)
body = {"id": sys.argv[1], "name": "Simulator Express", "journey_date": (now + dt.timedelta(days=1)).date().isoformat(),
        "tatkal_opens_at": (now - dt.timedelta(seconds=5)).isoformat(), "fare_paise": 99000, "total_seats": 2000}
req = urllib.request.Request(os.environ["WEB_URL"] + "/api/booking/v1/admin/trains", data=json.dumps(body).encode(),
                             headers={"Content-Type": "application/json", "X-Admin-Key": os.environ["ADMIN_API_KEY"]}, method="POST")
urllib.request.urlopen(req, timeout=10).read()  # noqa: S310 - fixed stack URL
PY

tg_log "locust: $USERS users for $DURATION on $TRAIN_ID"
TARGET_TRAIN_ID="$TRAIN_ID" SIM_REPORT=reports/locust-smoke.json SIM_SEED=7 \
  uv run locust -f simulator/src/tatkal_sim/locustfile.py --headless \
  -u "$USERS" -r 20 -t "$DURATION" --host "$WEB_URL" --only-summary \
  --csv reports/locust --exit-code-on-error 0

docker compose -p "$PROJECT" logs --no-color booking-api 2>/dev/null \
  | grep '"event": "bot_blocked"' > reports/bot_blocked.log || true

uv run python - <<'PY'
import json, sys
report = json.load(open("reports/locust-smoke.json"))
outcomes = report["outcomes"]
confirmed = sum(v for k, v in outcomes.items() if k.endswith(":confirmed"))
blocked = sum(v for k, v in outcomes.items() if k.endswith(":bot_blocked"))
actors = []
for line in open("reports/bot_blocked.log", encoding="utf-8"):
    start = line.find("{")
    if start >= 0:
        actors.append(json.loads(line[start:]).get("sim_actor", ""))
bot_share = sum(1 for a in actors if a.endswith("bot")) / len(actors) if actors else 0.0
report.update({"confirmed": confirmed, "bot_blocked": blocked,
               "bot_blocked_log_events": len(actors), "bot_blocked_bot_share": round(bot_share, 3)})
json.dump(report, open("reports/locust-smoke.json", "w"), indent=2)
print(json.dumps(report, indent=2))
problems = []
if report["failure_ratio"] >= 0.01: problems.append(f"failure ratio {report['failure_ratio']:.3%} >= 1%")
if confirmed < 1: problems.append("no booking confirmed")
if blocked < 1: problems.append("no bot blocked")
if actors and bot_share < 0.9: problems.append(f"only {bot_share:.0%} of bot_blocked events were bots")
if problems:
    sys.exit("locust smoke FAILED: " + "; ".join(problems))
print("locust smoke passed")
PY
