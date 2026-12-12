#!/usr/bin/env bash
set -euo pipefail
# Jenkins post { failure } after a deploy started (plan M16): put every service back on the
# previous release's pod template (app_previous / model_previous in ConfigMap
# tatkalguard-release) and log rollback_triggered.
#   ROLLBACK_REASON (default: "post-deploy verification failed")
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/ansible.sh
. "$(dirname "$0")/lib/ansible.sh"
cd "$TG_ROOT"
# Passed as an env var: `-e key=value` would cut the reason at its first space.
ROLLBACK_REASON="${ROLLBACK_REASON:-post-deploy verification failed}"
export ROLLBACK_REASON
tg_ansible_collections
cd deploy/ansible
tg_log "rollback: $ROLLBACK_REASON"
uv run ansible-playbook playbooks/rollback.yml
