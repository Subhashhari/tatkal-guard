#!/usr/bin/env bash
set -euo pipefail
# One-time (idempotent) Vault bootstrap (plan §5.8, M12). Runs the vault CLI inside the
# tg-vault container, so no host install is needed.
#   1. init (only if not initialised) -> ~/.tatkalguard/vault-init.json (mode 600, outside repo)
#   2. unseal
#   3. enable kv-v2 at secret/ and AppRole auth; write the jenkins + ansible policies/roles
#   4. seed secrets: random values for postgres/redis/app; Docker Hub from DOCKERHUB_USERNAME /
#      DOCKERHUB_TOKEN env vars or an interactive prompt (existing secrets are never overwritten)
#   5. write AppRole credentials to ~/.tatkalguard/{jenkins,ansible}.env (mode 600)

SECRETS_DIR="${TG_SECRETS_DIR:-$HOME/.tatkalguard}"
INIT_FILE="$SECRETS_DIR/vault-init.json"
CONTAINER="${TG_VAULT_CONTAINER:-tg-vault}"
mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"

v() { docker exec -i -e VAULT_ADDR=http://127.0.0.1:8200 ${VAULT_TOKEN:+-e VAULT_TOKEN="$VAULT_TOKEN"} "$CONTAINER" vault "$@"; }
PY=python3
"$PY" -c 'import sys' >/dev/null 2>&1 || PY=python   # Windows: python3 is only a Store stub
json_field() { "$PY" -c "import json,sys; print(json.load(sys.stdin)$1)"; }
rand_hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }

# ------------------------------------------------------------------ init + unseal
status_json="$(v status -format=json 2>/dev/null || true)"   # exits 2 while sealed
initialised="$(printf '%s' "$status_json" | json_field "['initialized']" 2>/dev/null || echo unknown)"
if [ "$initialised" = "unknown" ]; then
  echo "vault: cannot read status from $CONTAINER (is it running?)" >&2
  exit 1
fi
if [ "$initialised" != "True" ]; then
  echo "vault: initialising (1 key share, threshold 1)"
  v operator init -key-shares=1 -key-threshold=1 -format=json > "$INIT_FILE"
  chmod 600 "$INIT_FILE"
fi
if [ ! -f "$INIT_FILE" ]; then
  echo "vault is initialised but $INIT_FILE is missing; cannot unseal" >&2
  exit 1
fi
bash "$(dirname "$0")/unseal.sh"
VAULT_TOKEN="$(json_field "['root_token']" < "$INIT_FILE")"
export VAULT_TOKEN

# ------------------------------------------------------------------ engines, auth, policies
v secrets list -format=json | grep -q '"secret/"' || v secrets enable -path=secret kv-v2
v auth list -format=json | grep -q '"approle/"' || v auth enable approle
for p in jenkins ansible; do
  v policy write "$p" - < "$(dirname "$0")/policies/$p.hcl" >/dev/null
  v write "auth/approle/role/$p" token_policies="$p" token_ttl=30m token_max_ttl=2h \
    secret_id_ttl=0 >/dev/null
done

# ------------------------------------------------------------------ secrets
seed() {
  # $1 path, rest key=value; never overwrite an existing secret
  local path="$1"
  shift
  if v kv get "secret/$path" >/dev/null 2>&1; then
    echo "vault: secret/$path exists, kept"
  else
    v kv put "secret/$path" "$@" >/dev/null
    echo "vault: secret/$path created"
  fi
}
seed tatkalguard/postgres username=tatkal password="$(rand_hex 24)" database=tatkal
seed tatkalguard/redis password="$(rand_hex 24)"
seed tatkalguard/app admission_signing_key="$(rand_hex 64)" admin_api_key="$(rand_hex 24)"

if ! v kv get secret/tatkalguard/dockerhub >/dev/null 2>&1; then
  user="${DOCKERHUB_USERNAME:-}"
  token="${DOCKERHUB_TOKEN:-}"
  if [ -z "$user" ] && [ -t 0 ]; then
    printf 'Docker Hub username: '
    read -r user
    printf 'Docker Hub access token (input hidden): '
    stty -echo
    read -r token
    stty echo
    echo
  fi
  if [ -n "$user" ] && [ -n "$token" ]; then
    seed tatkalguard/dockerhub username="$user" token="$token"
  else
    echo "vault: Docker Hub credentials not provided; re-run with DOCKERHUB_USERNAME/DOCKERHUB_TOKEN" >&2
  fi
fi

# ------------------------------------------------------------------ AppRole credentials
for p in jenkins ansible; do
  role_id="$(v read -format=json "auth/approle/role/$p/role-id" | json_field "['data']['role_id']")"
  env_file="$SECRETS_DIR/$p.env"
  if [ ! -f "$env_file" ]; then
    secret_id="$(v write -format=json -f "auth/approle/role/$p/secret-id" | json_field "['data']['secret_id']")"
    umask 077
    printf 'VAULT_ROLE_ID=%s\nVAULT_SECRET_ID=%s\n' "$role_id" "$secret_id" > "$env_file"
    echo "vault: wrote $env_file"
  fi
done
echo "vault: bootstrap complete"
