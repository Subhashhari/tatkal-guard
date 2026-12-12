#!/usr/bin/env bash
set -euo pipefail
# Jenkins post { success / unstable } on main once a deploy was verified (plan M16):
# log release_deployed (previous -> current), then promote or reject the model.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
IMAGE_TAG="${IMAGE_TAG:-$(tg_git_sha)}"
MODEL_TAG="${MODEL_TAG:-$IMAGE_TAG}"
export IMAGE_TAG MODEL_TAG
previous="$(kubectl --context "${K8S_CONTEXT:-kind-tatkalguard}" -n tatkalguard get configmap \
  tatkalguard-release -o jsonpath='{.data.app_previous}' 2>/dev/null || true)"
bash scripts/ci/event.sh release_deployed --from "$previous" --to "$IMAGE_TAG" --model "$MODEL_TAG"
bash scripts/ci/promote-model.sh
