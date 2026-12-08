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
  uv run ansible-playbook playbooks/bootstrap.yml
fi
uv run ansible-playbook playbooks/deploy.yml -e "image_tag=$IMAGE_TAG" -e "model_tag=$MODEL_TAG"
