#!/usr/bin/env bash
set -euo pipefail
# Log a release event from inside the cluster (plan M16, D13), so it reaches ELK.
#   event.sh <event> [--from SHA] [--to SHA] [--model SHA] [--reason TEXT]...
#   events: release_deployed, rollback_triggered, model_promoted, model_rejected
# shellcheck source=lib/common.sh
. "$(dirname "$0")/lib/common.sh"
# shellcheck source=lib/ansible.sh
. "$(dirname "$0")/lib/ansible.sh"
cd "$TG_ROOT"
event="${1:?usage: event.sh <event> [--from SHA] [--to SHA] [--model SHA] [--reason TEXT]...}"
shift
from="" to="${IMAGE_TAG:-$(tg_git_sha)}" model="" reasons="[]"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --from) from="$2"; shift 2 ;;
    --to) to="$2"; shift 2 ;;
    --model) model="$2"; shift 2 ;;
    --reason)
      reasons="$(printf '%s' "$reasons" | uv run --no-sync python -c \
        'import json,sys; r=json.load(sys.stdin); r.append(sys.argv[1]); print(json.dumps(r))' "$2")"
      shift 2 ;;
    *) echo "event.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done
tg_ansible_collections
cd deploy/ansible
uv run ansible-playbook playbooks/event.yml -e "event=$event" -e "image_tag=$to" \
  -e "from_version=$from" -e "to_version=$to" -e "model_version=$model" \
  -e "{\"reasons\": $reasons}"
