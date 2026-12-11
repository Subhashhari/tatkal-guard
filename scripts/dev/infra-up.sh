#!/usr/bin/env bash
set -euo pipefail
# Start Vault + Jenkins (plan M12, D17) on the tg-infra network, bootstrap/unseal Vault, and give
# Jenkins the AppRole credentials. Secrets live in ~/.tatkalguard (outside the repo).
#   Jenkins: http://localhost:8090  (admin password in ~/.tatkalguard/jenkins-admin.env)
#   Vault:   http://127.0.0.1:8200
# Optional env: TG_REPO_URL (default: git remote origin), REGISTRY (e.g. docker.io/<user>;
#               remembered in ~/.tatkalguard/infra.env, so later runs need not repeat it),
#               DOCKERHUB_USERNAME / DOCKERHUB_TOKEN (seeded into Vault on first run).
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
cd "$TG_ROOT"
tg_load_versions
SECRETS_DIR="${TG_SECRETS_DIR:-$HOME/.tatkalguard}"
mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"
COMPOSE="docker compose -f infra/jenkins/docker-compose.yml --env-file deploy/versions.env"

ADMIN_ENV="$SECRETS_DIR/jenkins-admin.env"
if [ ! -f "$ADMIN_ENV" ]; then
  umask 077
  printf 'JENKINS_ADMIN_PASSWORD=%s\n' "$(od -An -N18 -tx1 /dev/urandom | tr -d ' \n')" > "$ADMIN_ENV"
  tg_log "infra: generated Jenkins admin password in $ADMIN_ENV"
fi
set -a
# shellcheck source=/dev/null
. "$ADMIN_ENV"
set +a

tg_log "infra: building Jenkins image"
docker build -q -f infra/jenkins/Dockerfile -t tatkalguard-jenkins:local \
  --build-arg "JENKINS_IMAGE=$JENKINS_IMAGE" --build-arg "UV_IMAGE=ghcr.io/astral-sh/uv:$UV_VERSION" \
  --build-arg "KIND_VERSION=$KIND_VERSION" --build-arg "KUBECTL_VERSION=$KUBECTL_VERSION" \
  --build-arg "VAULT_CLI_VERSION=$VAULT_CLI_VERSION" --build-arg "TRIVY_VERSION=$TRIVY_VERSION" \
  --build-arg "GITLEAKS_VERSION=$GITLEAKS_VERSION" --build-arg "HADOLINT_VERSION=$HADOLINT_VERSION" \
  --build-arg "KUBECONFORM_VERSION=$KUBECONFORM_VERSION" \
  --build-arg "SHELLCHECK_VERSION=$SHELLCHECK_VERSION" . >/dev/null

tg_log "infra: starting Vault"
$COMPOSE up -d vault
for _ in $(seq 1 30); do
  docker exec tg-vault vault status -address=http://127.0.0.1:8200 >/dev/null 2>&1 && break
  # exit code 2 = sealed but reachable
  [ "$(docker exec tg-vault sh -c 'vault status -address=http://127.0.0.1:8200 >/dev/null 2>&1; echo $?')" = "2" ] && break
  sleep 1
done
bash infra/vault/bootstrap.sh

set -a
# shellcheck source=/dev/null
. "$SECRETS_DIR/jenkins.env"
set +a
export TG_REPO_URL="${TG_REPO_URL:-$(git remote get-url origin 2>/dev/null || true)}"
# Remember REGISTRY: a later plain `make infra-up` must not silently switch Jenkins back to
# "local" (images would then never reach Docker Hub and the cluster could not pull them).
INFRA_ENV="$SECRETS_DIR/infra.env"
if [ -n "${REGISTRY:-}" ]; then
  (umask 077 && printf 'REGISTRY=%s\n' "$REGISTRY" > "$INFRA_ENV")
elif [ -f "$INFRA_ENV" ]; then
  # shellcheck source=/dev/null
  . "$INFRA_ENV"
fi
export REGISTRY="${REGISTRY:-local}"

tg_log "infra: starting Jenkins (repo $TG_REPO_URL, registry $REGISTRY)"
$COMPOSE up -d --wait jenkins

if docker network inspect kind >/dev/null 2>&1; then
  docker network connect kind tg-jenkins 2>/dev/null || true
  if command -v kind >/dev/null 2>&1 && kind get clusters 2>/dev/null | grep -qx tatkalguard; then
    kind get kubeconfig --internal --name tatkalguard \
      | docker exec -i tg-jenkins sh -c 'mkdir -p ~/.kube && cat > ~/.kube/config'
    tg_log "infra: Jenkins can reach the kind cluster (internal kubeconfig installed)"
  fi
else
  tg_log "infra: kind network not found; run 'make cluster-up' then re-run infra-up.sh (M13)"
fi
echo "Jenkins: http://localhost:8090  (user admin, password in $ADMIN_ENV)"
echo "Vault:   http://127.0.0.1:8200  (root token in $SECRETS_DIR/vault-init.json)"
