#!/usr/bin/env bash
set -euo pipefail
# Create the kind cluster from deploy/kind/cluster.yaml (idempotent) and, if Jenkins is running,
# connect it to the kind network with an internal kubeconfig (plan M13).
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"
cd "$TG_ROOT"
tg_load_versions
if kind get clusters 2>/dev/null | grep -qx tatkalguard; then
  tg_log "cluster: tatkalguard already exists"
else
  kind create cluster --config deploy/kind/cluster.yaml --image "$KIND_NODE_IMAGE" --wait 120s
fi
if docker inspect tg-jenkins >/dev/null 2>&1; then
  docker network connect kind tg-jenkins 2>/dev/null || true
  kind get kubeconfig --internal --name tatkalguard \
    | docker exec -i -u jenkins tg-jenkins sh -c 'mkdir -p ~/.kube && cat > ~/.kube/config'
  tg_log "cluster: Jenkins connected to the kind network (internal kubeconfig installed)"
fi
kubectl --context kind-tatkalguard get nodes 2>/dev/null || true
