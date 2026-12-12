#!/usr/bin/env bash
set -euo pipefail
# Stage 2c: Dockerfiles, YAML, Ansible, shell scripts and infra pytest suite.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
mkdir -p reports

dockerfiles="$(git ls-files '*Dockerfile*')"
if [ -n "$dockerfiles" ]; then
  tg_log "hadolint"
  # shellcheck disable=SC2086
  hadolint $dockerfiles
fi

tg_log "yamllint"
uv run yamllint -s .

if [ -d deploy/ansible/playbooks ]; then
  # shellcheck source=lib/ansible.sh
  . "$(dirname "$0")/lib/ansible.sh"
  tg_ansible_collections
  tg_log "ansible-lint + syntax-check"
  (cd deploy/ansible && uv run ansible-lint --offline -c "$TG_ROOT/.ansible-lint" playbooks roles)
  for pb in deploy/ansible/playbooks/*.yml; do
    (cd deploy/ansible && uv run ansible-playbook --syntax-check "playbooks/$(basename "$pb")" >/dev/null)
  done
fi

tg_log "shellcheck"
# shellcheck disable=SC2046
shellcheck -x $(git ls-files '*.sh')

tg_log "pytest -m infra"
uv run pytest -m infra tests/infra -q -p no:cacheprovider --junitxml=reports/infra.xml
