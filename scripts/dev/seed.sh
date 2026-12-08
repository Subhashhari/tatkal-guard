#!/usr/bin/env bash
set -euo pipefail
# Create a demo train on the local dev stack. Usage: seed.sh [train_id] [seats] [opens_in_s]
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
# shellcheck source=../ci/lib/stack.sh
. "$(dirname "$0")/../ci/lib/stack.sh"
tg_stack_env
TRAIN_ID="${1:-DEMO-$(date +%H%M%S)}"
SEATS="${2:-100}"
OPENS_IN="${3:-60}"
uv run python - "$TRAIN_ID" "$SEATS" "$OPENS_IN" <<'PY'
import datetime as dt
import json
import os
import sys
import urllib.request

train_id, seats, opens_in = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
now = dt.datetime.now(dt.UTC)
body = {
    "id": train_id,
    "name": "Rajdhani Express (demo)",
    "journey_date": (now + dt.timedelta(days=1)).date().isoformat(),
    "tatkal_opens_at": (now + dt.timedelta(seconds=opens_in)).isoformat(),
    "fare_paise": 145000,
    "total_seats": seats,
}
req = urllib.request.Request(
    "http://localhost:8080/api/booking/v1/admin/trains",
    data=json.dumps(body).encode(),
    headers={"Content-Type": "application/json", "X-Admin-Key": os.environ["ADMIN_API_KEY"]},
    method="POST",
)
with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - fixed localhost URL
    print(resp.status, resp.read().decode())
PY
