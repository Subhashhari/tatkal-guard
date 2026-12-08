#!/usr/bin/env bash
set -euo pipefail
# Tatkal surge demo on Kubernetes (plan M14):
#   1. seed a train that opens in OPENS_IN_MIN minutes (ops image, admin API)
#   2. trigger the prescale-up CronJob by hand (HPA minReplicas -> surge minimum)
#   3. run Locust in the cluster as a Job with SURGE_USERS users for SURGE_DURATION
#   4. trigger prescale-down (HPA minReplicas -> base minimum) unless TG_KEEP_SURGE=1
# Watch it with:  kubectl -n tatkalguard get hpa -w      (and the Kibana dashboard, M15)
# Env: K8S_CONTEXT (kind-tatkalguard), SURGE_WINDOW (tatkal-ac), OPENS_IN_MIN (2),
#      SURGE_USERS (1000), SURGE_SPAWN_RATE (50), SURGE_DURATION (8m), SURGE_SEATS (2000).
# shellcheck source=../ci/lib/common.sh
. "$(dirname "$0")/../ci/lib/common.sh"

NS=tatkalguard
WINDOW="${SURGE_WINDOW:-tatkal-ac}"
OPENS_IN_MIN="${OPENS_IN_MIN:-2}"
USERS="${SURGE_USERS:-1000}"
SPAWN_RATE="${SURGE_SPAWN_RATE:-50}"
DURATION="${SURGE_DURATION:-8m}"
SEATS="${SURGE_SEATS:-2000}"
case "$DURATION" in
  *[0-9]m) ;;
  *) echo "surge: SURGE_DURATION must be whole minutes, e.g. 8m" >&2; exit 2 ;;
esac
RUN_ID="$(date +%H%M%S)"
TRAIN_ID="SURGE-$RUN_ID"
k() { kubectl --context "${K8S_CONTEXT:-kind-tatkalguard}" -n "$NS" "$@"; }

# The release's own images: the ops image from the prescale CronJob, the simulator beside it.
OPS_IMAGE="$(k get cronjob "prescale-up-$WINDOW" -o jsonpath='{.spec.jobTemplate.spec.template.spec.containers[0].image}')"
SIM_IMAGE="${OPS_IMAGE/tatkalguard-ops/tatkalguard-simulator}"
PULL_POLICY="$(k get cronjob "prescale-up-$WINDOW" -o jsonpath='{.spec.jobTemplate.spec.template.spec.containers[0].imagePullPolicy}')"
PULL_SECRETS=""
if k get cronjob "prescale-up-$WINDOW" -o jsonpath='{.spec.jobTemplate.spec.template.spec.imagePullSecrets}' | grep -q dockerhub-pull; then
  PULL_SECRETS='imagePullSecrets: [{name: dockerhub-pull}]'
fi

run_job() {
  # $1 job name, $2 image, $3 JSON args array, $4 extra env YAML (already indented), $5 timeout
  k apply -f - >/dev/null <<YAML
apiVersion: batch/v1
kind: Job
metadata:
  name: $1
  labels: {app.kubernetes.io/name: surge-demo, app.kubernetes.io/part-of: tatkalguard}
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 3600
  template:
    metadata:
      labels: {app.kubernetes.io/name: surge-demo}
    spec:
      restartPolicy: Never
      $PULL_SECRETS
      securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
      containers:
        - name: main
          image: "$2"
          imagePullPolicy: $PULL_POLICY
          args: $3
          env:
$4
          resources:
            requests: {cpu: 500m, memory: 256Mi}
            limits: {cpu: "2", memory: 1Gi}
          securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: ["ALL"]}}
YAML
  if ! k wait --for=condition=complete "job/$1" --timeout="$5" >/dev/null; then
    k logs "job/$1" --tail=50 || true
    echo "surge: job $1 did not complete" >&2
    return 1
  fi
  k logs "job/$1" --tail=30
}

prescale() {
  # $1 up|down
  local job="prescale-$1-manual-$RUN_ID"
  k create job "$job" --from="cronjob/prescale-$1-$WINDOW" >/dev/null
  k wait --for=condition=complete "job/$job" --timeout=120s >/dev/null
  tg_log "surge: prescale-$1 applied"
  k get hpa
}

tg_log "surge: seeding $TRAIN_ID ($SEATS seats, opens in $OPENS_IN_MIN min)"
run_job "seed-surge-$RUN_ID" "$OPS_IMAGE" \
  "[\"tatkal_ops.seed\", \"--admin-url\", \"http://booking-api:8000\", \"--train-id\", \"$TRAIN_ID\", \"--seats\", \"$SEATS\", \"--opens-in-s\", \"$((OPENS_IN_MIN * 60))\"]" \
  "            - {name: ADMIN_API_KEY, valueFrom: {secretKeyRef: {name: tatkalguard-app, key: admin_api_key}}}" \
  120s

prescale up
k rollout status deployment/booking-api --timeout=180s

tg_log "surge: Locust with $USERS users (spawn $SPAWN_RATE/s) for $DURATION against $TRAIN_ID"
run_job "locust-surge-$RUN_ID" "$SIM_IMAGE" \
  "[\"--headless\", \"-u\", \"$USERS\", \"-r\", \"$SPAWN_RATE\", \"-t\", \"$DURATION\", \"--host\", \"http://web:8080\", \"--only-summary\", \"--exit-code-on-error\", \"0\"]" \
  "            - {name: TARGET_TRAIN_ID, value: \"$TRAIN_ID\"}" \
  "$((${DURATION%m} * 60 + 300))s"

k get hpa
if [ "${TG_KEEP_SURGE:-0}" = "1" ]; then
  tg_log "surge: TG_KEEP_SURGE=1, leaving the surge minimums in place"
else
  prescale down
fi
