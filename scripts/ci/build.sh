#!/usr/bin/env bash
set -euo pipefail
# Stage 5: build every image for the native architecture, tagged with the git SHA (plan M9, D18).
#   ${REGISTRY}/tatkalguard-<svc>:${GIT_SHA}
# The model image is built only when MODEL_STATUS=candidate (default) from ml/artifacts.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
tg_load_versions

SHA="$(tg_git_sha)"
REGISTRY="${REGISTRY:-local}"
MODEL_STATUS="${MODEL_STATUS:-candidate}"
BANNER="${RELEASE_BANNER:-}"

build() {
  # $1 image name, $2 Dockerfile
  tg_log "build: $REGISTRY/$1:$SHA"
  docker build -q -f "$2" \
    --build-arg "GIT_SHA=$SHA" \
    --build-arg "PYTHON_IMAGE=$PYTHON_IMAGE" \
    --build-arg "NGINX_IMAGE=$NGINX_IMAGE" \
    --build-arg "BUSYBOX_IMAGE=$BUSYBOX_IMAGE" \
    --build-arg "UV_IMAGE=ghcr.io/astral-sh/uv:$UV_VERSION" \
    --build-arg "RELEASE_BANNER=$BANNER" \
    -t "$REGISTRY/$1:$SHA" . >/dev/null
}

build tatkalguard-booking-api services/booking-api/Dockerfile
build tatkalguard-queue-service services/queue-service/Dockerfile
build tatkalguard-bot-detector services/bot-detector/Dockerfile
build tatkalguard-payment-mock services/payment-mock/Dockerfile
build tatkalguard-web services/web/Dockerfile
build tatkalguard-simulator simulator/Dockerfile
build tatkalguard-ops tools/ops/Dockerfile

if [ "$MODEL_STATUS" = "candidate" ]; then
  for f in model.joblib metadata.json metrics.json; do
    if [ ! -f "ml/artifacts/$f" ]; then
      echo "build: ml/artifacts/$f missing; run 'make ml-train' (scripts/ci/ml.sh) first" >&2
      exit 1
    fi
  done
  trained="$(sed -n 's/.*"model_version": *"\([^"]*\)".*/\1/p' ml/artifacts/metadata.json | head -n 1)"
  if [ "$trained" != "$SHA" ]; then
    # CI trains in the same build, so this only happens locally with old artifacts. The image
    # would claim a model it does not contain, and verify_release rejects that on Kubernetes.
    tg_log "build: WARNING ml/artifacts holds model $trained, not $SHA; run 'make ml-train'" \
      "(scripts/ci/ml.sh) before deploying this model image"
  fi
  tg_log "build: $REGISTRY/tatkalguard-bot-model:$SHA"
  docker build -q -f ml/Dockerfile.model --build-arg "MODEL_VERSION=$SHA" \
    --build-arg "BUSYBOX_IMAGE=$BUSYBOX_IMAGE" -t "$REGISTRY/tatkalguard-bot-model:$SHA" . >/dev/null
else
  tg_log "build: MODEL_STATUS=$MODEL_STATUS, model image not built (using MODEL_TAG=${MODEL_TAG:-?})"
fi
# Keep the local disk bounded: drop older tags of the release images built above (identified by
# the tatkalguard.project label and the $REGISTRY/tatkalguard- prefix) and dangling layers. The
# Jenkins image and the champion model image (MODEL_TAG, when the model was not rebuilt) are kept.
# Set TG_KEEP_OLD_IMAGES=1 to skip.
if [ "${TG_KEEP_OLD_IMAGES:-0}" != "1" ]; then
  keep_model="$REGISTRY/tatkalguard-bot-model:${MODEL_TAG:-$SHA}"
  old="$(docker images --filter "label=tatkalguard.project=tatkalguard" \
    --format '{{.Repository}}:{{.Tag}}' | grep "^$REGISTRY/tatkalguard-" | grep -v ":$SHA\$" \
    | grep -v ':<none>$' | grep -vxF "$keep_model" || true)"
  if [ -n "$old" ]; then
    tg_log "build: removing superseded images: $(printf '%s' "$old" | tr '\n' ' ')"
    # shellcheck disable=SC2086
    docker rmi $old >/dev/null 2>&1 || true
  fi
  docker image prune -f --filter "label=tatkalguard.project=tatkalguard" >/dev/null 2>&1 || true
fi
tg_log "build: done"
