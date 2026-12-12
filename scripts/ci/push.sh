#!/usr/bin/env bash
set -euo pipefail
# Stage 9: multi-arch push to Docker Hub (plan M12, D18).
#   ${REGISTRY}/tatkalguard-<svc>:${GIT_SHA} and :latest for every app image, plus
#   tatkalguard-bot-model:${GIT_SHA} when MODEL_STATUS=candidate (models never get :latest).
# PLATFORMS defaults to linux/amd64,linux/arm64; PLATFORMS= (empty) pushes native only.
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=vault-env.sh
. "$(dirname "$0")/vault-env.sh"
cd "$TG_ROOT"
tg_load_versions

SHA="$(tg_git_sha)"
DH_USER="$(tg_vault_read tatkalguard/dockerhub username)"
tg_vault_read tatkalguard/dockerhub token | docker login -u "$DH_USER" --password-stdin
if [ -z "${REGISTRY:-}" ] || [ "$REGISTRY" = "local" ]; then
  REGISTRY="docker.io/$DH_USER"
fi
PLATFORMS="${PLATFORMS-linux/amd64,linux/arm64}"
MODEL_STATUS="${MODEL_STATUS:-candidate}"

docker buildx inspect tg-multi >/dev/null 2>&1 \
  || docker buildx create --name tg-multi --driver docker-container >/dev/null

push() {
  # $1 image name, $2 Dockerfile, $3 "latest" to also tag :latest
  local ref="$REGISTRY/$1" platform_args=""
  if [ -n "$PLATFORMS" ]; then platform_args="--platform $PLATFORMS"; fi
  local tags="-t $ref:$SHA"
  if [ "$3" = "latest" ]; then tags="$tags -t $ref:latest"; fi
  tg_log "push: $ref:$SHA (${PLATFORMS:-native})"
  # shellcheck disable=SC2086
  docker buildx build --builder tg-multi $platform_args $tags --push \
    --cache-from "type=registry,ref=$ref:buildcache" \
    --cache-to "type=registry,ref=$ref:buildcache,mode=max" \
    --build-arg "GIT_SHA=$SHA" --build-arg "PYTHON_IMAGE=$PYTHON_IMAGE" \
    --build-arg "NGINX_IMAGE=$NGINX_IMAGE" --build-arg "BUSYBOX_IMAGE=$BUSYBOX_IMAGE" \
    --build-arg "UV_IMAGE=ghcr.io/astral-sh/uv:$UV_VERSION" \
    --build-arg "RELEASE_BANNER=${RELEASE_BANNER:-}" --build-arg "MODEL_VERSION=$SHA" \
    -f "$2" .
  if [ -n "$PLATFORMS" ]; then
    manifest="$(docker buildx imagetools inspect "$ref:$SHA")"
    for p in $(printf '%s' "$PLATFORMS" | tr ',' ' '); do
      printf '%s' "$manifest" | grep -q "$p" || { echo "push: $ref:$SHA lacks $p" >&2; exit 1; }
    done
  fi
}

push tatkalguard-booking-api services/booking-api/Dockerfile latest
push tatkalguard-queue-service services/queue-service/Dockerfile latest
push tatkalguard-bot-detector services/bot-detector/Dockerfile latest
push tatkalguard-payment-mock services/payment-mock/Dockerfile latest
push tatkalguard-web services/web/Dockerfile latest
push tatkalguard-simulator simulator/Dockerfile latest
push tatkalguard-ops tools/ops/Dockerfile latest
if [ "$MODEL_STATUS" = "candidate" ]; then
  push tatkalguard-bot-model ml/Dockerfile.model no-latest
fi
tg_log "push: done ($REGISTRY, $SHA)"
