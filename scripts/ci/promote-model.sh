#!/usr/bin/env bash
set -euo pipefail
# Jenkins post { success / unstable } on main, after verification passed (plan M16, §2.6).
#   MODEL_STATUS=candidate: point :champion at bot-model:$MODEL_TAG, log model_promoted.
#   MODEL_STATUS=rejected:  keep the champion, log model_rejected with the gate failures.
# A rolled-back release never reaches this script, so it never promotes its model.
#   REGISTRY (default local), MODEL_TAG, IMAGE_TAG / GIT_SHA, ml/artifacts/gate.json.
#   TG_EVENT_SCRIPT / TG_GATE_JSON override scripts/ci/event.sh / ml/artifacts/gate.json (tests).
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
cd "$TG_ROOT"
REGISTRY="${REGISTRY:-local}"
STATUS="${MODEL_STATUS:?MODEL_STATUS must be candidate or rejected}"
IMAGE_TAG="${IMAGE_TAG:-$(tg_git_sha)}"
EVENT="${TG_EVENT_SCRIPT:-scripts/ci/event.sh}"
GATE_JSON="${TG_GATE_JSON:-ml/artifacts/gate.json}"
REPO="$REGISTRY/tatkalguard-bot-model"

case "$STATUS" in
  candidate)
    MODEL_TAG="${MODEL_TAG:-$IMAGE_TAG}"
    if [ "$REGISTRY" = "local" ]; then
      docker tag "$REPO:$MODEL_TAG" "$REPO:champion"
    else
      # Retag in the registry without pulling (keeps both platforms of the manifest list).
      docker buildx imagetools create -t "$REPO:champion" "$REPO:$MODEL_TAG"
    fi
    tg_log "promote-model: $REPO:champion -> $MODEL_TAG"
    bash "$EVENT" model_promoted --to "$IMAGE_TAG" --model "$MODEL_TAG"
    ;;
  rejected)
    set --
    if [ -f "$GATE_JSON" ]; then
      while IFS= read -r reason; do
        if [ -n "$reason" ]; then set -- "$@" --reason "$reason"; fi
      done <<EOF
$(uv run --no-sync python -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1])).get("failures", [])))' "$GATE_JSON")
EOF
    fi
    if [ "$#" -eq 0 ]; then
      set -- --reason "quality gate failed"
    fi
    tg_log "promote-model: candidate $IMAGE_TAG rejected; champion ${MODEL_TAG:-unchanged} kept"
    bash "$EVENT" model_rejected --to "$IMAGE_TAG" --model "${MODEL_TAG:-}" "$@"
    ;;
  *)
    echo "promote-model: MODEL_STATUS must be candidate or rejected, got '$STATUS'" >&2
    exit 2
    ;;
esac
