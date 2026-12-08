#!/usr/bin/env bash
set -euo pipefail
# Stage 1: install the locked Python workspace (and Ansible collections once they exist).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
uv sync --frozen --all-packages
# shellcheck source=lib/ansible.sh
. "$(dirname "$0")/lib/ansible.sh"
tg_ansible_collections
