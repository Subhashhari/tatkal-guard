#!/usr/bin/env bash
set -euo pipefail
# Stage: deploy the release to Kubernetes with Ansible (plan M13).
#   IMAGE_TAG (default: git SHA), MODEL_TAG (default: IMAGE_TAG), REGISTRY (default: local).
# With REGISTRY=local the images are loaded into the kind nodes first (no registry needed).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
IMAGE_TAG="${IMAGE_TAG:-$(tg_git_sha)}"
MODEL_TAG="${MODEL_TAG:-$IMAGE_TAG}"
REGISTRY="${REGISTRY:-local}"
export IMAGE_TAG MODEL_TAG REGISTRY
# verify.sh measures the new release's error rate from this moment on (plan M16 step f).
mkdir -p reports
date -u +%Y-%m-%dT%H:%M:%SZ > reports/deploy-started-at

if [ "$REGISTRY" = "local" ]; then
  for svc in booking-api queue-service bot-detector payment-mock web ops simulator; do
    tg_log "deploy: loading $REGISTRY/tatkalguard-$svc:$IMAGE_TAG into kind"
    kind load docker-image --name tatkalguard --nodes tatkalguard-worker,tatkalguard-worker2 \
      "$REGISTRY/tatkalguard-$svc:$IMAGE_TAG"
  done
  kind load docker-image --name tatkalguard --nodes tatkalguard-worker,tatkalguard-worker2 \
    "$REGISTRY/tatkalguard-bot-model:$MODEL_TAG"
fi

# shellcheck source=lib/ansible.sh
. "$(dirname "$0")/lib/ansible.sh"
tg_ansible_collections
cd deploy/ansible
if [ "${TG_BOOTSTRAP:-0}" = "1" ]; then
  # TG_OBSERVABILITY=0 skips the ELK stack (about 4 GiB of memory).
  uv run ansible-playbook playbooks/bootstrap.yml -e "with_observability=$([ "${TG_OBSERVABILITY:-1}" = "0" ] && echo false || echo true)"
fi
uv run ansible-playbook playbooks/deploy.yml -e "image_tag=$IMAGE_TAG" -e "model_tag=$MODEL_TAG"

if [ "$REGISTRY" = "local" ] && [ "${TG_KEEP_NODE_IMAGES:-0}" != "1" ]; then
  # Keep the kind nodes' disk bounded: only the current and previous release (rollback needs
  # them) stay loaded. Images pushed to a registry are pulled on demand, so this is local-only.
  keep=" $(kubectl --context "${K8S_CONTEXT:-kind-tatkalguard}" -n tatkalguard get configmap \
    tatkalguard-release -o jsonpath='{.data.app_current} {.data.app_previous} {.data.model_current} {.data.model_previous}') "
  for node in tatkalguard-worker tatkalguard-worker2; do
    for image in $(docker exec "$node" crictl images | awk '$1 ~ /\/tatkalguard-/ {print $1 ":" $2}'); do
      case "$keep" in
        *" ${image##*:} "*) ;;
        *) tg_log "deploy: removing $image from $node"
           docker exec "$node" crictl rmi "$image" >/dev/null || true ;;
      esac
    done
  done
fi
