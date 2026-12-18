# TatkalGuard demo: the simple version

About 35 minutes. Each step has **Do** (what to type or click), **Show** (what to point at)
and **Say** (what to tell the TA, in plain words). The full version with every detail is
[demo-script-detailed.md](demo-script-detailed.md).

Run all commands in **Git Bash**.

---

## Before the TA arrives (10 minutes)

1. Start Docker Desktop and wait until it says running.
2. In Git Bash:
   ```bash
   cd /c/Users/user/Documents/projects/spe/tatkal-guard
   docker start tg-vault tg-jenkins
   bash infra/vault/unseal.sh
   export KUBECONFIG="$HOME/.tatkalguard/kind.kubeconfig"
   kubectl -n tatkalguard get pods
   ```
   All pods should say `1/1 Running` (give `web` a minute if it is restarting).
3. Open these browser tabs:
   * App: http://localhost:8088
   * Jenkins: http://localhost:8090 (user `admin`, password in `~/.tatkalguard/jenkins-admin.env`)
   * The GitHub repository
   * Docker Hub: https://hub.docker.com/u/subhashh2005
4. Open a second Git Bash window, run the `cd` and `export KUBECONFIG` lines from step 2, then
   `kubectl -n tatkalguard get hpa -w`. Leave it running; it shows pod counts changing.

Don't open `/healthz` in the browser; it shows a blank page on this setup.

---

## 1. What the project is (1 min)

**Show:** the diagram in [README.md](../README.md).

**Say:** "Tatkal booking opens at a fixed time, and thousands of people and bots hit the site in
the same second for very few seats. TatkalGuard is a booking system that never sells the same
seat twice, puts users in a fair queue and blocks bots with a machine-learning model. Around it
we built the full DevOps pipeline: every push is tested, built, pushed to Docker Hub and
deployed to Kubernetes automatically."

---

## 2. Push a change; Jenkins starts by itself (1 min)

The change is already made (not committed): the page heading in
`services/web/public/index.html` now reads "TatkalGuard — live demo". Show it with
`git diff services/web/public/index.html`.

**Do:**
```bash
git commit -m "demo: new page heading" services/web/public/index.html
git push origin main
```

**Show:** Jenkins. A new build appears within seconds: "Started by GitHub push".

**Say:** "I changed the page heading and pushed. GitHub calls Jenkins through a webhook, so the
pipeline starts with no click. It takes about 28 minutes; I'll show the other parts while it
runs."

---

## 3. The pipeline stages (3 min)

**Show:** the build's stage view. Explain each column in one line:

| Stage | What it means |
|---|---|
| Lint, Type check, Infra lint | code and config style checks |
| Secret scan | gitleaks makes sure no password was ever committed |
| Unit tests | 355 tests, coverage must stay above 85 % |
| ML train & gate | retrains the bot model; it must pass accuracy limits |
| Build images | builds a Docker image per service |
| Integration, E2E | tests with real Postgres, Redis and the whole app in Docker Compose |
| Concurrency gate | 5,000 people try to book 100 seats at once: exactly 100 must succeed |
| Image scan | Trivy checks the images for serious vulnerabilities |
| Push | sends the images to Docker Hub |
| Deploy, Verify | Ansible deploys to Kubernetes, then checks the live release |

**Say:** "If any stage fails, nothing gets deployed. The concurrency gate is our own idea: it
proves on every build that the system can't oversell a seat."

---

## 4. Secrets are in Vault (1 min)

**Do:**
```bash
VAULT_TOKEN="$(python -c 'import json,os; print(json.load(open(os.path.expanduser("~/.tatkalguard/vault-init.json")))["root_token"])')"
MSYS_NO_PATHCONV=1 docker exec -e VAULT_ADDR=http://127.0.0.1:8200 -e VAULT_TOKEN="$VAULT_TOKEN" tg-vault vault kv list secret/tatkalguard
```

**Show:** the four secrets: `app`, `dockerhub`, `postgres`, `redis`.

**Say:** "No password is in the code. They live in Vault. Jenkins and Ansible each have a
read-only login to Vault and fetch what they need at run time."

---

