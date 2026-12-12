#!/usr/bin/env bash
set -euo pipefail
# Print the git SHA of the current champion model (plan §2.6).
# Pulls $REGISTRY/tatkalguard-bot-model:champion and reads its tatkalguard.model_version label.
# Exit 3 when no champion exists (first ever build) or the label is missing.
REGISTRY="${REGISTRY:?REGISTRY must be set, e.g. docker.io/<namespace>}"
IMAGE="$REGISTRY/tatkalguard-bot-model:champion"

if ! docker pull -q "$IMAGE" >/dev/null 2>&1; then
  echo "model-resolve: no champion model at $IMAGE" >&2
  exit 3
fi
version="$(docker image inspect --format '{{ index .Config.Labels "tatkalguard.model_version" }}' "$IMAGE" 2>/dev/null || true)"
if [ -z "$version" ] || [ "$version" = "<no value>" ]; then
  echo "model-resolve: $IMAGE has no tatkalguard.model_version label" >&2
  exit 3
fi
printf '%s\n' "$version"
