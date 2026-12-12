# TatkalGuard demo script

An ordered walk-through that shows every course requirement in
[rubric-traceability.md](rubric-traceability.md), with the command for each step and what
the audience should see. Planned length: about 30 minutes.

Each step lists:
* **Do**: what to run or click.
* **Expect**: what appears.
* **Covers**: the rubric rows it demonstrates (R1–R17, numbered as in
  [rubric-traceability.md](rubric-traceability.md)).

Numbers marked *(measured)* come from the runs on the Windows PC in December 2026. Re-measure
them during the rehearsal.

A pipeline run takes several minutes, so the demo starts a release early and shows other
features while Jenkins works.

---

## 0. Preparation (30 minutes before)

Close other heavy applications. The cluster, Jenkins and ELK together need about 12 GB of
memory for Docker.

| # | Check | Command | Expected |
|---|---|---|---|
| 1 | Docker running | `docker info --format '{{.MemTotal}}'` | ≥ 12 GB |
| 2 | Vault unsealed, Jenkins up | `make infra-up` | ends with the Jenkins and Vault URLs |
| 3 | Cluster up | `make cluster-up` | three `Ready` nodes |
| 4 | Last release healthy | Jenkins → `tatkalguard` job | last build on `main` green (or UNSTABLE from the ML demo) |
| 5 | App answers | http://localhost:8088 | train list, footer `Release <sha>` |
| 6 | Tunnel running | `bash scripts/dev/tunnel.sh` | prints the webhook URL; GitHub → Settings → Webhooks shows a green tick after "Redeliver" |
| 7 | Kibana ready | http://localhost:8088/kibana/ → Dashboards → "TatkalGuard — Surge Control", time range *Last 30 minutes* | panels load |
| 8 | Demo history exists | Jenkins build history | one UNSTABLE build (`ML_LABEL_NOISE=0.35`) and one rolled-back build. Run [step 9](#9-mlops-a-rejected-model-keeps-the-champion) and [step 10](#10-automatic-rollback) beforehand if they are missing |
| 9 | Kubernetes on the base sizes | `kubectl -n tatkalguard get hpa` | MINPODS 2/2/1/2/2 |

Host-side Ansible and `kubectl` need, in every demo terminal:

```bash
cd ~/projects/tatkal-guard
set -a; . ~/.tatkalguard/ansible.env; set +a
export VAULT_ADDR=http://127.0.0.1:8200
```

Arrange your screen like this:

| Terminal | Purpose |
|---|---|
| T1 | commands |
| T2 | `kubectl -n tatkalguard get hpa -w` |
| T3 | `kubectl -n tatkalguard get pods -w` |

Browser tabs: app (:8088), Jenkins (:8090), Kibana, the GitHub repository, Docker Hub
repositories.

If the machine cannot hold ELK on the cluster (16 GB Windows PC), run the Kibana steps on the
Mac. The fallback is the Compose stack, `make elk-up`, with Kibana at http://localhost:5601.

---

## 1. Overview (2 min)

**Do:**
1. Show the architecture diagram in [README.md](../README.md).
2. Run `git log --oneline | head -20` and open the GitHub repository.

**Expect:** one commit per milestone (`M0:` … `M17:`), pushed to `main`.

**Say:** Tatkal booking opens at a fixed time. Thousands of users and bots arrive in the same
second for a few hundred seats. TatkalGuard's job is to:
* never oversell a seat,
* admit users fairly,
* block bots,
* scale before the surge,
* ship every change automatically and safely.

**Covers:** R1.

---

## 2. Start a release: change → push (1 min, then runs in the background)

**Do (T1):**

```bash
sed -i.bak 's#<h1>TatkalGuard</h1>#<h1>TatkalGuard — live demo</h1>#' services/web/public/index.html
rm services/web/public/index.html.bak
git commit -am "demo: new page heading"
git push origin main
```

**Expect:** within a few seconds Jenkins shows a new build "Started by GitHub push by …".
Open its stage view.

**Covers:** R2, R3.

---

## 3. The pipeline, stage by stage (5 min, while it runs)

Walk the stage view as stages complete.

| Stage | Point to | Expect |
|---|---|---|
| Static analysis (4 parallel) | Lint, Type check, Infra lint, Secret scan | all green; Secret scan log `no leaks found` |
| Unit tests | *Test Result* and *Coverage* links on the build page | about 300 tests passed; overall coverage ≥ 85 % |
| ML train & gate | stage log | a metrics table and `model: status=candidate tag=<sha>`. Gates: human false-positive rate ≤ 2 %, bot recall ≥ 90 %, stealth-bot recall ≥ 75 %, ROC-AUC ≥ 0.95 *(measured: 0.008 / 1.00 / 1.00 / 1.00)* |
| Build images | log | 7 app images and the model image tagged with the commit SHA |
| Integration | log | tests against real Postgres and Redis in Docker Compose |
| E2E + Concurrency gate | log, search `concurrency gate:` | `"created_201": 100`, `"sold_out_409": 4900`, `"server_errors_5xx": 0`, `"invariants_ok": true` |
| Image scan | log | Trivy: no fixable CRITICAL vulnerabilities |
| Push | log | `docker buildx ... --platform linux/amd64,linux/arm64 --push`, then a manifest check listing both platforms *(measured: 13 min on the first run, no cache)* |

**Say:** the concurrency gate fires 5,000 booking requests at once at a train with 100 seats on
every build. The build fails unless exactly 100 succeed with no duplicate seats. Seat
allocation is one SQL statement using `FOR UPDATE SKIP LOCKED`, and a partial unique index makes
an oversell impossible even with a bug.

**Covers:** R3, R4, R8 (Compose test stacks), R16 (concurrency gate, ML gate),
R17 (Trivy, gitleaks).

---

## 4. Secrets in Vault (2 min, while the pipeline runs)

**Do (T1):**

```bash
VAULT_TOKEN="$(python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.tatkalguard/vault-init.json")))["root_token"])')"
v() { docker exec -e VAULT_ADDR=http://127.0.0.1:8200 -e VAULT_TOKEN="$VAULT_TOKEN" tg-vault vault "$@"; }
v kv list secret/tatkalguard
v kv get -field=username secret/tatkalguard/dockerhub
v read auth/approle/role/jenkins
kubectl -n tatkalguard get secrets
```

**Expect:**
* Vault: keys `app`, `dockerhub`, `postgres`, `redis`, and your Docker Hub username.
* The `jenkins` AppRole: policy `jenkins` (read-only) and a 30-minute token TTL.
* Kubernetes: Secrets `tatkalguard-app`, `tatkalguard-db`, `tatkalguard-redis` and
  `dockerhub-pull`, written by the Ansible `vault_secrets` role.

**Say:** no secret is in the repository. gitleaks checks that on every commit and every build.
Jenkins and Ansible log in to Vault with read-only AppRoles. The Docker Hub token is read in
`push.sh` and piped to `docker login --password-stdin`.

**Covers:** R12, R17.

---

## 5. Ansible roles (1 min, while the pipeline runs)

**Do:** `ls deploy/ansible/roles deploy/ansible/playbooks`, then open
`deploy/ansible/roles/app_service/templates/deployment.yaml.j2`.

**Expect:** 17 roles and 6 playbooks (bootstrap, deploy, verify, rollback, event,
observability). A single generic `app_service` role renders every microservice: rolling update
with `maxUnavailable: 0`, readiness and liveness probes, `preStop`, PDB and HPA.

**Covers:** R9, R13.

---

## 6. Book a ticket (2 min, while the pipeline runs)

**Do (T1):** `bash scripts/demo/seed_cluster.sh DEMO-1 20 60`, then open
http://localhost:8088.

**Expect:**
1. `seed: created DEMO-1 (20 seats)`.
2. In the browser, the "Tatkal Express DEMO-1" row shows its opening time and 20 seats left.
   Click **Join queue**: the waiting room shows your position.
3. Once the train opens you are admitted to the passenger-details form. **Pay and book**: a
   confirmation with a seat number. The train's seats-left count drops by one.

**Say:** the waiting room admits users in arrival order at a fixed rate. The admission token is
a signed JWT, so booking-api checks it without a database call. The bot detector scores every
booking attempt; it lets requests through if it is down, so a detector outage never blocks
real users.

**Covers:** R6.

---

## 7. Deploy with zero downtime; change visible on refresh (3 min)

When the pipeline reaches **Deploy**:

**Do:**
1. Watch T3: new pods start one at a time, and old pods stop only after the new ones are ready.
2. Refresh http://localhost:8088.
3. Open the Deploy stage log.

**Expect:**
* The page heading reads **"TatkalGuard — live demo"** and the footer shows the new
  `Release <sha>`.
* The probe's last line:
  `probe: <n> ok, 0 failed; versions seen: <old> <new>` *(measured in Jenkins build #2:
  `probe: 3892 ok, 0 failed; versions seen: dd090b1 dbfd3b3`)*.
* The Ansible `PLAY RECAP` shows `failed=0`.

**Say:** the probe called the app every 100 ms during the whole rollout and saw both versions
with no failed request. Rolling update with no unavailable pods, readiness gates, a
5-second `preStop` and PodDisruptionBudgets make that possible.

**Covers:** R6, R7, R9, R15.

---

## 8. Verification and Docker Hub (2 min)

**Do:**
1. Open the **Verify release** stage log.
2. Open Docker Hub → `tatkalguard-web` → Tags.
3. Run:
   ```bash
   docker buildx imagetools inspect docker.io/<docker-hub-user>/tatkalguard-web:<sha>
   ```

**Expect:**
* The log ends with `release_verified`. It covers the rollout on the new image, a smoke
  booking, a burst of 300 booking attempts, invariants (no oversell, no duplicates), the model
  version, and a 5xx ratio ≤ 2 %.
* A tag equal to the commit SHA.
* The inspect output lists `linux/amd64` and `linux/arm64`.

The build ends green. `release_deployed` and `model_promoted` events are logged, and the model
image is retagged `:champion`.

**Covers:** R5, R16, R17.

---

## 9. MLOps: a rejected model keeps the champion

Run this live if time allows. Otherwise show the UNSTABLE build already in the history.

**Do:** Jenkins → *Build with Parameters* → `ML_LABEL_NOISE=0.35` → Build.

**Expect:**
* The **ML train & gate** stage is yellow: the gate fails (bot recall about 0.02) and the log
  shows `model: status=rejected tag=<champion sha>`.
* The build still deploys the app with the previous champion model and ends **UNSTABLE**.
* Kibana "Releases, rollbacks & models" shows `model_rejected`.
* Afterwards `kubectl -n tatkalguard get cm tatkalguard-release -o yaml` shows `model_current`
  unchanged.

**Say:** every build retrains the bot model. A model that would block real users or miss bots
never ships, but app changes still go out. Docker Hub is the model registry, and each release
records the exact app and model versions.

**Covers:** R16, R17.

---

## 10. Automatic rollback

Run this live if time allows. Otherwise show the rolled-back build in the history.

**Do (T1):**

```bash
bash scripts/demo/break_release.sh     # commits CHAOS_ERROR_RATE 0.3 for booking-api
git push origin main
```

**Expect:**
* CI passes: the Compose test stacks don't read this setting.
* Deploy succeeds, then **Verify release** fails:
  `release_verification_failed` with the 5xx ratio above 0.02 *(measured: 9.1 %)*.
* `post { failure }` runs `rollback.sh`: every Deployment returns to the previous release's
  pod template, image and configuration together.
* `kubectl -n tatkalguard get cm tatkalguard-release -o yaml`: `app_current` is the previous
  SHA again.
* Kibana shows `rollback_triggered` with the reason.

**Afterwards:** `bash scripts/demo/break_release.sh --undo && git push origin main`.

**Covers:** R9, R16.

---

## 11. Surge: pre-scaling and autoscaling (8 min)

**Do (T1):**

```bash
kubectl -n tatkalguard get cronjobs
SURGE_DURATION=5m bash scripts/demo/surge.sh
```

**Expect:**
1. The CronJobs run at 09:55 and 10:30 (AC) and 10:55 and 11:30 (non-AC), time zone
   Asia/Kolkata.
2. `surge.sh` seeds a train with 2,000 seats, then triggers `prescale-up`. In T2, booking-api
   MINPODS jumps to 6 and its pods are ready within seconds *(measured: 13 s)*.
3. Locust starts 1,000 simulated users (humans and bots). Once the train opens, the waiting
   room admits 200 users a second and booking-api's CPU passes the 60 % target. In T2 the HPA
   adds booking-api pods beyond the pre-scaled 6, and queue-service and web scale too
   *(measured: booking-api 6 → 8 in one run and 8 → 10, its maximum, in the next;
   queue-service 4 → 6; web 3 → 4)*.
4. The Locust summary *(measured, 5 min at 200 admissions/s)*: about 400 requests/s and
   69 booking attempts/s, 4 failures in 120,000 requests, booking p95 340 ms.
5. `prescale-down` returns the minimums to the base sizes; the extra pods drain away over the
   next few minutes as the HPA scales back down.

**Say:** booking opens at known times, so the system scales *before* the surge. The HPA then
adds pods when CPU passes 60 %. The waiting room still controls how fast users reach
booking-api (200 a second), so the database is never flooded.

**Covers:** R10, R14, R16 (time-zone-aware pre-scaling).

---

## 12. Logs and the Kibana dashboard (3 min)

**Do:** Kibana → "TatkalGuard — Surge Control", time range covering the surge.

**Expect** these panels, all with data:
* Bookings per second
* Seats left
* Queue length
* Bots blocked (by reason)
* Error rate (5xx vs all requests)
* p95 latency
* Pod scaling (pods per service)
* Detector accuracy (simulation)
* Releases, rollbacks & models

**Say:** each pod writes JSON logs to stdout. Filebeat on every node ships them to Logstash,
then to Elasticsearch, then to this dashboard. Business metrics such as seats left and queue
length come from periodic snapshot events, so no separate metrics system is needed.

**Covers:** R11, R16 (detector-accuracy panel).

---

## 13. Close (1 min)

Recap the pipeline from the README diagram: push → tests and gates → Docker Hub → Ansible →
Kubernetes → verification → rollback or promotion. All of it is code in the repository,
reproducible from [runbook.md](runbook.md).

Clean up:
* Revert the heading change if wanted.
* Run `make cluster-down` to free memory.
