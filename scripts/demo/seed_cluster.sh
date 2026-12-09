#!/usr/bin/env bash
set -euo pipefail
# Create a demo train on the kind cluster through the Ingress (plan M17 demo script).
#   bash scripts/demo/seed_cluster.sh [train_id] [seats] [opens_in_s]
# Defaults: DEMO-<HHMMSS>, 20 seats, opens in 60 s. The admin key is read from the cluster's
# tatkalguard-app Secret (written there from Vault) and never printed.
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
cd "$TG_ROOT"
TRAIN_ID="${1:-DEMO-$(date +%H%M%S)}"
SEATS="${2:-20}"
OPENS_IN="${3:-60}"
APP_URL="${APP_URL:-http://localhost:8088}"
encoded="$(kubectl --context "${K8S_CONTEXT:-kind-tatkalguard}" -n tatkalguard get secret \
  tatkalguard-app -o jsonpath='{.data.admin_api_key}')"
ADMIN_API_KEY="$(uv run python -c 'import base64,sys; sys.stdout.write(base64.b64decode(sys.argv[1]).decode())' "$encoded")"
export ADMIN_API_KEY
uv run --package tatkal-ops python -m tatkal_ops.seed --admin-url "$APP_URL/api/booking" --train-id "$TRAIN_ID" \
  --seats "$SEATS" --opens-in-s "$OPENS_IN"
echo "open $APP_URL and pick $TRAIN_ID (booking opens in ${OPENS_IN} s)"