## 5. Ansible roles and Kubernetes (1 min)

**Do:** `ls deploy/ansible/roles`

**Show:** the 17 roles, then open `deploy/ansible/roles/app_service/`.

**Say:** "Deployment is done by Ansible, split into reusable roles. One generic role,
`app_service`, deploys all five services to Kubernetes, with health checks and autoscaling."

---

## 6. Book a ticket (2 min)

**Do:** `bash scripts/demo/seed_cluster.sh DEMO-1 20 60`, then go to the app tab and refresh.

**Show:** the train DEMO-1 → **Join queue** → wait for it to open → fill the form → **Pay and
book** → a confirmation with a seat number.

**Say:** "Users wait in a queue and are let in at a fixed rate. Each booking is checked by the
bot detector before a seat is given."

---

## 7. Two safety features, from earlier builds (3 min)

**Show in Jenkins:**
* **Build #10 (yellow, UNSTABLE).** Open the *ML train & gate* log: `GATE FAILED`, then
  `model: status=rejected`.
  **Say:** "We fed the model bad training data on purpose. It failed the accuracy check, so it
  was not used; the app still deployed with the previous good model."
* **Build #11 (red, FAILURE).** Open the end of the log: `release_verification_failed`, then
  `rollback_triggered`.
  **Say:** "We pushed a release that breaks 30 % of bookings. After deploying, the pipeline
  measured 8.7 % server errors, above our 2 % limit, and automatically rolled back to the
  previous version."

---

## 8. The deploy: no downtime, change visible on refresh (3 min)

When the live build reaches **Deploy** (about 18 minutes after the push):

**Show:**
1. Refresh the app: the heading now says **"TatkalGuard — live demo"** and the footer shows the
   new release number.
2. The Deploy log's last line: `probe: ... ok, 0 failed`.
3. Docker Hub → `tatkalguard-web` → Tags: a tag with the new commit number.

**Say:** "Kubernetes replaced the pods one by one, starting each new pod before stopping an old
one. A probe called the app every 100 ms during the update and no request failed. That is our
zero-downtime update."

**Short on time?** Show the finished build **#16** instead: the same steps, all green.

---

## 9. Surge and autoscaling (6 min, after the build has finished)

**Do:**
```bash
kubectl -n observability scale statefulset/elasticsearch deployment/logstash deployment/kibana --replicas=1
SURGE_DURATION=5m bash scripts/demo/surge.sh
```

**Show:** the second window (`get hpa -w`). The pod counts jump up (pre-scaling), then rise
further as load grows (autoscaling).

**Say:** "Tatkal opens at known times, so scheduled jobs add pods just before opening; we call it
pre-scaling. During the rush, Kubernetes' autoscaler (HPA) adds more pods when CPU goes above
60 %. Here 1,000 simulated users, including bots, hit the system."

---

## 10. Logs in Kibana (3 min)

**Show:** http://localhost:8088/kibana/ → Dashboards → **TatkalGuard — Surge Control**, time
range *Last 30 minutes*. Point at bookings per second, seats left, bots blocked, pod scaling
and error rate.

**Say:** "Every service writes its logs as JSON. Filebeat collects them, Logstash cleans them,
Elasticsearch stores them, and Kibana shows this live dashboard of the surge."

---

## 11. Wrap up (1 min)

**Say:** "To sum up: a push triggers Jenkins, which tests everything, builds images, pushes them
to Docker Hub and deploys with Ansible to Kubernetes with zero downtime. Secrets are in Vault,
Kubernetes autoscales, logs go to ELK, bad models are rejected and bad releases are rolled back
automatically."

---

## If something goes wrong

| Problem | Fix |
|---|---|
| Build doesn't start after the push | In Jenkins, click **Build with Parameters** → Build |
| App page doesn't load | `kubectl -n tatkalguard get pods`; wait a minute if pods are starting |
| A build fails in a test | Show build **#16** (all green) instead |
| Kibana doesn't open | Wait about 70 s after scaling ELK up, then refresh |
| `kubectl` says no context | Run `export KUBECONFIG="$HOME/.tatkalguard/kind.kubeconfig"` |
