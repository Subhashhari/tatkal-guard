#!/bin/sh
# Write version.json for the UI release footer (runs at image build time inside nginx:alpine).
# Usage: GIT_SHA=<sha> RELEASE_BANNER=<text> write-version.sh <output-file>
# shellcheck disable=SC3040
set -euo pipefail

out="$1"
banner="$(printf '%s' "${RELEASE_BANNER:-}" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"
printf '{"git_sha":"%s","release_banner":"%s"}\n' "${GIT_SHA:-dev}" "$banner" > "$out"
