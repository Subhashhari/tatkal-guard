# TatkalGuard runbook

How to set up TatkalGuard from nothing on a new machine, run it, and fix the common problems.
Follow it top to bottom on a fresh machine; later sections are also a reference.

* **macOS** (Apple Silicon or Intel): run every command in Terminal.
* **Windows 10/11**: run every command in the **WSL2 Ubuntu** shell, never PowerShell or cmd,
  except the few steps marked *PowerShell*.
* Secrets live only in `~/.tatkalguard/`, Vault and Jenkins credentials. Nothing secret is ever
  written into the repository.

The ordered demo is in [demo-script.md](demo-script.md). Where each course requirement is
implemented is in [rubric-traceability.md](rubric-traceability.md).

## Contents

1. [Machine setup](#1-machine-setup) (macOS and Windows side by side)
2. [Check the machine and the code](#2-check-the-machine-and-the-code)
3. [Vault and Jenkins](#3-vault-and-jenkins)
4. [GitHub webhook through ngrok](#4-github-webhook-through-ngrok)
5. [Kubernetes cluster and first deploy](#5-kubernetes-cluster-and-first-deploy)
6. [Day-to-day operations](#6-day-to-day-operations)
7. [Local stacks without Kubernetes](#7-local-stacks-without-kubernetes)
8. [Troubleshooting](#8-troubleshooting)
9. [Where things are](#9-where-things-are)

---

## 1. Machine setup

What you need in the end:

| | macOS | Windows |
|---|---|---|
| Shell | Terminal | WSL2 Ubuntu 24.04 |
| Docker | Docker Desktop ≥ 4.30 | Docker Desktop ≥ 4.30, WSL2 backend, WSL integration on for Ubuntu |
| Memory for Docker | ≥ 12 GB (Docker Desktop → Resources) | ≥ 12 GB (`%UserProfile%\.wslconfig`) |
| Host RAM | ≥ 16 GB (24 GB for ELK and the surge demo together) | ≥ 16 GB |
| Free disk | ≥ 60 GB for Docker | ≥ 60 GB on the drive holding Docker's disk image |
| Repo location | anywhere under `$HOME` | inside WSL, e.g. `~/projects/tatkal-guard`, **not** `/mnt/c/...` |
| Tools | `brew install ...` | `apt` plus release binaries in `~/.local/bin` |

Exact tool versions are pinned in [deploy/versions.env](../deploy/versions.env).

### 1A. macOS

1. Install the Xcode command-line tools (gives `git` and `make`):
   ```bash
   xcode-select --install
   ```
2. Install [Homebrew](https://brew.sh), then the tools:
   ```bash
   brew install kind kubectl uv shellcheck hadolint kubeconform gitleaks
   ```
   Homebrew installs the latest releases. `make doctor` warns when kind differs from the pinned
   version. That warning is harmless.
3. Install **Docker Desktop** (the Apple Silicon build on M-series Macs). Open Settings →
   Resources and set **CPUs ≥ 6, Memory ≥ 12 GB, Disk ≥ 60 GB**, then Apply & restart.
4. Clone the repository:
   ```bash
   mkdir -p ~/projects && cd ~/projects
   git clone https://github.com/Subhashhari/tatkal-guard.git
   cd tatkal-guard
   ```

Continue with [section 2](#2-check-the-machine-and-the-code).

### 1B. Windows (WSL2)

1. *PowerShell (as Administrator)*: install WSL2 with Ubuntu 24.04, then reboot:
   ```powershell
   wsl --install -d Ubuntu-24.04
   ```
   Open "Ubuntu 24.04" from the Start menu once and create your Linux user.
2. *Windows*: give WSL2 enough memory. Create or edit `%UserProfile%\.wslconfig`:
   ```ini
   [wsl2]
   memory=12GB
   processors=6
   ```
   Then, in *PowerShell*: `wsl --shutdown`. Without this, WSL2 gets half the host RAM and
   the full stack does not fit (see [troubleshooting](#8-troubleshooting)).
3. *Windows*: install **Docker Desktop** ≥ 4.30. In Settings:
   * General → **Use the WSL 2 based engine**: on.
   * Resources → WSL integration → **Ubuntu-24.04**: on.
   * Resources → Advanced → **Disk image location**: if C: has less than 60 GB free, move it to
     a drive that does. Docker's disk image grows with every build.
4. *Ubuntu*: install the base tools and make `~/.local/bin` part of `PATH`:
   ```bash
   sudo apt update && sudo apt install -y make git shellcheck curl unzip
   mkdir -p ~/.local/bin
   grep -q 'local/bin' ~/.bashrc || echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
   . ~/.bashrc
   ```
5. *Ubuntu*: keep LF line endings, then clone **inside the WSL filesystem**:
   ```bash
   git config --global core.autocrlf false
   mkdir -p ~/projects && cd ~/projects
   git clone https://github.com/Subhashhari/tatkal-guard.git
   cd tatkal-guard
   ```
6. *Ubuntu*: install the pinned tool binaries (amd64):
   ```bash
   . deploy/versions.env
   curl -LsSf "https://astral.sh/uv/${UV_VERSION}/install.sh" | sh
   curl -Lo ~/.local/bin/kind "https://kind.sigs.k8s.io/dl/${KIND_VERSION}/kind-linux-amd64"
   curl -Lo ~/.local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl"
   curl -Lo ~/.local/bin/hadolint "https://github.com/hadolint/hadolint/releases/download/${HADOLINT_VERSION}/hadolint-Linux-x86_64"
   curl -L "https://github.com/yannh/kubeconform/releases/download/${KUBECONFORM_VERSION}/kubeconform-linux-amd64.tar.gz" | tar -xz -C ~/.local/bin kubeconform
   curl -L "https://github.com/gitleaks/gitleaks/releases/download/${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION#v}_linux_x64.tar.gz" | tar -xz -C ~/.local/bin gitleaks
   chmod +x ~/.local/bin/*
   ```

---

## 2. Check the machine and the code

```bash
make doctor   # every prerequisite; prints a fix for each failure
make setup    # uv sync (all packages) + pre-commit hooks
make check    # lint + type check + unit tests + infra tests (about 3 minutes)
```

`make doctor` checks tools, Docker memory (≥ 10 GiB), Compose v2, that buildx can build both
`linux/amd64` and `linux/arm64`, that the repo is not under `/mnt/`, LF line endings, and that
the ports in [section 9](#9-where-things-are) are free. Fix every `[FAIL]` before going on.

Expected end of `make check`: every suite passes and the coverage report ends without a
failure (overall coverage gate: 85 %).

---

## 3. Vault and Jenkins

Vault holds every credential. Jenkins runs the pipeline. Both run as Docker containers on the
`tg-infra` network.

You need a Docker Hub account and an access token (Docker Hub → Account settings → Personal
access tokens, scope Read & Write).

```bash
export DOCKERHUB_USERNAME=<docker-hub-user>
export DOCKERHUB_TOKEN=<docker-hub-access-token>
export REGISTRY=docker.io/<docker-hub-user>   # where Jenkins pushes images
make infra-up
unset DOCKERHUB_TOKEN
```

`make infra-up` (`scripts/dev/infra-up.sh`):

1. Builds the Jenkins image (Jenkins LTS plus uv, kind, kubectl, Vault CLI, Trivy, gitleaks,
   hadolint, kubeconform, shellcheck).
2. Starts Vault, initialises it the first time, and unseals it.
3. Seeds random Postgres, Redis and app secrets, and the Docker Hub credentials. Existing
   secrets are never overwritten.
4. Creates two read-only AppRoles, `jenkins` and `ansible`, and writes their credentials to
   `~/.tatkalguard/`.
5. Starts Jenkins with its job defined in code (JCasC and Job DSL).

| What | Where |
|---|---|
| Jenkins UI | http://localhost:8090, user `admin`, password in `~/.tatkalguard/jenkins-admin.env` |
| Vault | http://127.0.0.1:8200, root token and unseal key in `~/.tatkalguard/vault-init.json` |
| Jenkins AppRole | `~/.tatkalguard/jenkins.env`, injected as Jenkins credentials `vault-role-id` / `vault-secret-id` |
| Ansible AppRole | `~/.tatkalguard/ansible.env` |

* **After a Docker restart** Vault and Jenkins stay stopped and Vault is sealed. Run
  `make infra-up` (starts both and unseals), or `docker start tg-vault tg-jenkins` followed by
  `bash infra/vault/unseal.sh`.
* **Docker Hub credentials added later:** existing secrets are kept, so `make infra-up` alone
  does not replace them. Write them directly:
  ```bash
  VAULT_TOKEN="$(python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.tatkalguard/vault-init.json")))["root_token"])')"
  printf '%s' "$DOCKERHUB_TOKEN" | docker exec -i -e VAULT_ADDR=http://127.0.0.1:8200 \
    -e VAULT_TOKEN="$VAULT_TOKEN" tg-vault vault kv put secret/tatkalguard/dockerhub \
    username="$DOCKERHUB_USERNAME" token=-
  ```
* **`REGISTRY` is remembered** in `~/.tatkalguard/infra.env`, so later `make infra-up` runs
  keep it without the `export`. To change it, re-run `make infra-up` with the new value;
  Jenkins is recreated with it and the new value is saved.

---

## 4. GitHub webhook through ngrok

GitHub must reach Jenkins on your machine. ngrok gives it a public HTTPS address. ngrok runs
as a container (`tg-ngrok`, official image pinned in `deploy/versions.env`) beside Jenkins, so
nothing is installed on the host. Some antivirus tools quarantine the ngrok program on Windows;
the container avoids that.

1. Sign up at https://dashboard.ngrok.com (free) and copy **Your Authtoken**.
2. Start the tunnel. The first time, pass the token; it is saved to `~/.tatkalguard/ngrok.env`:
   ```bash
   NGROK_AUTHTOKEN=<token> bash scripts/dev/tunnel.sh   # first time
   bash scripts/dev/tunnel.sh                           # afterwards
   ```
   It prints `GitHub webhook URL: https://<name>.ngrok-free.dev/github-webhook/` and returns;
   the tunnel keeps running in the background and restarts with Docker.
3. GitHub → repository → Settings → Webhooks → **Add webhook**:
   * Payload URL: the printed URL
   * Content type: `application/json`
   * Events: **Just the push event**
4. GitHub sends a ping. A green tick next to the webhook means Jenkins answered.

The free plan gives each account one fixed `ngrok-free.dev` domain, so the URL stays the same
across restarts and the webhook only needs adding once. Stop the tunnel with
`bash scripts/dev/tunnel.sh --stop` (`make infra-down` stops it too).

---

## 5. Kubernetes cluster and first deploy

### 5.1 Create the cluster

```bash
make cluster-up
```

This creates the kind cluster `tatkalguard` (1 control-plane, 2 workers; about 1 minute). If
Jenkins is running, it is connected to the cluster's Docker network with an internal kubeconfig.
If you started Jenkins after the cluster, run `make cluster-up` again.

Expected: `kubectl --context kind-tatkalguard get nodes` shows three `Ready` nodes.

### 5.2 First deploy

**Through Jenkins (the normal path).** Push to `main`, or click *Build Now* on the
`tatkalguard` job. The build:

1. Runs every check.
2. Pushes multi-arch images to Docker Hub.
3. Deploys to the cluster.
4. Verifies the release.

The first build takes longest, about 30–60 minutes, because the arm64 images are built under
emulation; later builds reuse the registry cache.

On an empty cluster, `deploy.sh` bootstraps first, because the `tatkalguard` namespace does not
exist yet. The bootstrap adds:

* ingress-nginx and metrics-server
* the namespaces
* Secrets from Vault
* Postgres and Redis
* the Ingress
* the ELK stack (about 4 GB of memory)

On a small machine, skip ELK by bootstrapping by hand once, before the first build:
`TG_OBSERVABILITY=0 TG_BOOTSTRAP=1 bash scripts/ci/deploy.sh`.

**Without a registry (local images).** Build on the host and load the images into kind:

```bash
make ml-train build                    # images local/tatkalguard-*:<sha>
set -a; . ~/.tatkalguard/ansible.env; set +a
export VAULT_ADDR=http://127.0.0.1:8200
bash scripts/ci/deploy.sh              # REGISTRY defaults to local; bootstraps if needed
```

Expected: http://localhost:8088 shows the train list with `Release <sha>` in the footer, and
`kubectl -n tatkalguard get pods` shows every pod `Running`.

### 5.3 First model promotion

The ML gate keeps the last approved model, the *champion*. A brand-new registry has none, so a
gate failure on the very first build fails the build. After the first green build on `main`,
`scripts/ci/release-done.sh` promotes that build's model to `:champion` automatically.

---

## 6. Day-to-day operations

All commands run from the repo root. Host-side Ansible needs the read-only AppRole:

```bash
set -a; . ~/.tatkalguard/ansible.env; set +a
export VAULT_ADDR=http://127.0.0.1:8200
```

| Task | Command | Result |
|---|---|---|
| Release (normal) | `git push origin main` | Jenkins: checks → build → gates → push → deploy → verify |
| Release by hand | `bash scripts/ci/deploy-zero-downtime.sh` | rolling update; fails if the probe saw any non-2xx answer |
| Apply data-store or add-on changes | `TG_BOOTSTRAP=1 bash scripts/ci/deploy.sh` | re-applies Postgres, Redis, ingress, Secrets and (unless `TG_OBSERVABILITY=0`) ELK; a normal deploy only updates the app services |
| Verify a release | `bash scripts/ci/verify.sh` | Job `verify-<sha>`: rollout, smoke booking, 300-attempt burst, invariants, model version, 5xx ratio ≤ 2 % |
| Roll back | `bash scripts/ci/rollback.sh` | restores every Deployment to the previous release (image **and** config), logs `rollback_triggered` |
| Current release | `kubectl -n tatkalguard get cm tatkalguard-release -o yaml` | `app_current`, `app_previous`, `model_current`, `model_previous` |
| Surge demo | `bash scripts/demo/surge.sh` | seed train, prescale up, 1,000 Locust users, prescale down |
| Watch autoscaling | `kubectl -n tatkalguard get hpa -w` | replicas per service |
| Pre-scale by hand | `kubectl -n tatkalguard create job up1 --from=cronjob/prescale-up-tatkal-ac` | HPA `minReplicas` raised to the surge minimums |
| Rollback demo | `bash scripts/demo/break_release.sh`, then push | verification fails, Jenkins rolls back; `--undo` reverts |
| Log an event | `bash scripts/ci/event.sh release_deployed --to <sha>` | event Job; appears on the Kibana dashboard |
| Kibana | http://localhost:8088/kibana/ | dashboard "TatkalGuard — Surge Control" |
| Delete the cluster | `make cluster-down` | frees 4–5 GB of memory |
| Stop Vault and Jenkins | `make infra-down` | data is kept in Docker volumes |

Settings worth knowing:

* **Pre-scaling windows** are in `deploy/ansible/inventory/group_vars/all/surge.yml`.
  CronJobs `prescale-{up,down}-tatkal-{ac,non-ac}` run at 09:55/10:30 and 10:55/11:30
  Asia/Kolkata.
* **Simulator trust.** The demo cluster trusts the simulator's `X-Sim-Client-Ip` header,
  because one Locust pod would otherwise look like a single client. Set
  `TG_SIMULATOR_TRUST=false` before deploying anywhere that is not a demo.
* **Local images on the nodes.** With `REGISTRY=local`, `deploy.sh` keeps only the current and
  previous release's images on the nodes (rollback needs the previous one). Set
  `TG_KEEP_NODE_IMAGES=1` to keep everything.
* **Demo UNSTABLE build.** Jenkins → *Build with Parameters* → `ML_LABEL_NOISE=0.35` makes the
  model gate fail. The build ends UNSTABLE, keeps the champion model and still ships the app.

---

## 7. Local stacks without Kubernetes

Compose stacks for development. They do not need Vault, Jenkins or kind.

| Command | What runs | URL |
|---|---|---|
| `make ml-train build` | trains the model and builds every image for this machine's architecture | — |
| `make up` / `make down` | full app | http://localhost:8080 |
| `make seed` | demo train opening in 60 s (`bash scripts/dev/seed.sh <id> <seats> <opens_in_s>`) | — |
| `make elk-up` | full app plus Elasticsearch, Logstash, Kibana, Filebeat | http://localhost:5601 |
| `make test-integration` | integration tests against Postgres and Redis | — |
| `make test-e2e` | end-to-end tests on the full stack | — |
| `make test-concurrency` | 5,000 simultaneous bookings on 100 seats | — |
| `make ci` | everything Jenkins runs before Push | — |

---

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `bash\r: No such file or directory`, `$'\r': command not found`, or a container exits at once with `exec format error` on a script | Windows line endings (CRLF) in a checked-out file | `git config --global core.autocrlf false`, then in the repo `git rm --cached -r -q . && git reset --hard` |
| `permission denied while trying to connect to the Docker daemon socket` | Docker Desktop not running, or WSL integration off for this distro | Start Docker Desktop. Windows: Settings → Resources → WSL integration → enable Ubuntu → Apply. Then open a new shell |
| Pods `Pending` or `OOMKilled`, Elasticsearch restarting, `make doctor` reports Docker memory < 10 GiB | Docker has too little memory | Windows: set `memory=12GB` in `%UserProfile%\.wslconfig`, then `wsl --shutdown` in PowerShell. macOS: Docker Desktop → Resources → Memory ≥ 12 GB. On a 16 GB machine, skip ELK (`TG_OBSERVABILITY=0`) or run `make infra-down` during the surge demo |
| `bind: address already in use` / `port is already allocated` | another process holds 8080, 8088, 8090, 8200 or another port in [section 9](#9-where-things-are) | `make doctor` names the port. macOS: `lsof -nP -iTCP:<port> -sTCP:LISTEN`. Windows: `netstat -ano \| findstr :<port>` in PowerShell, then stop that process |
| `exec format error` when a pod or container starts on an Apple Silicon Mac | an amd64-only image | Use images pushed by Jenkins (multi-arch): `docker buildx imagetools inspect docker.io/<user>/tatkalguard-web:<sha>` must list `linux/arm64`. Locally built images on the Windows PC are amd64 only; rebuild on the Mac with `make build` |
| `make doctor`: buildx cannot build `linux/arm64` | QEMU emulation missing (plain Docker Engine) | `docker run --privileged --rm tonistiigi/binfmt --install all` |
| After a Docker Desktop restart: `kubectl` connection refused, the app at :8088 is gone, Jenkins deploy fails | the kind node containers did not come back cleanly | `make cluster-down && make cluster-up`, then redeploy: `bash scripts/ci/deploy.sh` (it bootstraps the empty cluster) or re-run the last Jenkins build. Run `make infra-up` first: Vault and Jenkins stay stopped after a restart |
| Jenkins: `permission denied` on secrets, Vault `503 Vault is sealed`, or `container ... is not running` from `unseal.sh` | Vault (and Jenkins) stopped or sealed after a Docker restart | `make infra-up` |
| GitHub webhook shows a red cross | the tunnel is not running (stopped by `make infra-down`, or Docker restarted before it was started) | `bash scripts/dev/tunnel.sh`; check the printed URL matches the webhook's Payload URL |
| Push stage: `unauthorized: incorrect username or password` | wrong Docker Hub credentials in Vault | rewrite `secret/tatkalguard/dockerhub` ([section 3](#3-vault-and-jenkins)) |
| ML stage fails with "no approved model to fall back to" | the model gate failed and no `:champion` exists yet | Rebuild with `ML_LABEL_NOISE=0`. The first green build on `main` creates the champion |
| Verification fails with `model version` mismatch | the model image was built from older training output | `make ml-train build` again; `build.sh` warns when `ml/artifacts/metadata.json` does not match the commit |
| Disk full; Docker or WSL stops responding | Docker's disk image filled the drive | `docker system prune` (removes stopped containers and dangling images). Windows: move the disk image (Docker Desktop → Resources → Advanced) |
| `ansible.cfg` ignored, roles not found | running Ansible directly instead of through the scripts | Use `scripts/ci/*.sh`; they set `ANSIBLE_*` variables via `scripts/ci/lib/ansible.sh` |

---

## 9. Where things are

| Host port | What |
|---|---|
| 8080 | Compose app (dev, E2E) |
| 18000 | Compose booking-api (concurrency gate) |
| 55432 / 56379 | Compose test Postgres / Redis |
| 5601 / 9200 | Compose Kibana / Elasticsearch |
| **8088** | kind Ingress: `/` app, `/kibana/` Kibana |
| 16443 | kind API server |
| 8090 | Jenkins (UI and `/github-webhook/`) |
| 8200 | Vault (127.0.0.1 only) |

| Path | Contents |
|---|---|
| `services/` | booking-api, queue-service, bot-detector, payment-mock, web |
| `libs/` | shared code: contracts, logging, behaviour profiles, bot features |
| `ml/` | training, evaluation and quality gate (`gates.yaml`) |
| `simulator/` | Locust human and bot users |
| `tools/ops/` | seeding, pre-scaler, release verifier, invariants, events |
| `deploy/compose/` | Compose stacks (dev, test, E2E, concurrency gate, ELK) |
| `deploy/kind/` | kind cluster definition |
| `deploy/ansible/` | playbooks, roles, inventory and settings (`inventory/group_vars/all/`) |
| `infra/` | Vault bootstrap and policies; Jenkins image, JCasC and job |
| `observability/` | Logstash pipeline, index template, Kibana dashboard, setup script |
| `scripts/ci/` | one script per Jenkins stage |
| `scripts/dev/`, `scripts/demo/` | developer and demo helpers |
| `~/.tatkalguard/` | secrets: Vault init file, AppRole and Jenkins admin credentials (outside the repo) |
