# TatkalGuard demo script (detailed reference)

An ordered walk-through that shows every course requirement in
[rubric-traceability.md](rubric-traceability.md), with the command for each step and what
the audience should see. Planned length: about 40 minutes (a full pipeline run takes about
28 minutes, so the demo starts a release first and shows other features while Jenkins works).

Each step lists:
* **Do**: what to run or click.
* **Expect**: what appears.
* **Covers**: the rubric rows it demonstrates (R1–R17, numbered as in
  [rubric-traceability.md](rubric-traceability.md)).

Numbers marked *(measured)* come from the runs on the Windows PC in December 2026 (Jenkins
builds #10, #11 and #16, and the surge runs on kind).

Every command below runs in **Git Bash** on the Windows PC (not PowerShell, not WSL). Git Bash
has no `make`, so the scripts are called with `bash` directly.

---

## 0. Preparation (30 minutes before)

Close other heavy applications. Docker has 10.7 GiB of memory on this PC: enough for the
cluster plus Jenkins, or the cluster plus ELK, but not a Jenkins build and ELK at the same
time. So **ELK stays scaled to 0 until the pipeline has finished** (step 10).

| # | Check | Command | Expected |
|---|---|---|---|
| 1 | Windows clock correct | Settings → Time & language → Date & time → *Set time automatically* on → **Sync now** | a recent "last successful sync" time. A wrong clock can make a timing test in the pipeline fail |
| 2 | Docker running | start Docker Desktop, then `docker info --format '{{.MemTotal}}'` | about 11.5 billion bytes (10.7 GiB) |
| 3 | Vault and Jenkins up | `docker start tg-vault tg-jenkins && bash infra/vault/unseal.sh` | `vault: unsealed`; Jenkins answers at http://localhost:8090 after about a minute |
| 4 | Cluster up | `kubectl get nodes` (after the terminal setup below) | three `Ready` nodes. The kind nodes restart with Docker by themselves. Right after a restart the `web` pods can crash-loop for a minute until DNS is ready; that is normal |
| 5 | Tunnel up | `docker logs tg-ngrok --tail 5` | `started tunnel ... url=https://flaring-fantasy-quality.ngrok-free.dev`. GitHub → repository → Settings → Webhooks shows a green tick (click "Redeliver" on the last delivery if not) |
| 6 | Last release healthy | Jenkins → `tatkalguard` job | last build green (#16: `Started by GitHub push`, SUCCESS) |
| 7 | App answers | http://localhost:8088 | train list, footer `Release <sha>` (currently `89cb4bd`) |
| 8 | Demo history exists | Jenkins build history | **#10** UNSTABLE (rejected model), **#11** FAILURE with automatic rollback, **#16** full green run |
| 9 | Base pod counts | `kubectl -n tatkalguard get hpa` | MINPODS 2/2/1/2/2 (booking-api, bot-detector, payment-mock, queue-service, web) |
| 10 | ELK scaled to 0 | `kubectl -n observability get statefulset,deploy` | `elasticsearch`, `logstash`, `kibana` all `0/0` |

Do not open `/healthz` in the browser: on kind the ingress controller answers that path itself
with an empty page.

**Terminal setup.** Run this once in every Git Bash window. It writes a kubeconfig for the kind
cluster (the host's kubectl has none) and points kubectl at it:

```bash
cd /c/Users/user/Documents/projects/spe/tatkal-guard
MSYS_NO_PATHCONV=1 docker exec tatkalguard-control-plane cat /etc/kubernetes/admin.conf \
  | sed -e 's#server: https://.*#server: https://127.0.0.1:16443#' \
        -e 's/kubernetes-admin@tatkalguard/kind-tatkalguard/g' > ~/.tatkalguard/kind.kubeconfig
export KUBECONFIG="$HOME/.tatkalguard/kind.kubeconfig"
```

(The file only needs writing once; later windows need just the `cd` and `export` lines.)

Arrange your screen like this:

| Terminal | Purpose |
|---|---|
| T1 | commands |
| T2 | `kubectl -n tatkalguard get hpa -w` |
| T3 | `kubectl -n tatkalguard get pods -w` |

Browser tabs: app (http://localhost:8088), Jenkins (http://localhost:8090, user `admin`,
password in `~/.tatkalguard/jenkins-admin.env`), the GitHub repository, Docker Hub
(`hub.docker.com/u/subhashh2005`). Kibana comes later (step 10).

**Short on time?** Skip the live push (step 2) and walk through Jenkins build **#16** instead:
it is the same pipeline, already finished, started by a GitHub push.

---

## 1. Overview (2 min)

**Do:**
1. Show the architecture diagram in [README.md](../README.md).
2. Run `git log --oneline --first-parent | head -30` and open the repository's **Pull
   requests → Closed** tab on GitHub.

**Expect:** the history is a series of merged pull requests (#1–#28), one or more per
milestone (`M0` … `M17`), authored by both team members.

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
sed -i 's#<h1>TatkalGuard</h1>#<h1>TatkalGuard — live demo</h1>#' services/web/public/index.html
git commit -m "demo: new page heading" services/web/public/index.html
git push origin main
```

**Expect:** within a few seconds Jenkins shows a new build "Started by GitHub push by
Subhashhari". Open its stage view. The whole run takes about 28 minutes *(measured, build #16)*:
Deploy starts after about 18 minutes, verification ends at about 28.

**Covers:** R2, R3.

---

## 3. The pipeline, stage by stage (5 min, while it runs)

Walk the stage view as stages complete (or open build #16 for the finished picture).

| Stage | Point to | Expect |
|---|---|---|
| Static analysis (4 parallel) | Lint, Type check, Infra lint, Secret scan | all green; Secret scan log `no leaks found` |
| Unit tests | *Test Result* and *Coverage* links on the build page | 355 tests passed *(measured, build #16)*; overall coverage ≥ 85 % (95 % measured) |
| ML train & gate | stage log | a metrics table and `model: status=candidate tag=<sha>`. Gates: human false-positive rate ≤ 2 %, bot recall ≥ 90 %, stealth-bot recall ≥ 75 %, ROC-AUC ≥ 0.95 *(measured: 0.008 / 1.00 / 1.00 / 1.00)* |
| Build images | log | 7 app images and the model image tagged with the commit SHA |
| Integration | log | tests against real Postgres and Redis in Docker Compose |
| E2E + Concurrency gate | log, search `concurrency gate:` | `"created_201": 100`, `"sold_out_409": 4900`, `"server_errors_5xx": 0`, `"invariants_ok": true` |
| Image scan | log | Trivy: no fixable CRITICAL vulnerabilities in any of the 8 images |
| Push | log | `push: docker.io/subhashh2005/tatkalguard-<service>:<sha> (linux/amd64,linux/arm64)` for each image *(measured: about 11 minutes, the slowest stage)* |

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
VAULT_TOKEN="$(python -c 'import json,os; print(json.load(open(os.path.expanduser("~/.tatkalguard/vault-init.json")))["root_token"])')"
v() { MSYS_NO_PATHCONV=1 docker exec -e VAULT_ADDR=http://127.0.0.1:8200 -e VAULT_TOKEN="$VAULT_TOKEN" tg-vault vault "$@"; }
v kv list secret/tatkalguard
v kv get -field=username secret/tatkalguard/dockerhub
v read auth/approle/role/jenkins
kubectl -n tatkalguard get secrets
```

(Use `python`, not `python3`: on this PC `python3` is only the Microsoft Store placeholder.)

**Expect:**
* Vault: keys `app`, `dockerhub`, `postgres`, `redis`, and the Docker Hub username
  `subhashh2005`.
* The `jenkins` AppRole: policy `jenkins` (read-only), `token_ttl` 1800 (30 minutes).
* Kubernetes: Secrets `tatkalguard-app`, `tatkalguard-db`, `tatkalguard-redis` and
  `dockerhub-pull`, written by the Ansible `vault_secrets` role.

**Say:** no secret is in the repository. gitleaks checks the whole git history on every build.
Jenkins and Ansible log in to Vault with read-only AppRoles. The Docker Hub token is read in
`push.sh` and piped to `docker login --password-stdin`.

**Covers:** R12, R17.

---

## 5. Ansible roles (1 min, while the pipeline runs)

**Do:** `ls deploy/ansible/roles deploy/ansible/playbooks`, then open
`deploy/ansible/roles/app_service/templates/deployment.yaml.j2`.

**Expect:** 17 roles and 6 playbooks (bootstrap, deploy, verify, rollback, event,
observability). A single generic `app_service` role renders every microservice: rolling update
with `maxUnavailable: 0`, readiness and liveness probes, `preStop`, a read-only root
filesystem, PDB and HPA.

**Covers:** R9, R13.

---

## 6. Book a ticket (2 min, while the pipeline runs)

**Do (T1):** `bash scripts/demo/seed_cluster.sh DEMO-1 20 60`, then open
http://localhost:8088. (If `DEMO-1` already exists, use another name, such as `DEMO-2`.)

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

## 7. MLOps: a rejected model keeps the champion (2 min, while the pipeline runs)

Show Jenkins build **#10** from the history (a live run would need another 28-minute build).

**Do:** open build #10 → **ML train & gate** stage log, then its last lines.

**Expect:**
* The build was started with `ML_LABEL_NOISE=0.35` (*Build with Parameters*), which corrupts
  the training labels.
* `GATE FAILED: bot_recall 0.0168 < min 0.9; roc_auc 0.5885 < min 0.95; stealth_recall 0.0000
  < min 0.75`, then `model: status=rejected tag=<previous champion>`.
* The build still deployed the app with the previous champion model, logged `model_rejected`,
  and ended **UNSTABLE** (yellow), not failed.

**Say:** every build retrains the bot model. A model that would block real users or miss bots
never ships, but app changes still go out. Docker Hub is the model registry (the `:champion`
tag), and each release records the exact app and model versions in the `tatkalguard-release`
ConfigMap.

**Covers:** R16, R17.

---

## 8. Automatic rollback (2 min, while the pipeline runs)

Show Jenkins build **#11** from the history.

**Do:** open build #11 → **Verify release** log and the post-build log. Show how it was made:
`scripts/demo/break_release.sh` commits `CHAOS_ERROR_RATE: "0.3"` for booking-api, then
`git push origin main`.

**Expect:**
* CI passed (the Compose test stacks don't read this setting) and Deploy succeeded.
* **Verify release** failed: `release_verification_failed`, 5xx ratio 8.7 % against a limit of
  2 % *(measured)*.
* `post { failure }` ran `rollback.sh`: every Deployment went back to the previous release's
  pod template (image and configuration together), and `rollback_triggered` was logged.
  Build result: FAILURE.

**Say:** a release that breaks in production is detected within minutes and undone without a
person. Verification checks business invariants (no oversell, no duplicate seats), a smoke
booking, a 300-attempt burst and the error rate.

To run it live instead (adds two pipeline runs, about an hour):
`bash scripts/demo/break_release.sh && git push origin main`; afterwards
`bash scripts/demo/break_release.sh --undo && git push origin main`.

**Covers:** R9, R16.

---

## 9. Deploy with zero downtime; change visible on refresh; verification (5 min)

When the live pipeline reaches **Deploy** (about 18 minutes in):

**Do:**
1. Watch T3: new pods start one at a time, and old pods stop only after the new ones are ready.
2. Refresh http://localhost:8088.
3. Open the Deploy stage log, then the **Verify release** log.
4. Open Docker Hub → `tatkalguard-web` → Tags, and run:
   ```bash
   docker buildx imagetools inspect docker.io/subhashh2005/tatkalguard-web:<sha>
   ```

**Expect:**
* The page heading reads **"TatkalGuard — live demo"** and the footer shows the new
  `Release <sha>`.
* The probe's last line: `probe: <n> ok, 0 failed; versions seen: <old> <new>`
  *(measured, build #16: `probe: 3998 ok, 0 failed; versions seen: 3f96329 89cb4bd`)*.
* The Ansible `PLAY RECAP` shows `failed=0`.
* Verify ends with `release_verified`: smoke booking `confirmed`, a burst of 300 booking
  attempts with 0 server errors, invariants hold, model version recorded. (While ELK is at 0
  the log also says `"es": "unavailable"`; the error ratio then comes from the burst, which is
  expected.)
* Docker Hub has a tag equal to the commit SHA, and the inspect output lists `linux/amd64` and
  `linux/arm64`.
* The build ends green, logs `release_deployed` and `model_promoted`, and the model image is
  retagged `:champion`.

**Say:** the probe called the app every 100 ms during the whole rollout and saw both versions
with no failed request. Rolling update with no unavailable pods, readiness gates, a 5-second
`preStop` and PodDisruptionBudgets make that possible.

**Covers:** R5, R6, R7, R9, R15, R16, R17.

---

## 10. Start ELK (1 min, only after the pipeline has finished)

**Do (T1):**

```bash
kubectl -n observability scale statefulset/elasticsearch deployment/logstash deployment/kibana --replicas=1
kubectl -n observability rollout status deployment/kibana --timeout=300s
```

**Expect:** ready in about 70 seconds *(measured)*. Kibana is at http://localhost:8088/kibana/
→ Dashboards → **"TatkalGuard — Surge Control"**.

**Covers:** R11.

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
   MINPODS jumps to 6 (queue-service 4, web 3, bot-detector 4) and the pods are ready within
   seconds *(measured: 13 s)*.
3. Locust starts 1,000 simulated users (humans, naive bots and stealth bots). Once the train
   opens, the waiting room admits 200 users a second and booking-api's CPU passes the 60 %
   target. In T2 the HPA adds booking-api pods beyond the pre-scaled 6, and queue-service and
   web scale too *(measured: booking-api 6 → 8 in one run and 8 → 10, its maximum, in the
   next; queue-service 4 → 6; web 3 → 4)*.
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

**Do:** Kibana → "TatkalGuard — Surge Control", time range *Last 30 minutes* (covering the
surge).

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

Afterwards:
* Scale ELK back to 0 before the next push:
  `kubectl -n observability scale statefulset/elasticsearch deployment/logstash deployment/kibana --replicas=0`.
* Revert the heading change if wanted (`git revert HEAD && git push origin main`, which runs
  the pipeline once more).
* Leave the cluster running; `make cluster-down` would delete it, and rebuilding it takes a
  full bootstrap.
