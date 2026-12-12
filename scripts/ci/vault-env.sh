#!/usr/bin/env bash
set -euo pipefail
# Source this file: logs in to Vault with the Jenkins AppRole (VAULT_ROLE_ID / VAULT_SECRET_ID
# from Jenkins credentials) and exports a short-lived VAULT_TOKEN (plan M12).
#   tg_vault_read <path> <field>   e.g. tg_vault_read tatkalguard/dockerhub username
export VAULT_ADDR="${VAULT_ADDR:-http://127.0.0.1:8200}"

tg_vault_login() {
  if [ -n "${VAULT_TOKEN:-}" ]; then
    return 0
  fi
  : "${VAULT_ROLE_ID:?VAULT_ROLE_ID is required (Jenkins credential vault-role-id)}"
  : "${VAULT_SECRET_ID:?VAULT_SECRET_ID is required (Jenkins credential vault-secret-id)}"
  VAULT_TOKEN="$(vault write -field=token auth/approle/login \
    role_id="$VAULT_ROLE_ID" secret_id="$VAULT_SECRET_ID")"
  export VAULT_TOKEN
}

tg_vault_read() {
  tg_vault_login
  vault kv get -field="$2" "secret/$1"
}
