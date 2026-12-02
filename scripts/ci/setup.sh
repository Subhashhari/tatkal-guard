#!/usr/bin/env bash
set -euo pipefail
# Stage 1: install the locked Python workspace (and Ansible collections once they exist).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
uv sync --frozen --all-packages
if [ -f deploy/ansible/requirements.yml ]; then
  uv run ansible-galaxy collection install -r deploy/ansible/requirements.yml -p deploy/ansible/collections
fi
