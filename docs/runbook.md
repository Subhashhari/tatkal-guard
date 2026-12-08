# TatkalGuard runbook

Windows: run every command in a **WSL2 Ubuntu** shell (or Git Bash for Docker-only steps on this
PC, see the note at the end). macOS: Terminal. All secrets live in `~/.tatkalguard/` (outside
the repo). The full from-zero guide for both OSes is completed in M17; this file grows with each
milestone.

## CI/CD: Vault + Jenkins (M12)

### 1. Start Vault and Jenkins

```bash
# optional on the first run: seed Docker Hub credentials into Vault without a prompt
export DOCKERHUB_USERNAME=<your-docker-hub-user>
export DOCKERHUB_TOKEN=<docker-hub-access-token>     # Docker Hub -> Account settings -> Personal access tokens
export REGISTRY=docker.io/<your-docker-hub-user>     # where Jenkins pushes images
make infra-up                                        # = bash scripts/dev/infra-up.sh
```

`infra-up.sh` builds the Jenkins image, starts Vault and Jenkins on the `tg-infra` network,
initialises and unseals Vault (only the first time), seeds random Postgres/Redis/app secrets,
creates the `jenkins` and `ansible` AppRoles, and starts Jenkins with its job defined in code.

| What | Where |
|---|---|
| Jenkins UI | http://localhost:8090 (user `admin`, password in `~/.tatkalguard/jenkins-admin.env`) |
| Vault UI/API | http://127.0.0.1:8200 (root token and unseal key in `~/.tatkalguard/vault-init.json`) |
| Jenkins AppRole | `~/.tatkalguard/jenkins.env` (injected as Jenkins credentials `vault-role-id` / `vault-secret-id`) |

After a Docker restart run `bash infra/vault/unseal.sh` (or simply `make infra-up` again).
Add Docker Hub credentials later by re-running `make infra-up` with the two variables set.

### 2. Expose Jenkins to GitHub with ngrok

1. Install ngrok — macOS: `brew install ngrok`; WSL2/Ubuntu:
   ```bash
   curl -sSL https://ngrok-agent.s3.amazonaws.com/ngrok.asc | sudo tee /etc/apt/trusted.gpg.d/ngrok.asc >/dev/null
   echo "deb https://ngrok-agent.s3.amazonaws.com bookworm main" | sudo tee /etc/apt/sources.list.d/ngrok.list
   sudo apt update && sudo apt install ngrok
   ```
2. `ngrok config add-authtoken <token>` (token from the ngrok dashboard).
3. `bash scripts/dev/tunnel.sh` — prints `https://<random>.ngrok-free.app/github-webhook/`.
4. GitHub → repository → Settings → Webhooks → **Add webhook**: payload URL = the printed URL,
   content type `application/json`, event "Just the push event".
5. The free-plan URL changes whenever ngrok restarts: update the webhook each time.

### 3. Pipeline behaviour

* Every push to `main` runs: setup → lint/typecheck/infra-lint/secret scan (parallel) → unit →
  ML train & gate → build → integration → E2E + concurrency gate → Trivy → push (multi-arch).
* Build parameter `ML_LABEL_NOISE=0.35` (Build with Parameters) makes the model gate fail: the build
  ends **UNSTABLE**, keeps the current champion model and still ships the app code.
* The first ever build has no champion model. After the first green push, promote it once:
  `docker buildx imagetools create -t $REGISTRY/tatkalguard-bot-model:champion $REGISTRY/tatkalguard-bot-model:<sha>`
  (M16 automates this with `scripts/ci/promote-model.sh`).
* On `main`, after Push: **Deploy** (zero-downtime probe runs alongside) → **Verify release**.
  A failed verification fails the build and `post { failure }` runs `rollback.sh`. A verified
  build logs `release_deployed` and promotes the model (`model_promoted`), or, if the model gate
  failed, logs `model_rejected` and keeps the champion.

## Kubernetes on kind (M13–M16)

All commands run from the repo root. `VAULT_ROLE_ID`/`VAULT_SECRET_ID` come from
`~/.tatkalguard/ansible.env` (read-only AppRole); `VAULT_ADDR` is `http://127.0.0.1:8200` on the
host or `http://vault:8200` inside the Jenkins container.

| Step | Command | Result |
|---|---|---|
| Cluster | `make cluster-up` | 1 control-plane + 2 workers; app at http://localhost:8088 |
| First deploy | `TG_BOOTSTRAP=1 bash scripts/ci/deploy.sh` | add-ons, Secrets from Vault, Postgres, Redis, ingress, ELK, app |
| Release | `bash scripts/ci/deploy-zero-downtime.sh` | rolling update; fails if the probe saw any non-2xx |
| Verify | `bash scripts/ci/verify.sh` | Job `verify-<sha>`: smoke, 300-booking burst, invariants, model, 5xx ratio |
| Roll back | `bash scripts/ci/rollback.sh` | redeploys `app_previous`/`model_previous`, logs `rollback_triggered` |
| Surge demo | `bash scripts/demo/surge.sh` | seed, prescale-up, 1,000 Locust users, prescale-down; watch `kubectl -n tatkalguard get hpa -w` |
| Rollback demo | `bash scripts/demo/break_release.sh`, push | Jenkins deploys, verification fails, rollback; `--undo` reverts |

* Release record: `kubectl -n tatkalguard get cm tatkalguard-release -o yaml`
  (`app_current`, `app_previous`, `model_current`, `model_previous`).
* With `REGISTRY=local`, `deploy.sh` loads images into the worker nodes and afterwards keeps only
  the current and previous release there (a rollback needs the previous one).
* Pre-scaling CronJobs `prescale-{up,down}-tatkal-{ac,non-ac}` run at 09:55/10:30 and 10:55/11:30
  Asia/Kolkata. Trigger one by hand with
  `kubectl -n tatkalguard create job x --from=cronjob/prescale-up-tatkal-ac`.
* The demo cluster trusts the simulator's `X-Sim-Client-Ip` header (one Locust pod would
  otherwise look like a single client). Set `TG_SIMULATOR_TRUST=false` before deploying anywhere else.
* Kibana: http://localhost:8088/kibana/. Skip the logging stack on a small machine with
  `TG_OBSERVABILITY=0` (first deploy) or `-e with_observability=false` on `bootstrap.yml`.

## Note for this Windows PC

Docker Desktop's WSL integration for Ubuntu is off, so Docker commands run from Git Bash on
Windows; `make check` runs in WSL. See `docs/open-questions.md` OQ1 for the memory limit.
