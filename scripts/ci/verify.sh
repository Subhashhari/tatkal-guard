#!/usr/bin/env bash
set -euo pipefail
# Stage: post-deploy verification (plan M16). Runs tatkal_ops.verify_release as a Job.
#   IMAGE_TAG / MODEL_TAG (default: git SHA), DEPLOY_STARTED_AT (ISO-8601, set by deploy.sh),
#   MAX_ERROR_RATE (default 0.02).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/ansible.sh
. "$(dirname "$0")/lib/ansible.sh"
cd "$TG_ROOT"
IMAGE_TAG="${IMAGE_TAG:-$(tg_git_sha)}"
MODEL_TAG="${MODEL_TAG:-$IMAGE_TAG}"
started="${DEPLOY_STARTED_AT:-}"
if [ -z "$started" ] && [ -f reports/deploy-started-at ]; then
  started="$(cat reports/deploy-started-at)"
fi
tg_ansible_collections
cd deploy/ansible
uv run ansible-playbook playbooks/verify.yml -e "image_tag=$IMAGE_TAG" -e "model_tag=$MODEL_TAG" \
  -e "deploy_started_at=$started"
