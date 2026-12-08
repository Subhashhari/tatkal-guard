#!/usr/bin/env bash
set -euo pipefail
# Rollback demo (plan M16): commit a release that makes booking-api fail 30 % of bookings.
# CI stays green (the compose stacks do not read this setting), Jenkins deploys it, the
# post-deploy verification sees the 5xx rate and the pipeline rolls back automatically.
#   bash scripts/demo/break_release.sh          # commit the breaking change on main
#   git push origin main                        # (you) trigger Jenkins
#   bash scripts/demo/break_release.sh --undo   # revert it afterwards (then push again)
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
cd "$TG_ROOT"
FILE=deploy/ansible/inventory/group_vars/all/services.yml
SUBJECT="demo: break booking-api (CHAOS_ERROR_RATE 0.3)"

if [ "$(git rev-parse --abbrev-ref HEAD)" != "main" ]; then
  echo "break_release: run this on main" >&2
  exit 1
fi
if [ -n "$(git status --porcelain)" ]; then
  echo "break_release: commit or stash your changes first" >&2
  exit 1
fi

if [ "${1:-}" = "--undo" ]; then
  commit="$(git log --format=%H --grep="^$SUBJECT\$" -n 1)"
  if [ -z "$commit" ]; then
    echo "break_release: no '$SUBJECT' commit to revert" >&2
    exit 1
  fi
  git revert --no-edit "$commit"
  tg_log "break_release: reverted ${commit:0:7}; push main to deploy the fix"
  exit 0
fi

# Only booking-api has CHAOS_ERROR_RATE (plan §5.7); the edit is checked before committing.
sed 's/^      CHAOS_ERROR_RATE: "0.0"$/      CHAOS_ERROR_RATE: "0.3"/' "$FILE" > "$FILE.tmp"
mv "$FILE.tmp" "$FILE"
if ! grep -q '^      CHAOS_ERROR_RATE: "0.3"$' "$FILE"; then
  git checkout -- "$FILE"
  echo "break_release: CHAOS_ERROR_RATE not found in $FILE" >&2
  exit 1
fi
git commit -q -m "$SUBJECT" -- "$FILE"
tg_log "break_release: committed $(git rev-parse --short HEAD). Push main to let Jenkins deploy,"
tg_log "verify (fails on the 5xx rate) and roll back. Undo later with --undo."
