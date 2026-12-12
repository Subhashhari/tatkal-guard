#!/usr/bin/env bash
set -euo pipefail
# Delete the kind cluster (plan M13).
if kind get clusters 2>/dev/null | grep -qx tatkalguard; then
  kind delete cluster --name tatkalguard
else
  echo "cluster: tatkalguard does not exist"
fi
