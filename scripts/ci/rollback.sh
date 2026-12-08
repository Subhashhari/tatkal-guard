#!/usr/bin/env bash
set -euo pipefail
# Jenkins post { failure } after a deploy started (plan M16): redeploy app_previous /
# model_previous from ConfigMap tatkalguard-release and log rollback_triggered.
#   ROLLBACK_REASON (default: "post-deploy verification failed")
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/ansible.sh
. "$(dirname "$0")/lib/ansible.sh"
cd "$TG_ROOT"
tg_ansible_collections
cd deploy/ansible
tg_log "rollback: ${ROLLBACK_REASON:-post-deploy verification failed}"
uv run ansible-playbook playbooks/rollback.yml \
  -e "rollback_reason=${ROLLBACK_REASON:-post-deploy verification failed}"
