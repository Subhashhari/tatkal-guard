#!/usr/bin/env bash
set -euo pipefail
# Unseal Vault after a restart, using the unseal key in ~/.tatkalguard/vault-init.json.
SECRETS_DIR="${TG_SECRETS_DIR:-$HOME/.tatkalguard}"
INIT_FILE="$SECRETS_DIR/vault-init.json"
CONTAINER="${TG_VAULT_CONTAINER:-tg-vault}"

if [ ! -f "$INIT_FILE" ]; then
  echo "unseal: $INIT_FILE not found (run infra/vault/bootstrap.sh first)" >&2
  exit 1
fi
PY=python3
"$PY" -c 'import sys' >/dev/null 2>&1 || PY=python   # Windows: python3 is only a Store stub
read_json() { "$PY" -c "import json,sys; print(json.load(sys.stdin)$1)"; }

status_json="$(docker exec -e VAULT_ADDR=http://127.0.0.1:8200 "$CONTAINER" vault status -format=json 2>/dev/null || true)"
sealed="$(printf '%s' "$status_json" | read_json "['sealed']" 2>/dev/null || echo True)"
if [ "$sealed" = "False" ]; then
  echo "vault: already unsealed"
  exit 0
fi
key="$(read_json "['unseal_keys_b64'][0]" < "$INIT_FILE")"
docker exec -e VAULT_ADDR=http://127.0.0.1:8200 "$CONTAINER" vault operator unseal "$key" >/dev/null
echo "vault: unsealed"
