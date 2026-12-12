#!/usr/bin/env bash
set -euo pipefail
# Ansible environment shared by CI scripts. Settings are passed as environment variables because
# Ansible ignores ansible.cfg in a world-writable directory (e.g. a repo on a Windows drive
# mounted into WSL), and this keeps behaviour identical on every machine.
TG_ANSIBLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../deploy/ansible" && pwd)"
export ANSIBLE_CONFIG="$TG_ANSIBLE_DIR/ansible.cfg"
export ANSIBLE_ROLES_PATH="$TG_ANSIBLE_DIR/roles"
export ANSIBLE_COLLECTIONS_PATH="$TG_ANSIBLE_DIR/collections"
export ANSIBLE_INVENTORY="$TG_ANSIBLE_DIR/inventory/hosts.yml"
export ANSIBLE_RETRY_FILES_ENABLED=False
export ANSIBLE_PYTHON_INTERPRETER=auto_silent

tg_ansible_collections() {
  if [ ! -d "$ANSIBLE_COLLECTIONS_PATH/ansible_collections/kubernetes/core" ]; then
    uv run ansible-galaxy collection install -r "$TG_ANSIBLE_DIR/requirements.yml" \
      -p "$ANSIBLE_COLLECTIONS_PATH" >/dev/null
  fi
}
