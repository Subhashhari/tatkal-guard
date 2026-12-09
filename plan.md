# TatkalGuard — Implementation Plan

> A surge-proof, bot-resistant Tatkal-style train ticket booking platform with a fully automated DevOps pipeline.
> Built for CSE 816 (Software Production Engineering) final project.

---

## How to use this plan (rules for the implementing agent)

1. Execute milestones **strictly in order** (Section 7). Do not start milestone N+1 until every acceptance criterion of milestone N passes.
2. At the end of every milestone, run `make check` plus the extra suites listed for that milestone. All must pass. Then commit with the message `M<N>: <milestone title>` on `main`.
3. Every name in this plan is part of the contract: file paths, env var names, endpoint paths, error codes, log event names and SQL column names. Do not rename them. If a name must change, update this plan in the same commit.
4. If something is not specified here, use the default stated in Section 9 ("Assumptions"). Do **not** add features beyond this plan. Put any new question in `docs/open-questions.md`, choose the most conservative default, and continue.
5. Never commit secrets. Real secret values only ever exist in Vault, in gitignored `.env` files or in Jenkins credentials. `gitleaks` must pass on every commit.
6. Every Jenkins stage must call a script in `scripts/ci/`. The same script must run locally, so that CI behaviour can always be reproduced on a developer machine.
7. Pin every dependency and image version. Record image/tool versions in `deploy/versions.env` (one `NAME=version` per line) in M0. Pick the latest stable release within the major version named in Section 0.

---

## 0. Tech stack and constraints

| Concern | Choice | Rationale |
|---|---|---|
| Language | **Python 3.12** for every service, ML code, ops tooling, simulator and tests | One toolchain for an autonomous agent. scikit-learn and Locust are Python-native. |
| Web framework | **FastAPI** + **uvicorn** (`uvicorn[standard]`), **Pydantic v2**, `pydantic-settings` | Async I/O handles thousands of concurrent waiting connections. Pydantic models double as API contracts. |
| Package/workspace manager | **uv** workspace (single `uv.lock` at the root) | Fast, reproducible installs in CI. One lockfile covers every package. |
| Database | **PostgreSQL 16** via **SQLAlchemy 2.x Core** (no ORM) on the **asyncpg** driver. Migrations with **Alembic**. | Correct seat allocation needs explicit SQL (`FOR UPDATE SKIP LOCKED`, partial unique indexes). The ORM would hide that SQL. |
| Queue / cache | **Redis 7** (`redis.asyncio`), with atomic Lua scripts | Required by the spec. Sorted sets give a fair FIFO waiting room. |
| Tokens | **PyJWT** (HS256) | Admission tokens connect the waiting room to the booking API without shared state. |
| HTTP clients | **httpx** (async) | Shared by service-to-service calls and tests. `respx` mocks it. |
| Logging | **structlog** → JSON on stdout | Collected by Filebeat. No log files inside containers. |
| ML | **scikit-learn** (`StandardScaler` + `LogisticRegression`), numpy, pandas, joblib | Trains in seconds, so retraining on every CI build is cheap. Deterministic with a fixed seed. Interpretable "reasons" for blocks. |
| Load simulator | **Locust** | Required by the spec. |
| Web UI | Static HTML + vanilla JS served by **nginx** (no build step). nginx also reverse-proxies `/api/*`. | The guidelines require that "upon refreshing the application, the new changes should be visible". A minimal UI with a release banner shows this. |
| Containers | Docker + Docker Compose v2. **macOS:** Docker Desktop (Colima or OrbStack also work). **Windows:** Docker Desktop with the WSL2 backend and WSL integration enabled for Ubuntu. **Linux:** Docker Engine. | Same Docker CLI/Compose behaviour on every OS. The design never relies on host networking or bind-mounting host paths into CI containers, which behave differently on Docker Desktop. |
| Registry | Docker Hub | Required by the guidelines. |
| CI/CD | **Jenkins LTS** (JDK 21) in Docker, configured as code (JCasC + Job DSL). Declarative `Jenkinsfile`. Trigger: "GitHub hook trigger for GITScm polling". | Required by the guidelines. |
| Config management | **Ansible** (`ansible-core` 2.17+, collections `kubernetes.core`, `community.hashi_vault`), with roles | Required by the guidelines. Roles earn "advanced features" marks. Installed as a pinned uv dev dependency, so `uv run ansible-playbook` works on macOS and inside WSL2. Ansible has no native Windows control node, so Windows users run every command from the WSL2 Ubuntu shell. |
| Orchestration | **Kubernetes in Docker via kind** (1 control-plane + 2 worker nodes, defined in `deploy/kind/cluster.yaml`). ingress-nginx and metrics-server are installed by the Ansible role `cluster_addons`. Manifests are Jinja templates inside Ansible roles. **No Helm.** | See §0.2. kind runs each Kubernetes node as a Docker container, so it behaves the same on macOS (Intel and Apple Silicon), Windows and Linux. The cluster is created from a file in the repo, so the agent can script it end to end. Helm would duplicate what Ansible already does. |
| Secrets | **HashiCorp Vault 1.x** (server mode, file storage, KV v2, AppRole auth) | Required by the spec. Earns "advanced features" marks. |
| Logging stack | **Elastic Stack 8.x** (Elasticsearch, Logstash, Kibana, Filebeat). All four share one exact version. | Required by the guidelines. |
| Quality tooling | ruff (lint + format), mypy `--strict`, pytest, pytest-asyncio, pytest-cov, fakeredis, respx, hadolint, yamllint, ansible-lint, kubeconform, gitleaks, Trivy, pre-commit | See Section 8. |

**Avoid:** Celery, Kafka, the SQLAlchemy ORM in the booking path, Helm, service meshes, privileged Docker-in-Docker, Bitnami images (use official images: `postgres`, `redis`, `nginx`, `python:3.12-slim`, `docker.elastic.co/*`, `hashicorp/vault`, `jenkins/jenkins`), and any real payment SDK.

### 0.1 Supported platforms

| | macOS (Intel or Apple Silicon) | Windows 10/11 | Linux |
|---|---|---|---|
| Shell for every command | Terminal (zsh/bash) | **WSL2 Ubuntu 24.04 shell** (never PowerShell/cmd) | bash |
| Docker | Docker Desktop ≥ 4.30 (or Colima/OrbStack) | Docker Desktop ≥ 4.30, WSL2 backend, WSL integration on for Ubuntu | Docker Engine + compose plugin |
| Docker VM resources | Docker Desktop → Resources: ≥ 6 CPUs, ≥ 12 GB RAM, ≥ 60 GB disk | `%UserProfile%\.wslconfig`: `memory=12GB`, `processors=6` | n/a |
| Where to clone the repo | anywhere under `$HOME` | **inside the WSL2 filesystem** (`~/projects/tatkal-guard`), **not** `/mnt/c/...`. Windows-drive mounts are slow and lose executable bits. | anywhere |
| Host tools (pinned in `deploy/versions.env`) | `brew install kind kubectl uv shellcheck` (git and make come with Xcode CLT) | `apt install make git shellcheck`; install `kind`, `kubectl` and `uv` from their release binaries (amd64) | same as Windows |
| Host machine | ≥ 16 GB RAM (24 GB+ recommended for the full ELK + surge demo) | ≥ 16 GB RAM | ≥ 16 GB RAM |

`scripts/dev/doctor.sh` checks every prerequisite and prints a fix for each failure: tool versions (incl. `ngrok`), Docker memory ≥ 10 GB, free ports, repo not under `/mnt/`, LF line endings, and `docker buildx ls` listing both `linux/amd64` and `linux/arm64`. Docker Desktop ships QEMU emulation. On plain Docker Engine the fix is `docker run --privileged --rm tonistiigi/binfmt --install all`. Run it first on any new machine.

**Portability rules (mandatory; checked by `tests/infra/test_portability.py`):**
1. `.gitattributes` contains `* text=auto eol=lf`, plus `*.ps1 eol=crlf` if any are ever added. Shell scripts and Dockerfiles must have LF endings, or they break inside Linux containers.
2. Host-run shell scripts (`scripts/**`) must work with **bash 3.2** (the macOS default) and BSD userland. Do not use `declare -A`, `mapfile`/`readarray`, `${var,,}`, `sed -i`, `readlink -f`, `grep -P`, `date -d`, `stat -c` or `realpath --relative-to`. Do file edits and date math in Python (`uv run python -c` or a helper in `tools/ops`).
3. Always invoke scripts as `bash scripts/...` (from the Makefile, the Jenkinsfile and the docs), so a lost executable bit never matters. Executable bits are still committed (`git add --chmod=+x`).
4. The Makefile must be compatible with **GNU make 3.81** (the macOS default). Do not use `.ONESHELL`, `!=`, `$(file ...)`, `undefine` or `.RECIPEPREFIX`.
5. Every container image used must publish **both `linux/amd64` and `linux/arm64`**. Every image this project builds must build on both. Tool downloads in Dockerfiles must use the `TARGETARCH` build arg, never hard-coded `amd64`.
6. Avoid host ports 5000 and 7000 (macOS AirPlay) and 80/443 (often taken on Windows). The host port map is fixed in §0.3.
7. No compose file used by CI may bind-mount a path from the repo or the host, apart from the Docker socket. Config is baked into images or stored in named volumes. CI runs inside the Jenkins container, where repo paths are not host paths.
8. No `/etc/hosts` edits are required. Everything is reached at `localhost:<port>`, and the Ingress uses path-based routing.

### 0.2 Why kind, and not Minikube or Docker on its own

| Option | Verdict | Reason |
|---|---|---|
| **Docker Compose / Swarm only** | Not acceptable for deployment | The guidelines name Kubernetes and give marks for HPA. Compose has no autoscaling and no readiness-gated rolling updates. Swarm has rolling updates but no autoscaler. Compose is **still used** for local dev and for the CI test stacks. |
| **Docker Desktop's built-in Kubernetes** | Fallback only | Works on macOS and Windows, but it is switched on through a GUI toggle (the agent can't script or reset it), its version is tied to the Docker Desktop release, it doesn't exist on Colima or Linux Docker Engine, and ingress plus metrics-server must be installed by hand anyway. |
| **Minikube** | Workable, but not chosen | On macOS and Windows with the Docker driver, reaching the Ingress needs `minikube tunnel`, a long-running process that needs admin rights. Its kubeconfig points at `127.0.0.1:<random port>`, which a Jenkins container can't reach without host networking. Addons are convenient, but they are not infrastructure-as-code. |
| **kind (chosen)** | Recommended | This is "Kubernetes through Docker itself": each node is a Docker container on the Docker you already have, with no extra VM. The cluster is declared in a YAML file in the repo. `extraPortMappings` exposes the Ingress on `localhost:8088` with no tunnel or admin rights. `kind get kubeconfig --internal` gives Jenkins (on the `kind` Docker network) a working kubeconfig. Multi-node clusters make rolling updates and PDBs realistic. Create/delete takes about 1 minute. The Kubernetes project uses it for its own CI. |

kind's trade-off is that it has no addons. ingress-nginx (kind provider manifest) and metrics-server (with `--kubelet-insecure-tls`) are installed by the Ansible role `cluster_addons`, which also adds to the "roles" rubric item. kind includes the `standard` StorageClass (local-path-provisioner) for the Postgres and Elasticsearch PVCs.

### 0.3 Host port map (fixed)

| Host port | What | Used by |
|---|---|---|
| 8080 | Compose `web` (dev/CI stack) | browser, E2E tests |
| 18000 | Compose `booking-api` (direct) | concurrency gate |
| 55432 / 56379 | Compose test Postgres / Redis | integration tests |
| 5601 / 9200 | Compose Kibana / Elasticsearch (dev ELK) | browser, `check_dashboard_data.py` |
| **8088** | kind Ingress HTTP → `/` app, `/kibana/` Kibana | browser, demo, zero-downtime probe |
| 16443 | kind API server | host `kubectl` |
| 8090 | Jenkins UI + `/github-webhook/` | browser, tunnel |
| 8200 | Vault (bound to 127.0.0.1) | host `vault` CLI |

### 0.4 Performance targets (used by tests and gates)
- The concurrency gate (5,000 simultaneous booking requests on 100 seats) finishes in < 120 s on a host meeting §0.1, on both macOS and Windows.
- Bot-detector `/v1/score` p95 < 20 ms in-cluster. Booking-api's call to it times out after 100 ms.
- Booking-api p95 < 500 ms at 200 concurrent Locust users (measured, not gated, in M10).

---

## 1. Overview

### 1.1 Goals
1. **Correctness under surge.** A seat is never sold twice. A retried request or payment never creates a second booking. This is proven in CI on every build by a 5,000-request / 100-seat concurrency gate that must yield **exactly 100** confirmed bookings with **zero** duplicate seats.
2. **Fair admission.** A Redis-backed waiting room admits users FIFO at a controlled rate once Tatkal opens.
3. **Bot resistance.** An ML bot detector scores each booking attempt and blocks likely bots. The model is retrained in CI and **blocked from release** if it flags too many real users or misses too many bots. In that case the previous approved model stays in service and the build is marked UNSTABLE (MLOps, §2.6).
4. **Full DevOps automation** (course requirement). A push to GitHub triggers Jenkins: lint → test → train/gate → build → concurrency gate → scan → push to Docker Hub → Ansible deploy to Kubernetes (rolling, zero downtime) → post-deploy verification → automatic rollback on failure.
5. **Elastic capacity.** A scheduled job pre-scales pods before booking opens. HPA handles anything beyond that.
6. **Observability.** All service logs flow Filebeat → Logstash → Elasticsearch → Kibana. Dashboards show bookings/sec, seats left, queue length, bots blocked, pod scaling, error rate and deploy/rollback events.
7. **Security.** Every credential lives in Vault. CI scans for leaked secrets and vulnerable images (DevSecOps).

### 1.2 Scope
- Microservices: `queue-service`, `booking-api`, `bot-detector`, `payment-mock`, `web` (UI + reverse proxy).
- Data stores: PostgreSQL (bookings) and Redis (queue, rate counters, payment idempotency).
- ML pipeline: synthetic data generation, training, evaluation and gate (`ml/`).
- Locust simulator with human and bot user classes (`simulator/`).
- Ops tooling: pre-scaler, release verifier, invariant checker, seeding (`tools/ops`).
- Infrastructure as code: Docker Compose (dev/CI), Ansible roles (K8s), Jenkins (JCasC), Vault bootstrap, ELK config and Kibana dashboards.
- Documentation: README, runbook and a demo script that maps every rubric item to a demonstrable step.

### 1.3 Non-goals (do NOT build)
- Real payment gateways, real IRCTC/railway integration, PNR generation that follows real formats.
- Real user authentication, KYC, CAPTCHA. Users are identified by an `X-User-Id` header (see Assumption A6).
- Multiple coach classes, quotas, berth preferences, waitlists, cancellations, refunds, multi-passenger bookings.
- Database replication/HA, Redis clustering, multi-node or cloud Kubernetes, multi-region.
- HPA on custom metrics (queue length). HPA uses CPU only.
- Vault Agent sidecar injection (secrets reach pods as K8s Secrets written by Ansible).
- Elasticsearch security/TLS inside the cluster (see Assumption A14).
- UI polish, mobile clients, i18n.
- A continuously running in-cluster "release guard" (excluded by decision R5). Rollback is driven by the post-deploy verification stage.

---

## 2. Architecture

### 2.1 Runtime components

| Component | Responsibility | Talks to |
|---|---|---|
| `web` (nginx) | Serves the static UI and `/version.json`. Reverse-proxies `/api/queue/` → queue-service and `/api/booking/` → booking-api (prefix stripped). Sets `X-Forwarded-For` and `X-Request-Id`. | queue-service, booking-api |
| `queue-service` | Waiting room: join, position, FIFO admission at `ADMIT_RATE_PER_SEC` after `tatkal_opens_at`, issues signed admission tokens, per-IP join rate limit, logs `queue_snapshot` every 2 s. | Redis, booking-api (train catalogue) |
| `booking-api` | Train catalogue, seat reservation (atomic SQL), idempotency, calls bot-detector and payment-mock, confirms/releases seats, hold sweeper, payment reconciliation, `inventory_snapshot` logs, admin invariants endpoint. | PostgreSQL, bot-detector, payment-mock |
| `bot-detector` | Extracts features from request telemetry plus Redis rate counters and scores with the model loaded from `MODEL_DIR`. The model is copied there at pod start from the separate model image (D7). Returns probability, verdict and reasons. | Redis |
| `payment-mock` | Simulated payment with configurable latency and failure rate. Idempotent per `Idempotency-Key` (Redis `SET NX`). | Redis |
| PostgreSQL | System of record for trains, seats, bookings and idempotency keys. | — |
| Redis | Queue sorted sets, admission records, rate counters, payment idempotency, leader locks. | — |
| CronJobs `prescale-up` / `prescale-down` | Before/after each Tatkal window, patch HPA `minReplicas` (ops image). | K8s API |
| HPA | CPU-based autoscaling of booking-api, queue-service, bot-detector and web. | metrics-server |
| Filebeat → Logstash → Elasticsearch → Kibana | Log shipping, parsing, storage, dashboards. | all pods' stdout |
| Locust simulator | Generates human and bot traffic (local, or a K8s Job for verification). | web (ingress) |
| Jenkins | CI/CD orchestration. | GitHub, Docker, Vault, Ansible → K8s |
| Vault | Secret storage. Read by Jenkins (CLI, AppRole) and Ansible (`community.hashi_vault`). | — |

### 2.2 Runtime diagram

```mermaid
flowchart LR
  subgraph Clients
    U["Browser (real user)"]
    L["Locust simulator (humans + bots)"]
  end

  subgraph K8S["Kubernetes namespace: tatkalguard"]
    ING["ingress-nginx on localhost:8088 (kind port mapping)"]
    WEB["web: nginx static UI + /api reverse proxy"]
    Q["queue-service"]
    B["booking-api"]
    BD["bot-detector (model from initContainer: tatkalguard-bot-model image)"]
    P["payment-mock"]
    R[("Redis")]
    PG[("PostgreSQL")]
    CJ["CronJobs prescale-up / prescale-down"]
    HPA["HorizontalPodAutoscalers"]
  end

  subgraph OBS["Kubernetes namespace: observability"]
    FB["Filebeat DaemonSet"] --> LS["Logstash"] --> ES[("Elasticsearch")] --> KB["Kibana dashboards"]
  end

  U --> ING
  L --> ING
  ING --> WEB
  WEB -->|"/api/queue/*"| Q
  WEB -->|"/api/booking/*"| B
  Q --> R
  Q -->|"GET train schedule (cached)"| B
  B -->|"POST /v1/score"| BD
  BD --> R
  B -->|"POST /v1/payments (Idempotency-Key)"| P
  P --> R
  B --> PG
  CJ -->|"patch minReplicas"| HPA
  HPA -. scales .-> B
  HPA -. scales .-> Q
  HPA -. scales .-> BD
  K8S -. "stdout JSON logs" .-> FB
```

### 2.3 Booking flow (sequence)

```mermaid
sequenceDiagram
  autonumber
  participant C as Client (UI / Locust)
  participant Q as queue-service
  participant B as booking-api
  participant BD as bot-detector
  participant P as payment-mock
  participant DB as PostgreSQL

  C->>Q: POST /v1/queue/{train}/join (X-User-Id)
  Q-->>C: 202 WAITING {position}
  loop poll every 1-3 s
    C->>Q: GET /v1/queue/{train}/status
  end
  Note over Q: Admitter (leader) ZPOPMIN N/sec after opens_at
  Q-->>C: 200 ADMITTED {admission_token}
  C->>B: POST /v1/bookings (Bearer token, Idempotency-Key, telemetry)
  B->>B: verify token, idempotency begin (IN_PROGRESS)
  B->>BD: POST /v1/score (timeout 100 ms, fail-open)
  BD-->>B: {is_bot:false}
  B->>DB: single-statement HOLD (FOR UPDATE SKIP LOCKED) + INSERT booking PENDING_PAYMENT
  B->>P: POST /v1/payments (Idempotency-Key = booking:{id}), up to 3 attempts
  P-->>B: SUCCEEDED {payment_id}
  B->>DB: conditional UPDATE booking CONFIRMED, seat BOOKED
  B->>B: idempotency complete (store response)
  B-->>C: 201 {booking_id, seat_no, status: CONFIRMED}
```

### 2.4 CI/CD diagram

```mermaid
flowchart TD
  GH["git push to GitHub main"] -->|webhook| J["Jenkins pipeline"]
  J --> S1["Setup: uv sync --frozen"]
  S1 --> S2["Static analysis (parallel): ruff, mypy, hadolint, yamllint, ansible-lint, kubeconform, gitleaks"]
  S2 --> S3["Unit tests + coverage"]
  S3 --> S4["Train bot model + quality gate"]
  S4 -->|"gate passes: MODEL_TAG = this SHA (candidate)"| S5["Build images tagged with git SHA (+ model image if candidate)"]
  S4 -->|"gate fails: build UNSTABLE, MODEL_TAG = current champion"| S5
  S4 -->|"gate fails and no champion exists"| FAIL["Build FAILED, nothing released"]
  S5 --> S6["Integration tests (compose: postgres, redis)"]
  S6 --> S7["E2E tests + concurrency gate 5000 to 100 seats (compose full stack)"]
  S7 -->|"!= 100 or duplicates"| FAIL
  S7 --> S8["Trivy image scan (CRITICAL fails)"]
  S8 --> S9["Push to Docker Hub (creds from Vault)"]
  S9 --> S10["Ansible deploy.yml: secrets from Vault, migrations Job, rolling update"]
  S10 --> S11["Verify release Job: smoke + short Locust + invariants + error rate from ES"]
  S11 -->|fail| RB["Ansible rollback.yml: redeploy previous tag, log rollback_triggered"]
  S11 -->|pass| OK["Release recorded in ConfigMap + release_deployed event"]
  OK -->|candidate model| PROMO["Retag model image as :champion, emit model_promoted"]
  OK -->|rejected model| REJ["Emit model_rejected (champion unchanged)"]
```

### 2.5 Key design decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **Seat allocation is a single SQL statement** that picks the lowest-numbered `AVAILABLE` seat with `FOR UPDATE SKIP LOCKED`, flips it to `HELD` and inserts the booking row, all in one transaction. | The hold is atomic. `SKIP LOCKED` stops 5,000 requests serialising on one row, and avoids the false "sold out" answers that a plain conditional `UPDATE` gives under READ COMMITTED. |
| D2 | **Defence in depth against double-selling:** the partial unique index `bookings(train_id, seat_no) WHERE status IN ('PENDING_PAYMENT','CONFIRMED')` and the unique `(user_id, idempotency_key)` on bookings. | Even an application bug cannot oversell. The database rejects it. |
| D3 | **Hold → pay → confirm**, with the payment call made **outside** any DB transaction. | Never hold DB locks across network calls. Holds that are never confirmed expire through the sweeper. |
| D4 | **Two idempotency layers:** (a) the client's `Idempotency-Key` on `POST /v1/bookings`, stored in Postgres with the response replayed; (b) booking-api → payment-mock uses key `booking:{booking_id}`, and payment-mock stores the result with `SET NX`. | Retried client requests replay the same booking. Retried payments never charge twice. Confirmation is a conditional UPDATE, so applying it twice is harmless. |
| D5 | **Admission tokens are stateless JWTs** signed by queue-service and verified by booking-api with a shared key from Vault. | booking-api scales without asking Redis on every request. Tokens expire (default 300 s). |
| D6 | **Leader-only background loops** (queue admitter, hold sweeper, snapshot reporters) use a Redis lock (`SET NX PX`) in queue-service and a Postgres advisory lock in booking-api. | With HPA there are many replicas. Admission rate and snapshots must not multiply with replica count. |
| D7 | **The model ships as its own image**, `tatkalguard-bot-model:<sha>` (`busybox` + `/model/{model.joblib,metadata.json,metrics.json}`, label `tatkalguard.model_version=<sha>`), separate from the bot-detector service image. In K8s an initContainer copies it into an `emptyDir`. In Compose a one-shot `model-init` service copies it into the named volume `tg-model`. bot-detector reads it from `MODEL_DIR`. The last approved model carries the moving tag `:champion`. Full flow in §2.6. | A failed model gate must keep the previously approved model while still deploying new app code (decision R2). Docker Hub acts as the model registry, so no MLflow server is needed. Both app and model tags are recorded per release, so rollback restores both. |
| D8 | **Feature extraction lives in a shared library** (`libs/botfeatures`) used by both training and serving. | Prevents training/serving skew. |
| D9 | **Bot check fails open** (100 ms timeout). `BOT_CHECK_MODE` = `enforce` / `shadow` / `off`. | A detector outage must not stop real users booking during the 10-minute Tatkal window (Assumption A9). `shadow` is used in the concurrency gate to isolate the seat invariant. |
| D10 | **Ansible renders Jinja K8s manifests through one generic `app_service` role**, reused for every microservice. | Modular (rubric). One place defines probes, rolling strategy, resources, PDB and HPA. |
| D11 | **Zero-downtime rollout:** `maxUnavailable: 0`, `maxSurge: 1`, readiness probes on dependencies, `preStop` sleep 5 s, graceful uvicorn shutdown, PDB `minAvailable: 1`, ≥ 2 replicas, and expand/contract-only DB migrations. | "Live patching" (rubric). The new release is visible on refresh with no failed requests. |
| D12 | **Rollback redeploys the previous release** recorded in ConfigMap `tatkalguard-release` (`app_current`, `app_previous`, `model_current`, `model_previous`). | Deterministic, testable and covers all services at once. Per-deployment `rollout undo` could leave services on mixed versions. |
| D13 | **Ops actions run inside the cluster as K8s Jobs** (verify, events) using the `tatkalguard-ops` image. Jenkins only talks to the K8s API through Ansible. | Avoids host↔cluster networking issues. Job output is logged as JSON and reaches ELK. |
| D14 | **Logs are the metrics source.** Services emit periodic `inventory_snapshot`, `queue_snapshot` and `heartbeat` events. Kibana aggregates them. | Satisfies "logs → ELK → Kibana" without adding Prometheus. Pod counts come from the unique count of `pod` in heartbeats. |
| D15 | **Every Jenkins stage is a script in `scripts/ci/`.** | Local reproducibility, and a thin, readable Jenkinsfile. |
| D16 | **kind is the Kubernetes target** (see §0.2). | Identical on macOS, Windows (WSL2) and Linux, and fully scriptable. |
| D17 | **No host networking anywhere.** Jenkins and Vault run on a user-defined Docker network `tg-infra`. `scripts/dev/infra-up.sh` also connects Jenkins to the `kind` network, and Jenkins uses the `--internal` kubeconfig (`https://tatkalguard-control-plane:6443`). | `network_mode: host` behaves differently (or not at all) on Docker Desktop for macOS and Windows. User-defined networks behave the same everywhere. |
| D18 | **Test with native images, push multi-arch.** Build/test stages use plain `docker build` for the native architecture (fast, loaded locally). The push stage rebuilds and pushes every image with `docker buildx build --platform "$PLATFORMS" --push`, where `PLATFORMS` defaults to `linux/amd64,linux/arm64`. It uses builder `tg-multi` (docker-container driver, created idempotently) and a registry cache (`--cache-from/--cache-to type=registry,ref=$REGISTRY/tatkalguard-<svc>:buildcache,mode=max`). `PLATFORMS=` (empty) pushes native only, for fast local iteration. | Windows (amd64) is the primary machine, but every pushed tag must also run on an Apple Silicon Mac (decision R3). One multi-arch manifest per tag means either machine can pull any release. The registry cache keeps the emulated arm64 build incremental. |
| D19 | **In Compose, logs reach Filebeat through a shared named volume** (`LOG_FILE=/var/log/tatkalguard/<service>.log`, written in addition to stdout). In Kubernetes, Filebeat reads `/var/log/containers` inside the kind nodes. | Reading `/var/lib/docker/containers` from a container does not work reliably on Docker Desktop for macOS/Windows. Named volumes work the same everywhere. |
| D20 | **The bot check fails open** (R4) and **auto-rollback is limited to the post-deploy verification window** (R5). | Confirmed by the user on 2026-12-02. See §9.2. |

### 2.6 Model promotion flow (champion / challenger)

Every build trains a **challenger** model. The **champion** is the last model that passed its gate **and** whose release passed post-deploy verification.

| Situation | `MODEL_STATUS` | `MODEL_TAG` used for tests and deploy | Build result | After successful verification |
|---|---|---|---|---|
| Gate passes | `candidate` | this build's `GIT_SHA` (model image built, scanned and pushed as `:<sha>`) | SUCCESS | `docker buildx imagetools create -t $REGISTRY/tatkalguard-bot-model:champion $REGISTRY/tatkalguard-bot-model:<sha>`, then emit `model_promoted` |
| Gate fails (exit 2) and `:champion` exists | `rejected` | the champion's `tatkalguard.model_version` label, resolved by `scripts/ci/model-resolve.sh` | **UNSTABLE**: the pipeline continues, and app code still deploys | emit `model_rejected` with the failed gate metrics; champion unchanged |
| Gate fails and no `:champion` exists (first ever build) | — | — | **FAILURE**: "no approved model to fall back to" | — |
| ML pipeline error (exit 1) | — | — | FAILURE | — |

- Deploy always uses a **concrete** model SHA, never the moving `:champion` tag. The SHA is recorded as `model_current` in `tatkalguard-release`, so rollback restores exactly the previous pair (`app_previous`, `model_previous`).
- `verify_release.py` checks that `GET /v1/model` on bot-detector reports the expected `MODEL_TAG`.
- Jenkins build parameter `ML_LABEL_NOISE` (default `0`) is passed to `scripts/ci/ml.sh`. Setting it to `0.35` demonstrates the UNSTABLE path live.

---

## 3. Folder structure

```
tatkal-guard/
├── plan.md                              # This plan
├── README.md                            # Quickstart, architecture summary, links to docs
├── pyproject.toml                       # uv workspace root; shared ruff/mypy/pytest/coverage config
├── uv.lock                              # Single lockfile for all Python packages
├── .python-version                      # 3.12
├── Makefile                             # Developer entry points (see §6.6)
├── Jenkinsfile                          # Declarative pipeline; every stage calls scripts/ci/*.sh
├── .pre-commit-config.yaml              # ruff, ruff-format, yamllint, gitleaks, end-of-file fixers
├── .gitattributes                       # `* text=auto eol=lf` — keeps scripts runnable when cloned on Windows
├── .gitignore / .dockerignore / .editorconfig
├── .yamllint.yaml / .hadolint.yaml / .gitleaks.toml / .ansible-lint
│
├── libs/
│   ├── common/                          # tatkal_common: cross-cutting runtime utilities
│   │   ├── pyproject.toml
│   │   ├── src/tatkal_common/
│   │   │   ├── logging.py               # configure_logging(service, version) → structlog JSON; get_logger()
│   │   │   ├── settings.py              # BaseServiceSettings (SERVICE_NAME, VERSION, POD_NAME, LOG_LEVEL)
│   │   │   ├── middleware.py            # RequestIdMiddleware, AccessLogMiddleware (emits http_request)
│   │   │   ├── health.py                # build_health_router(checks: dict[str, HealthCheck])
│   │   │   ├── heartbeat.py             # run_heartbeat(interval_s) background task
│   │   │   ├── clock.py                 # Clock protocol, SystemClock, FixedClock (tests)
│   │   │   ├── leader.py                # LeaderLock protocol, RedisLeaderLock, run_as_leader()
│   │   │   └── errors.py                # ApiError exception + FastAPI handler → error envelope
│   │   └── tests/unit/
│   ├── contracts/                       # tatkal_contracts: Pydantic DTOs shared across services
│   │   ├── src/tatkal_contracts/
│   │   │   ├── booking.py               # BookingRequest, BookingResponse, Passenger, TrainOut, InvariantReport
│   │   │   ├── queue.py                 # QueueStatus, AdmissionClaims
│   │   │   ├── bot.py                   # Telemetry, BotScoreRequest, BotScoreResponse
│   │   │   ├── payment.py               # ChargeRequest, ChargeResponse
│   │   │   ├── errors.py                # ErrorCode enum, ErrorEnvelope
│   │   │   └── events.py                # LogEvent enum (every event name in §5.6)
│   │   └── tests/unit/
│   ├── botfeatures/                     # tatkal_botfeatures: feature extraction (training == serving)
│   │   ├── src/tatkal_botfeatures/
│   │   │   ├── schema.py                # RateStats dataclass, FEATURE_NAMES tuple (ordered)
│   │   │   └── extract.py               # extract(request: BotScoreRequest, rates: RateStats) -> np.ndarray
│   │   └── tests/unit/
│   └── behavior/                        # tatkal_behavior: statistical behaviour profiles (human, naive bot, stealth bot)
│       ├── src/tatkal_behavior/profiles.py  # sample_telemetry(profile, rng) and sample_timing(profile, rng)
│       └── tests/unit/
│
├── services/
│   ├── booking-api/
│   │   ├── pyproject.toml
│   │   ├── Dockerfile                   # python:3.12-slim, non-root, uvicorn
│   │   ├── alembic.ini
│   │   ├── migrations/                  # Alembic env + versions/0001_initial.py
│   │   ├── src/booking_api/
│   │   │   ├── main.py                  # create_app(container) factory; `app` for uvicorn via build_container()
│   │   │   ├── settings.py              # BookingSettings (env vars §5.7)
│   │   │   ├── container.py             # Container dataclass + build_container(settings)
│   │   │   ├── api/
│   │   │   │   ├── deps.py              # get_container, get_user_id, get_idempotency_key, get_client_ip
│   │   │   │   ├── trains.py            # GET /v1/trains, GET /v1/trains/{id}
│   │   │   │   ├── bookings.py          # POST /v1/bookings, GET /v1/bookings/{id}
│   │   │   │   └── admin.py             # POST /v1/admin/trains, GET /v1/admin/invariants, POST /v1/admin/trains/{id}/reset
│   │   │   ├── domain/
│   │   │   │   ├── models.py            # Train, Booking, BookingStatus, SeatHold, ReserveCommand, BookingOutcome
│   │   │   │   ├── ports.py             # Protocols: BookingStore, IdempotencyStore, PaymentClient, BotScorer, AdmissionVerifier
│   │   │   │   ├── service.py           # BookingService.book()/get(); pure orchestration logic
│   │   │   │   ├── idempotency.py       # request_hash(), IdempotencyDecision
│   │   │   │   └── errors.py            # Domain exceptions → ErrorCode mapping
│   │   │   ├── adapters/
│   │   │   │   ├── pg_store.py          # PgBookingStore (SQL from §5.2)
│   │   │   │   ├── pg_idempotency.py    # PgIdempotencyStore
│   │   │   │   ├── pg_leader.py         # PgAdvisoryLeaderLock
│   │   │   │   ├── payment_http.py      # HttpPaymentClient (httpx, retries with same key)
│   │   │   │   ├── bot_http.py          # HttpBotScorer (timeout, fail-open)
│   │   │   │   └── admission_jwt.py     # JwtAdmissionVerifier
│   │   │   └── workers/
│   │   │       ├── hold_sweeper.py      # expire holds + reconcile PENDING_PAYMENT with payment-mock
│   │   │       └── inventory_reporter.py# inventory_snapshot every 2 s per open train
│   │   └── tests/{unit,integration}/
│   ├── queue-service/
│   │   ├── pyproject.toml, Dockerfile
│   │   ├── src/queue_service/
│   │   │   ├── main.py, settings.py, container.py
│   │   │   ├── api/queue.py             # join/status/stats endpoints
│   │   │   ├── domain/
│   │   │   │   ├── ports.py             # QueueStore, TokenIssuer, TrainCatalog, RateLimiter
│   │   │   │   ├── service.py           # QueueService.join()/status()/stats()
│   │   │   │   └── admitter.py          # Admitter.tick(): admit up to rate*dt users per open train
│   │   │   ├── adapters/
│   │   │   │   ├── redis_queue.py       # RedisQueueStore (Lua scripts)
│   │   │   │   ├── lua/join.lua, admit.lua
│   │   │   │   ├── redis_rate_limit.py  # fixed-window per-IP limiter
│   │   │   │   ├── jwt_issuer.py        # JwtTokenIssuer
│   │   │   │   └── train_catalog_http.py# HttpTrainCatalog (calls booking-api, 30 s cache)
│   │   │   └── workers/queue_reporter.py# queue_snapshot every 2 s
│   │   └── tests/{unit,integration}/
│   ├── bot-detector/
│   │   ├── pyproject.toml, Dockerfile   # Service only; NO model inside. Readiness fails until MODEL_DIR holds a valid model
│   │   ├── src/bot_detector/
│   │   │   ├── main.py, settings.py, container.py
│   │   │   ├── api/score.py             # POST /v1/score, GET /v1/model
│   │   │   ├── model.py                 # LoadedModel.load(path); predict(features) -> (prob, reasons)
│   │   │   └── rate_counter.py          # RedisRateCounter → RateStats
│   │   └── tests/{unit,integration}/
│   ├── payment-mock/
│   │   ├── pyproject.toml, Dockerfile
│   │   ├── src/payment_mock/
│   │   │   ├── main.py, settings.py, container.py
│   │   │   ├── api/payments.py          # POST /v1/payments, GET /v1/payments/{idempotency_key}
│   │   │   ├── domain/processor.py      # PaymentProcessor (latency, failure rate, seeded RNG)
│   │   │   └── adapters/redis_store.py  # RedisPaymentStore (SET NX)
│   │   └── tests/{unit,integration}/
│   └── web/
│       ├── Dockerfile                   # nginx:stable-alpine (unprivileged), writes version.json from build args
│       ├── nginx.conf.template          # envsubst: QUEUE_UPSTREAM, BOOKING_UPSTREAM; port 8080
│       └── public/
│           ├── index.html               # Train list → queue → booking form → result; release banner
│           ├── app.js                   # Calls /api/*, collects telemetry (§5.5), polls status
│           └── styles.css
│
├── ml/
│   ├── pyproject.toml                   # tatkal_ml package
│   ├── Dockerfile.model                 # busybox (multi-arch) + ml/artifacts → /model; label tatkalguard.model_version; CMD copies /model/. → /target
│   ├── gates.yaml                       # Quality thresholds + dataset sizes + seed
│   ├── src/tatkal_ml/
│   │   ├── datagen.py                   # generate(n_humans, n_bots, seed, label_noise) -> DataFrame
│   │   ├── train.py                     # train(df, seed) -> TrainedModel (pipeline + threshold)
│   │   ├── evaluate.py                  # evaluate(model, df) -> Metrics
│   │   ├── gate.py                      # check(metrics, gates) -> GateResult
│   │   └── pipeline.py                  # CLI: python -m tatkal_ml.pipeline --out ml/artifacts --git-sha X
│   ├── artifacts/                       # gitignored; model.joblib, metadata.json, metrics.json
│   └── tests/unit/
│
├── simulator/
│   ├── pyproject.toml, Dockerfile       # tatkal_sim; image runs `locust` headless or with UI
│   ├── src/tatkal_sim/
│   │   ├── locustfile.py                # HumanUser, NaiveBotUser, StealthBotUser; weights from env
│   │   ├── flows.py                     # join → poll → book flow shared by all users
│   │   └── identity.py                  # user-id / simulated-IP generation
│   └── tests/unit/
│
├── tools/
│   └── ops/                             # tatkal_ops package + Dockerfile → image tatkalguard-ops
│       ├── src/tatkal_ops/
│       │   ├── prescale.py              # CLI: prescale --mode up|down (patch HPA minReplicas)
│       │   ├── verify_release.py        # CLI: smoke + invariants + ES error-rate check; exit 0/1
│       │   ├── invariants.py            # call /v1/admin/invariants, evaluate
│       │   ├── es_queries.py            # error_rate(window), count_events(event, window)
│       │   ├── seed.py                  # CLI: seed demo/verification trains via admin API
│       │   └── events.py                # CLI: emit release_deployed / rollback_triggered JSON log
│       └── tests/unit/
│
├── tests/                               # Cross-service suites (run against docker compose stack)
│   ├── conftest.py                      # base URLs from env, admin key, token minting helper
│   ├── e2e/
│   │   ├── test_user_flow.py            # join → admitted → book → confirmed
│   │   ├── test_bot_blocked.py          # bot telemetry → 403 BOT_SUSPECTED
│   │   ├── test_idempotent_retry.py     # same key ×10 concurrently → one booking
│   │   ├── test_payment_failure.py      # forced failure → seat released, booking FAILED
│   │   └── test_web_gateway.py          # index.html, version.json, /api proxying
│   ├── concurrency/
│   │   └── test_seat_gate.py            # 5000 requests → exactly 100 confirmed, 0 duplicates
│   └── infra/
│       ├── test_templates_render.py     # render every role template with sample vars; kubeconform
│       ├── test_rollout_policy.py       # assert maxUnavailable 0, probes, resources, PDB, HPA present
│       └── test_portability.py          # enforce §0.1 portability rules (line endings, bash 3.2, make 3.81, TARGETARCH, no repo bind mounts in CI compose)
│
├── deploy/
│   ├── versions.env                     # Pinned image/tool versions (incl. kind, kindest/node, kubectl)
│   ├── kind/
│   │   └── cluster.yaml                 # kind cluster "tatkalguard": 1 control-plane (ingress-ready, port 80→8088) + 2 workers, API on 127.0.0.1:16443
│   ├── compose/
│   │   ├── docker-compose.yml           # Full app stack (postgres, redis, 4 services, web) for dev/CI
│   │   ├── docker-compose.test.yml      # postgres + redis only (integration tests)
│   │   ├── docker-compose.elk.yml       # ES, Logstash, Kibana, Filebeat (dev log pipeline)
│   │   └── .env.example                 # Non-secret defaults; real values in gitignored .env
│   └── ansible/
│       ├── ansible.cfg
│       ├── requirements.yml             # kubernetes.core, community.hashi_vault (pinned)
│       ├── inventory/hosts.yml          # localhost, connection=local (group_vars sit beside it)
│       ├── inventory/group_vars/all/
│       │   ├── main.yml                 # namespace, registry, image_tag default, vault addr/paths
│       │   ├── services.yml             # per-service: port, replicas, resources, hpa bounds, env
│       │   └── surge.yml                # Tatkal windows: open times, prescale lead, surge minReplicas
│       ├── playbooks/
│       │   ├── bootstrap.yml            # one-time: namespaces, secrets, postgres, redis, ingress, observability
│       │   ├── deploy.yml               # per release: secrets refresh, migrate Job, app_service×N, release ConfigMap
│       │   ├── verify.yml               # run verify Job, wait, fetch logs, fail on non-zero
│       │   ├── rollback.yml             # redeploy previous tag, emit rollback_triggered
│       │   └── observability.yml        # ELK + Filebeat + dashboards
│       └── roles/
│           ├── cluster_addons/          # ingress-nginx (kind provider manifest) + metrics-server (--kubelet-insecure-tls); wait until ready
│           ├── namespace/               # Namespaces + ResourceQuota-free defaults
│           ├── vault_secrets/           # Read Vault KV → K8s Secrets (+ dockerhub imagePullSecret)
│           ├── postgres/                # StatefulSet + PVC + Service
│           ├── redis/                   # Deployment + Service (appendonly off)
│           ├── db_migrate/              # Job: alembic upgrade head using new image; wait for completion
│           ├── app_service/             # GENERIC: Deployment, Service, PDB, HPA for one microservice
│           ├── ingress/                 # Path-based Ingress: / → web (namespace tatkalguard); /kibana → kibana (observability)
│           ├── prescale/                # ServiceAccount, Role, RoleBinding, 2 CronJobs per window
│           ├── release_record/          # Read/write ConfigMap tatkalguard-release {app_current, app_previous, model_current, model_previous}
│           ├── ops_job/                 # GENERIC: run a tatkalguard-ops Job and wait; return logs
│           ├── elasticsearch/ logstash/ kibana/ filebeat/   # Observability components
│           └── kibana_dashboards/       # Import observability/kibana/saved_objects.ndjson via Job
│
├── observability/
│   ├── elasticsearch/index_template.json  # Mappings for tatkalguard-logs-* (§5.6)
│   ├── logstash/pipeline/tatkalguard.conf # beats input → filter → ES output
│   ├── filebeat/filebeat.k8s.yml        # autodiscover, decode_json_fields, add_kubernetes_metadata
│   ├── filebeat/filebeat.compose.yml    # filestream input on the shared `tg-logs` named volume (D19)
│   └── kibana/
│       ├── build_saved_objects.py       # Generates saved_objects.ndjson deterministically
│       ├── saved_objects.ndjson         # Generated and committed: data view + visualizations + dashboard
│       └── check_dashboard_data.py      # Asserts each panel's query returns data (used in M11/M15)
│
├── infra/
│   ├── jenkins/
│   │   ├── Dockerfile                   # jenkins/jenkins:lts-jdk21 + docker CLI/compose/buildx, uv, kind, kubectl, vault, trivy, gitleaks, hadolint, kubeconform, shellcheck (all via TARGETARCH)
│   │   ├── entrypoint.sh                # Runs as root: matches the docker.sock GID (differs on macOS/Windows/Linux), adds jenkins to it, drops to jenkins
│   │   ├── plugins.txt                  # Pinned plugin list
│   │   ├── casc.yaml                    # JCasC: security realm, credentials refs, Job DSL seed
│   │   ├── jobs.groovy                  # Job DSL: pipeline job `tatkalguard`, githubPush() trigger
│   │   └── docker-compose.yml           # Jenkins (host port 8090) + Vault (127.0.0.1:8200) on network tg-infra; named volumes only
│   └── vault/
│       ├── policies/{jenkins,ansible}.hcl
│       ├── bootstrap.sh                 # init (once), unseal, enable kv-v2 + approle, write policies, seed secrets
│       └── unseal.sh                    # unseal after restart using ~/.tatkalguard/vault-init.json (outside repo)
│
├── scripts/
│   ├── ci/                              # One script per Jenkins stage (see §8)
│   ├── dev/
│   │   ├── doctor.sh                    # Prerequisite checker for macOS / WSL2 / Linux (§0.1)
│   │   ├── cluster-up.sh / cluster-down.sh  # kind create/delete cluster from deploy/kind/cluster.yaml (idempotent)
│   │   ├── infra-up.sh / infra-down.sh  # Jenkins + Vault compose up; connect Jenkins to `kind` network; write internal kubeconfig into the Jenkins volume
│   │   ├── tunnel.sh                    # ngrok container (tg-ngrok) → prints the GitHub webhook URL to paste
│   │   └── up.sh / down.sh / seed.sh    # Compose app stack convenience
│   └── demo/
│       ├── surge.sh                     # Create a train opening in N minutes, trigger prescale, run Locust
│       ├── zero_downtime_probe.sh       # Hit /version.json + /api/booking/v1/trains every 100 ms; count non-2xx
│       └── break_release.sh             # Push a release with CHAOS_ERROR_RATE to demo auto-rollback
│
└── docs/
    ├── runbook.md                       # Setup from zero, daily ops, troubleshooting
    ├── demo-script.md                   # Step-by-step demo mapped to rubric items
    ├── rubric-traceability.md           # Copy of Appendix A, kept current
    └── open-questions.md                # Questions raised during implementation
```

Python packages use the `src/` layout. Workspace members: `libs/*`, `services/booking-api`, `services/queue-service`, `services/bot-detector`, `services/payment-mock`, `ml`, `simulator`, `tools/ops`.

---

## 4. Module design

### 4.1 Dependency rules

```mermaid
flowchart BT
  contracts["libs/contracts"]
  common["libs/common"] --> contracts
  botfeatures["libs/botfeatures"] --> contracts
  behavior["libs/behavior"] --> contracts & botfeatures
  booking["booking-api"] --> common & contracts
  queue["queue-service"] --> common & contracts
  bot["bot-detector"] --> common & contracts & botfeatures
  pay["payment-mock"] --> common & contracts
  ml["ml"] --> botfeatures & behavior & contracts
  sim["simulator"] --> behavior & contracts
  ops["tools/ops"] --> contracts
```

- Services **never** import one another. They communicate only over HTTP, with DTOs from `tatkal_contracts`.
- Inside a service: `api → domain ← adapters`. `domain/` imports nothing from `api/`, `adapters/`, FastAPI, SQLAlchemy, redis or httpx. It depends only on `ports.py` Protocols, `tatkal_contracts`, `tatkal_common.clock` and `tatkal_common.logging` (structlog, for domain events).
- Enforce this with a unit test per service (`tests/unit/test_architecture.py`). The test parses imports with `ast` and fails if `domain/` imports a forbidden module.

### 4.2 Dependency injection pattern (all services)

```python
# container.py
@dataclass(frozen=True)
class Container:
    settings: BookingSettings
    clock: Clock
    store: BookingStore
    idempotency: IdempotencyStore
    payments: PaymentClient
    bots: BotScorer
    admission: AdmissionVerifier
    leader: LeaderLock
    background: Sequence[BackgroundTask]   # started/stopped in lifespan
    resources: Sequence[AsyncCloseable]    # engines, redis pools, http clients

async def build_container(settings: BookingSettings) -> Container: ...  # real adapters

# main.py
def create_app(container: Container) -> FastAPI:
    # stores container on app.state; lifespan starts background tasks if settings.RUN_BACKGROUND,
    # closes resources on shutdown; registers routers, middleware, error handlers
```

- Route handlers get collaborators with `Depends(get_container)`. They never construct adapters.
- `main.py` exposes `app = create_app_from_env()` for uvicorn. This builds the container in the lifespan.
- Unit tests call `create_app(fake_container)` with in-memory fakes from `tests/unit/fakes.py` and drive it with `httpx.AsyncClient(transport=ASGITransport(app))`.
- Integration tests call `build_container()` with settings that point to the compose Postgres/Redis.
- Background workers take their collaborators as constructor arguments and expose `async def tick() -> None`, so tests call `tick()` directly instead of sleeping. The `run()` loop is a thin wrapper: `while True: await tick(); await asyncio.sleep(interval)`.

### 4.3 Public interfaces

All signatures are `async` unless noted. Types come from `domain/models.py` or `tatkal_contracts`.

#### libs/common (`tatkal_common`)
```python
def configure_logging(service: str, version: str, pod: str | None, level: str = "INFO") -> None
def get_logger(**bound: object) -> structlog.BoundLogger
class Clock(Protocol):            def now(self) -> datetime           # tz-aware UTC
class SystemClock: ...;  class FixedClock: def advance(self, seconds: float) -> None
class LeaderLock(Protocol):
    async def acquire(self, name: str, ttl_ms: int) -> bool
    async def release(self, name: str) -> None
async def run_as_leader(lock: LeaderLock, name: str, tick: Callable[[], Awaitable[None]], interval_s: float) -> None
class HealthCheck(Protocol):     async def __call__(self) -> bool
def build_health_router(ready_checks: Mapping[str, HealthCheck], version_info: Mapping[str, str]) -> APIRouter
    # GET /health/live → 200 {"status":"ok"}; GET /health/ready → 200/503 per check; GET /version
class ApiError(Exception):        def __init__(self, code: ErrorCode, status: int, message: str, retryable: bool = False, headers: dict[str,str] | None = None)
def install_error_handlers(app: FastAPI) -> None
class RequestIdMiddleware / AccessLogMiddleware      # emits event=http_request with status, latency_ms, path template
```

#### booking-api — `domain/ports.py`
```python
class BookingStore(Protocol):
    async def get_train(self, train_id: str) -> Train | None
    async def list_trains(self) -> list[TrainWithAvailability]
    async def create_train(self, cmd: CreateTrain) -> Train                 # also inserts N AVAILABLE seats
    async def reserve_seat(self, cmd: ReserveCommand) -> SeatHold | None    # None = no AVAILABLE seat
    async def count_by_status(self, train_id: str) -> SeatCounts           # available, held, booked
    async def confirm(self, booking_id: UUID, payment_id: str) -> Booking   # idempotent
    async def fail_and_release(self, booking_id: UUID, reason: str) -> Booking   # idempotent
    async def get_booking(self, booking_id: UUID) -> Booking | None
    async def expired_holds(self, now: datetime, limit: int) -> list[Booking]
    async def invariants(self) -> list[TrainInvariant]
    async def reset_train(self, train_id: str) -> None                      # non-prod only

class IdempotencyStore(Protocol):
    async def begin(self, user_id: str, key: str, request_hash: str, now: datetime) -> IdempotencyDecision
        # NEW | IN_PROGRESS | REPLAY(status_code, body) | MISMATCH
    async def complete(self, user_id: str, key: str, status_code: int, body: dict[str, Any], booking_id: UUID | None) -> None
    async def abandon(self, user_id: str, key: str) -> None   # delete IN_PROGRESS row on unexpected error

class PaymentClient(Protocol):
    async def charge(self, req: ChargeRequest, idempotency_key: str) -> ChargeResult   # raises PaymentUnavailable
    async def lookup(self, idempotency_key: str) -> ChargeResult | None

class BotScorer(Protocol):
    async def score(self, req: BotScoreRequest) -> BotVerdict | None        # None = unavailable (fail-open)

class AdmissionVerifier(Protocol):    # sync
    def verify(self, token: str, train_id: str, user_id: str, now: datetime) -> AdmissionClaims  # raises AdmissionInvalid
```

#### booking-api — `domain/service.py`
```python
class BookingService:
    def __init__(self, store, idempotency, payments, bots, admission, clock, settings) -> None
    async def book(self, cmd: BookCommand) -> BookingOutcome
    async def get(self, booking_id: UUID, user_id: str) -> Booking
```
`book()` algorithm (implement exactly):
1. `admission.verify(...)` → `ADMISSION_INVALID` (401) on failure.
2. Train must exist (`TRAIN_NOT_FOUND` 404) and `now >= tatkal_opens_at` (`BOOKING_NOT_OPEN` 425).
3. `idempotency.begin(user_id, key, request_hash(body))`:
   `REPLAY` → return the stored response and log `idempotent_replay`. `IN_PROGRESS` → `REQUEST_IN_PROGRESS` 409 with `Retry-After: 1`. `MISMATCH` → `IDEMPOTENCY_KEY_REUSED` 422.
4. If `BOT_CHECK_MODE != off`: `bots.score(...)`. `None` → log `bot_check_unavailable` and continue. `is_bot` and mode `enforce` → complete idempotency with 403 and raise `BOT_SUSPECTED`. In mode `shadow`, log only.
5. `store.reserve_seat(...)`. `None` → `count_by_status`: if `held > 0` → `SEATS_EXHAUSTED` 409 (retryable=true), else `SOLD_OUT` 409. Complete idempotency with the same response. Log `booking_sold_out`.
6. Log `booking_held`. `payments.charge(..., key=f"booking:{booking_id}")`. The client retries up to `PAYMENT_MAX_ATTEMPTS=3` on timeout or 5xx with the **same** key.
7. `SUCCEEDED` → `store.confirm` → log `booking_confirmed` (with `seats_left`) → complete idempotency with 201.
   `FAILED` → `store.fail_and_release` → log `booking_failed` → complete with 402 `PAYMENT_FAILED`.
   `PaymentUnavailable` after retries → leave the booking `PENDING_PAYMENT` (the sweeper reconciles it) → complete with 503 `PAYMENT_PENDING` (retryable=true).
8. Any unexpected exception → `idempotency.abandon` and re-raise (→ 500 `INTERNAL`).

#### booking-api — workers
```python
class HoldSweeper:    async def tick(self) -> int   # for each expired hold: payments.lookup(key) → confirm or fail_and_release; logs hold_expired / payment_reconciled
class InventoryReporter: async def tick(self) -> None  # logs inventory_snapshot{train_id, total, available, held, booked}
```

#### queue-service
```python
class QueueStore(Protocol):
    async def join(self, train_id: str, user_id: str) -> int                      # 0-based position (idempotent; score = Redis TIME µs, strictly increasing)
    async def position(self, train_id: str, user_id: str) -> int | None
    async def length(self, train_id: str) -> int
    async def admit(self, train_id: str, n: int, ttl_s: int) -> list[Admission]     # atomic ZPOPMIN + SET admitted keys with jti
    async def admission(self, train_id: str, user_id: str) -> Admission | None      # jti, expires_at
    async def admitted_total(self, train_id: str) -> int
class TokenIssuer(Protocol):     def issue(self, admission: Admission) -> str     # sync
class TrainCatalog(Protocol):    async def get(self, train_id: str) -> TrainSchedule | None; async def open_or_opening(self, now) -> list[TrainSchedule]
class RateLimiter(Protocol):     async def hit(self, key: str, limit: int, window_s: int) -> bool   # False = limited

class QueueService:
    async def join(self, train_id: str, user_id: str, client_ip: str) -> QueueStatus
    async def status(self, train_id: str, user_id: str) -> QueueStatus
    async def stats(self, train_id: str) -> QueueStats
class Admitter:
    async def tick(self) -> None   # for each open train: n = floor(ADMIT_RATE_PER_SEC * elapsed + carry); store.admit(n)
```
Join rules: unknown train → 404 `TRAIN_NOT_FOUND`. `now < opens_at - QUEUE_PREOPEN_MINUTES` → 425 `QUEUE_NOT_OPEN`. Over the IP rate limit (`JOIN_RATE_LIMIT_PER_IP`/10 s) → 429 `RATE_LIMITED` and log `queue_rate_limited`. Already admitted → return ADMITTED. Otherwise `ZADD` (only if absent) with score = Redis server time in µs taken inside `join.lua` and made strictly increasing per train (`q_last:{train_id}`), so execution order in Redis is the queue order.

#### bot-detector
```python
class RateCounter(Protocol):
    async def record_and_get(self, client_ip: str, user_id: str, now: datetime) -> RateStats
class LoadedModel:
    @classmethod
    def load(cls, model_dir: Path) -> "LoadedModel"     # model.joblib + metadata.json; validates feature_names == FEATURE_NAMES
    def predict(self, features: np.ndarray) -> tuple[float, list[str]]   # prob, top-3 reasons (coef*z contributions)
    metadata: ModelMetadata
class ScoringService:
    async def score(self, req: BotScoreRequest) -> BotScoreResponse     # logs bot_scored
```

#### libs/botfeatures
```python
FEATURE_NAMES: tuple[str, ...] = (
  "log_form_fill_ms", "log_page_dwell_ms", "mouse_moves", "key_presses", "paste_used",
  "ua_headless", "ua_missing", "log_admission_age_ms",
  "ip_req_10s", "ip_req_60s", "ip_distinct_users_60s", "user_req_60s",
)
def extract(req: BotScoreRequest, rates: RateStats) -> np.ndarray   # shape (len(FEATURE_NAMES),), float64; pure
```
`ua_headless` = case-insensitive match of `headless|phantomjs|python-requests|curl|httpx|aiohttp|go-http-client`. Missing telemetry fields map to the bot-like extreme: 0 ms, 0 moves.

#### libs/behavior
```python
class Profile(StrEnum): HUMAN="human"; NAIVE_BOT="naive_bot"; STEALTH_BOT="stealth_bot"
def sample_telemetry(profile: Profile, rng: np.random.Generator) -> Telemetry
def sample_think_time_s(profile: Profile, rng: np.random.Generator) -> float
def sample_rates(profile: Profile, rng: np.random.Generator) -> RateStats
def sample_user_agent(profile: Profile, rng: np.random.Generator) -> str | None   # browser / headless-library / missing
def sample_admission_age_ms(profile: Profile, rng: np.random.Generator) -> int     # admission → submit delay
```
Distributions (document them in the module docstring):
- HUMAN: form_fill lognormal (median 25 s), dwell lognormal (median 40 s), mouse_moves Poisson(120), key_presses Poisson(40), paste 10 %, browser UA, ip_req_60s Poisson(4), distinct users/IP 1–2.
- NAIVE_BOT: form_fill uniform 50–400 ms, 0 mouse, ≤ 2 keys, headless/library UA 70 %, ip_req_60s 60–300, distinct users/IP 5–50.
- STEALTH_BOT: form_fill lognormal (median 3 s), mouse Poisson(15), browser UA, ip_req_60s 15–60, distinct users/IP 3–15. Its distributions overlap with humans, so the gate is meaningful.

#### ml (`tatkal_ml`)
```python
def generate(n_humans: int, n_bots: int, seed: int, label_noise: float = 0.0, stealth_share: float = 0.4) -> pd.DataFrame  # columns FEATURE_NAMES + label
def train(df: pd.DataFrame, seed: int, max_fpr: float) -> TrainedModel   # threshold = smallest t with val FPR <= max_fpr
def evaluate(model: TrainedModel, df: pd.DataFrame) -> Metrics           # human_fpr, bot_recall, roc_auc, per-profile recall
def check(metrics: Metrics, gates: Gates) -> GateResult                  # passed: bool, failures: list[str]
# CLI (pipeline.py): --gates ml/gates.yaml --out ml/artifacts --git-sha SHA [--label-noise F]
#   writes model.joblib, metadata.json, metrics.json, gate.json; exit 0 pass, 2 gate fail, 1 error
```
Split: stratified 60/20/20 train/val/test, seeded. Gates are evaluated on **test** only.

#### payment-mock
```python
class PaymentStore(Protocol):
    async def put_if_absent(self, key: str, record: PaymentRecord, ttl_s: int) -> PaymentRecord  # returns existing if present
    async def get(self, key: str) -> PaymentRecord | None
class PaymentProcessor:
    async def process(self, req: ChargeRequest) -> PaymentRecord   # sleeps PAYMENT_LATENCY_MS (±20 % jitter), fails with PAYMENT_FAILURE_RATE
```
Replay semantics: same key and same body hash → return the stored record with `idempotent_replay: true`. Same key with a different body → 422. If concurrent first calls race, `put_if_absent` makes the first writer win and every caller returns that record.

#### tools/ops (`tatkal_ops`)
```python
prescale.main(["--mode", "up"|"down", "--namespace", ns, "--config", path])   # patches HPA minReplicas (and ensures replicas >= min); logs prescale_applied
verify_release.main([...])   # steps in §7 M16; exit 0/1; logs release_verified / release_verification_failed
seed.main(["--admin-url", url, "--train-id", id, "--seats", n, "--opens-in-s", s])
events.main(["release_deployed"|"rollback_triggered", "--from", tag, "--to", tag, "--reason", text])
```

### 4.4 Inter-module dependency injection summary

| Module | Injected collaborators | Test doubles |
|---|---|---|
| BookingService | BookingStore, IdempotencyStore, PaymentClient, BotScorer, AdmissionVerifier, Clock | `InMemoryBookingStore` (asyncio.Lock-protected), `InMemoryIdempotencyStore`, `FakePaymentClient(script=[...])`, `FakeBotScorer(verdict)`, `StaticAdmissionVerifier`, `FixedClock` |
| QueueService / Admitter | QueueStore, TokenIssuer, TrainCatalog, RateLimiter, Clock, LeaderLock | `fakeredis`-backed `RedisQueueStore` (Lua supported by fakeredis[lua]), `StaticTrainCatalog`, `FixedClock` |
| ScoringService | RateCounter, LoadedModel, Clock | `FakeRateCounter`, a tiny model trained in a fixture |
| PaymentProcessor | PaymentStore, RNG, sleep function | in-memory store, seeded RNG, no-op sleep |
| HTTP adapters | `httpx.AsyncClient` (injected) | `respx` routes |
| Ops CLIs | `kubernetes` client and `httpx` client factories (injected) | `MagicMock` K8s API, `respx` |

---

## 5. Data models and API contracts

### 5.1 PostgreSQL schema (Alembic `0001_initial`)

```sql
CREATE TABLE trains (
  id               TEXT PRIMARY KEY,                       -- e.g. '12951-20261210'
  name             TEXT NOT NULL,
  journey_date     DATE NOT NULL,
  tatkal_opens_at  TIMESTAMPTZ NOT NULL,
  fare_paise       INTEGER NOT NULL CHECK (fare_paise > 0),
  total_seats      INTEGER NOT NULL CHECK (total_seats BETWEEN 1 AND 5000),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE seats (
  train_id    TEXT NOT NULL REFERENCES trains(id) ON DELETE CASCADE,
  seat_no     INTEGER NOT NULL CHECK (seat_no >= 1),
  status      TEXT NOT NULL CHECK (status IN ('AVAILABLE','HELD','BOOKED')),
  booking_id  UUID NULL,
  held_until  TIMESTAMPTZ NULL,
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (train_id, seat_no),
  CHECK ((status = 'AVAILABLE') = (booking_id IS NULL)),
  CHECK ((status = 'HELD') = (held_until IS NOT NULL))
);
CREATE INDEX seats_available_idx ON seats (train_id, seat_no) WHERE status = 'AVAILABLE';

CREATE TABLE bookings (
  id               UUID PRIMARY KEY,
  train_id         TEXT NOT NULL,
  seat_no          INTEGER NOT NULL,
  user_id          TEXT NOT NULL,
  passenger_name   TEXT NOT NULL CHECK (length(passenger_name) BETWEEN 1 AND 100),
  passenger_age    SMALLINT NOT NULL CHECK (passenger_age BETWEEN 1 AND 125),
  status           TEXT NOT NULL CHECK (status IN ('PENDING_PAYMENT','CONFIRMED','FAILED','EXPIRED')),
  idempotency_key  TEXT NOT NULL,
  payment_id       TEXT NULL,
  failure_reason   TEXT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY (train_id, seat_no) REFERENCES seats(train_id, seat_no),
  UNIQUE (user_id, idempotency_key)
);
CREATE UNIQUE INDEX bookings_one_active_per_seat
  ON bookings (train_id, seat_no) WHERE status IN ('PENDING_PAYMENT','CONFIRMED');
CREATE INDEX bookings_pending_idx ON bookings (status, updated_at) WHERE status = 'PENDING_PAYMENT';

CREATE TABLE idempotency_keys (
  user_id        TEXT NOT NULL,
  key            TEXT NOT NULL CHECK (length(key) BETWEEN 8 AND 128),
  request_hash   TEXT NOT NULL,                 -- sha256 of canonical JSON body + train_id
  state          TEXT NOT NULL CHECK (state IN ('IN_PROGRESS','COMPLETED')),
  response_code  INTEGER NULL,
  response_body  JSONB NULL,
  booking_id     UUID NULL,
  locked_until   TIMESTAMPTZ NOT NULL,          -- IN_PROGRESS older than this may be taken over (crash recovery)
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, key)
);
```

### 5.2 Critical SQL (implement verbatim in `pg_store.py`)

**Reserve** (one statement, one transaction):
```sql
WITH picked AS (
  SELECT train_id, seat_no FROM seats
  WHERE train_id = :train_id AND status = 'AVAILABLE'
  ORDER BY seat_no
  LIMIT 1
  FOR UPDATE SKIP LOCKED
), held AS (
  UPDATE seats s
     SET status = 'HELD', booking_id = :booking_id, held_until = :hold_until, updated_at = now()
    FROM picked p
   WHERE s.train_id = p.train_id AND s.seat_no = p.seat_no
  RETURNING s.train_id, s.seat_no
)
INSERT INTO bookings (id, train_id, seat_no, user_id, passenger_name, passenger_age, status, idempotency_key)
SELECT :booking_id, held.train_id, held.seat_no, :user_id, :name, :age, 'PENDING_PAYMENT', :idem_key
  FROM held
RETURNING id, seat_no;
```
**Confirm** (one transaction, idempotent):
```sql
UPDATE bookings SET status='CONFIRMED', payment_id=:pid, updated_at=now()
 WHERE id=:id AND status IN ('PENDING_PAYMENT','CONFIRMED') RETURNING *;
UPDATE seats SET status='BOOKED', held_until=NULL, updated_at=now()
 WHERE train_id=:t AND seat_no=:s AND booking_id=:id;
```
**Fail and release**: set the booking to `FAILED` (or `EXPIRED` from the sweeper) only `WHERE status='PENDING_PAYMENT'`, then `UPDATE seats SET status='AVAILABLE', booking_id=NULL, held_until=NULL WHERE booking_id=:id AND status='HELD'`.

**Idempotency begin**: `INSERT ... ON CONFLICT (user_id,key) DO NOTHING RETURNING 1`. If nothing is returned, `SELECT ... FOR UPDATE`. An `IN_PROGRESS` row whose `locked_until < now()` is taken over (treated as NEW). Lock window = 30 s.

**Invariants** (per train): `oversold = booked + held > total_seats`; `duplicate_seat_assignments` = count of `(train_id, seat_no)` with more than one booking in an active status; `orphan_holds` = HELD seats with no `PENDING_PAYMENT` booking; `confirmed_without_booked_seat`.

Postgres settings for compose/K8s: `max_connections=300`. booking-api SQLAlchemy pool `pool_size=20, max_overflow=10` per uvicorn worker.

### 5.3 Redis keys

| Key | Type | Owner | Purpose |
|---|---|---|---|
| `q:{train_id}` | ZSET member=user_id score=µs | queue | Waiting room |
| `adm:{train_id}:{user_id}` | STRING jti, TTL=`ADMISSION_TTL_S` | queue | Admission record |
| `adm_total:{train_id}` | INT | queue | Admitted counter |
| `admit_carry:{train_id}` | HASH last_ms, carry | queue | Fractional admission carry-over |
| `q_last:{train_id}` | STRING µs | queue | Last waiting-room score handed out (strictly increasing) |
| `rl:join:{ip}:{window}` | INT TTL | queue | Join rate limit |
| `lock:{name}` | STRING TTL | all | Leader locks |
| `bd:ip:{ip}` | ZSET (timestamps) | bot-detector | Sliding-window request rate per IP |
| `bd:ipu:{ip}` | ZSET (user_id → last seen) | bot-detector | Distinct users per IP / 60 s |
| `bd:user:{user_id}` | ZSET | bot-detector | Per-user rate |
| `pay:{idempotency_key}` | STRING JSON, TTL 24 h | payment | Payment record |

### 5.4 Error envelope and codes

Every non-2xx response body:
```json
{"error": {"code": "SOLD_OUT", "message": "No seats remain on train 12951-20261210", "retryable": false, "request_id": "…"}}
```

| Code | HTTP | Retryable | Raised by |
|---|---|---|---|
| `VALIDATION_ERROR` | 400 | no | all (Pydantic) |
| `ADMISSION_INVALID` | 401 | no | booking-api |
| `PAYMENT_FAILED` | 402 | no | booking-api |
| `BOT_SUSPECTED` | 403 | no | booking-api |
| `ADMIN_UNAUTHORIZED` | 403 | no | booking-api admin |
| `TRAIN_NOT_FOUND` / `BOOKING_NOT_FOUND` | 404 | no | booking-api, queue |
| `NOT_FOUND` | 404 | no | all (unknown route) |
| `SOLD_OUT` | 409 | no | booking-api |
| `TRAIN_EXISTS` | 409 | no | booking-api admin (`POST /v1/admin/trains` with an existing id) |
| `SEATS_EXHAUSTED` | 409 | yes | booking-api (holds outstanding) |
| `REQUEST_IN_PROGRESS` | 409 | yes | booking-api |
| `IDEMPOTENCY_KEY_REUSED` | 422 | no | booking-api, payment-mock |
| `BOOKING_NOT_OPEN` / `QUEUE_NOT_OPEN` | 425 | yes | booking-api / queue |
| `RATE_LIMITED` | 429 | yes | queue |
| `INTERNAL` | 500 | yes | all |
| `PAYMENT_PENDING` / `DEPENDENCY_UNAVAILABLE` | 503 | yes | booking-api |

### 5.5 HTTP API contracts

Common headers: `X-Request-Id` (generated if absent and echoed back), `X-User-Id` (required on user endpoints: 3–64 chars `[A-Za-z0-9_-]`). External paths are prefixed by the gateway: `/api/queue/...` → queue-service `/...`, `/api/booking/...` → booking-api `/...`. Every service exposes `GET /health/live`, `GET /health/ready` and `GET /version` → `{"service","version","git_sha","model_version"?}`.

**booking-api**

| Method & path | Request | Success | Errors |
|---|---|---|---|
| `GET /v1/trains` | — | 200 `[TrainOut]` | — |
| `GET /v1/trains/{train_id}` | — | 200 `TrainOut` = `{id,name,journey_date,tatkal_opens_at,fare_paise,total_seats,seats_left,is_open}` | 404 |
| `POST /v1/bookings` | Headers: `Authorization: Bearer <admission_token>`, `Idempotency-Key` (8–128 chars), `X-User-Id`. Body `BookingRequest` = `{"train_id": str, "passenger": {"name": str, "age": int}, "telemetry": Telemetry}` | 201 `BookingResponse` = `{booking_id, train_id, seat_no, status:"CONFIRMED", payment_id, created_at}` | 400, 401, 402, 403, 404, 409, 422, 425, 503 |
| `GET /v1/bookings/{booking_id}` | `X-User-Id` must own the booking | 200 `BookingResponse` (any status) | 404 |
| `POST /v1/admin/trains` | `X-Admin-Key`; body `{id,name,journey_date,tatkal_opens_at,fare_paise,total_seats}` | 201 `TrainOut` | 403, 409 if exists |
| `GET /v1/admin/invariants` | `X-Admin-Key` | 200 `InvariantReport` = `{"ok": bool, "trains": [{train_id,total_seats,available,held,booked,confirmed_bookings,oversold,duplicate_seat_assignments,orphan_holds}]}` | 403 |
| `POST /v1/admin/trains/{id}/reset` | `X-Admin-Key`; only if `ALLOW_ADMIN_RESET=true` | 204 | 403, 404 |

`Telemetry` = `{"form_fill_ms": int>=0, "page_dwell_ms": int>=0, "mouse_moves": int>=0, "key_presses": int>=0, "paste_used": bool, "js_enabled": bool}`. The UI collects it in `app.js`. Every field is optional on the wire (missing → bot-like default in feature extraction).

Client IP = the first entry of `X-Forwarded-For`. If `TRUST_SIM_CLIENT_IP=true`, the `X-Sim-Client-Ip` header is used instead (simulator only). booking-api forwards `user_agent`, `client_ip` and the admission `iat` to bot-detector. If `SIM_LABEL_LOGGING=true`, booking-api copies the `X-Sim-Actor` header into the `bot_scored`/`bot_blocked` log events as `sim_actor`. It is **never** passed to the detector.

**queue-service**

| Method & path | Success | Notes |
|---|---|---|
| `POST /v1/queue/{train_id}/join` | 202 `{"state":"WAITING","position":int,"queue_length":int,"opens_at":ts,"eta_s":int}` or 200 `{"state":"ADMITTED","admission_token":str,"expires_at":ts}` | 404, 425, 429 |
| `GET /v1/queue/{train_id}/status` | as above, or 200 `{"state":"NOT_IN_QUEUE"}` | clients poll every 1–3 s |
| `GET /v1/queue/{train_id}/stats` | 200 `{"queue_length","admitted_total","admit_rate_per_sec","opens_at"}` | public |

Admission JWT (HS256, key `ADMISSION_SIGNING_KEY`): `{"iss":"tatkalguard-queue","sub":user_id,"train_id":…,"jti":…,"iat":…,"exp":…}`. booking-api verifies `iss`, `exp` (leeway 5 s), `sub == X-User-Id` and `train_id == body.train_id`.

**bot-detector** (cluster-internal)

| Method & path | Request | Response |
|---|---|---|
| `POST /v1/score` | `BotScoreRequest` = `{request_id, user_id, client_ip, user_agent, train_id, admission_age_ms, telemetry: Telemetry}` | `{"bot_probability": float, "is_bot": bool, "threshold": float, "model_version": str, "reasons": [str]}` |
| `GET /v1/model` | — | `metadata.json` contents |

**payment-mock** (cluster-internal)

| Method & path | Request | Response |
|---|---|---|
| `POST /v1/payments` | Header `Idempotency-Key`; body `{booking_id, user_id, amount_paise}` | 201 `{"payment_id","status","idempotent_replay":bool}` where `status` is `SUCCEEDED` or `FAILED`; 422 on key reuse with a different body |
| `GET /v1/payments/{idempotency_key}` | — | 200 record or 404 |

If `MOCK_ALLOW_FORCED_OUTCOME=true` (compose/test only), the header `X-Mock-Outcome: fail|succeed` forces the result. booking-api forwards `X-Mock-Outcome` from the incoming request only when `FORWARD_MOCK_HEADERS=true`.

### 5.6 Logging contract (consumed by ELK)

Every log line is one JSON object with these fields:

| Field | Type (ES mapping) | Notes |
|---|---|---|
| `@timestamp` | date | ISO-8601 UTC |
| `service` | keyword | `booking-api`, … |
| `version` | keyword | git SHA |
| `pod` | keyword | `POD_NAME` (downward API) or container hostname |
| `level` | keyword | |
| `event` | keyword | from `LogEvent` enum |
| `request_id`, `user_id`, `train_id`, `booking_id`, `client_ip` | keyword | when relevant |
| `status_code` | integer | `http_request` |
| `path` | keyword | route template, never the raw path |
| `latency_ms` | float | |
| `seats_total`, `seats_available`, `seats_held`, `seats_booked` | integer | `inventory_snapshot`, `booking_confirmed` |
| `queue_length`, `admitted_total` | integer | `queue_snapshot` |
| `bot_probability` | float; `reasons` keyword[]; `sim_actor` keyword | bot events |
| `model_version` | keyword | |
| `deployment`, `from_version`, `to_version`, `min_replicas` | keyword/integer | ops events |

`LogEvent` values (exhaustive): `http_request`, `heartbeat`, `queue_joined`, `queue_admitted`, `queue_rate_limited`, `queue_snapshot`, `booking_held`, `booking_confirmed`, `booking_sold_out`, `booking_failed`, `booking_rejected`, `idempotent_replay`, `hold_expired`, `payment_reconciled`, `payment_processed`, `bot_scored`, `bot_blocked`, `bot_check_unavailable`, `model_loaded`, `inventory_snapshot`, `prescale_applied`, `release_deployed`, `release_verified`, `release_verification_failed`, `rollback_triggered`, `model_promoted`, `model_rejected`.

Never log passenger names, admission tokens, idempotency keys in full (log the first 8 chars), or secrets. A unit test in `libs/common` asserts that a redaction processor removes the keys `authorization`, `admission_token`, `password` and `secret*`.

**Kibana dashboard "TatkalGuard — Surge Control"** (generated by `build_saved_objects.py`, data view `tatkalguard-logs-*`):

| Panel | Visualization | Query / aggregation |
|---|---|---|
| Bookings per second | line | `event:booking_confirmed`, date histogram 1 s, count |
| Seats left | line, split by `train_id` | `event:inventory_snapshot`, max of `seats_available` per 5 s |
| Queue length | line, split by `train_id` | `event:queue_snapshot`, max of `queue_length` per 5 s |
| Bots blocked | metric + bar by `reasons` | `event:bot_blocked`, count |
| Detector accuracy (simulation) | table | `event:bot_scored and sim_actor:*`, terms `sim_actor` × filters `is_bot` |
| Pod scaling | line, split by `service` | `event:heartbeat`, unique count of `pod` per 30 s |
| Error rate | line | `event:http_request`, filters `status_code>=500` vs all |
| p95 latency | line | `event:http_request`, 95th percentile of `latency_ms` |
| Releases, rollbacks & models | saved search (table) | `event:(release_deployed or rollback_triggered or prescale_applied or model_promoted or model_rejected or model_loaded)`, columns `@timestamp, service, event, to_version, model_version, reasons` (`model_loaded` shows which model each bot-detector pod is serving, so the panel also has data on compose) |

Use legacy aggregation-based `visualization` saved objects (simpler JSON than Lens). They must import into the pinned Kibana 8.x through `POST /api/saved_objects/_import?overwrite=true`.

### 5.7 Configuration (environment variables)

Common to all services: `SERVICE_NAME`, `VERSION` (git SHA, baked in as a build arg), `POD_NAME`, `LOG_LEVEL=INFO`, `RUN_BACKGROUND=true`, `UVICORN_WORKERS=2`, `LOG_FILE=` (empty = stdout only. Compose sets `/var/log/tatkalguard/<service>.log` on the `tg-logs` volume. The file handler rotates at 50 MB × 3 files.)

| Service | Variables (default) |
|---|---|
| booking-api | `DATABASE_URL` (secret), `BOT_DETECTOR_URL=http://bot-detector:8002`, `PAYMENT_URL=http://payment-mock:8003`, `ADMISSION_SIGNING_KEY` (secret), `ADMIN_API_KEY` (secret), `BOT_CHECK_MODE=enforce`, `BOT_CHECK_TIMEOUT_MS=100`, `HOLD_TTL_S=300`, `PAYMENT_MAX_ATTEMPTS=3`, `PAYMENT_TIMEOUT_MS=2000`, `ALLOW_ADMIN_RESET=false`, `TRUST_SIM_CLIENT_IP=false`, `SIM_LABEL_LOGGING=false`, `FORWARD_MOCK_HEADERS=false`, `CHAOS_ERROR_RATE=0.0` (demo only: fraction of `POST /v1/bookings` that return 500 before any side effects) |
| queue-service | `REDIS_URL` (secret), `BOOKING_API_URL=http://booking-api:8000`, `ADMISSION_SIGNING_KEY` (secret), `ADMISSION_TTL_S=300`, `ADMIT_RATE_PER_SEC=50`, `QUEUE_PREOPEN_MINUTES=15`, `JOIN_RATE_LIMIT_PER_IP=20`, `TRUST_SIM_CLIENT_IP=false` |
| bot-detector | `REDIS_URL` (secret), `MODEL_DIR=/app/model` |
| payment-mock | `REDIS_URL` (secret), `PAYMENT_LATENCY_MS=50`, `PAYMENT_FAILURE_RATE=0.0`, `PAYMENT_SEED=` (empty = random), `MOCK_ALLOW_FORCED_OUTCOME=false` |
| web | `QUEUE_UPSTREAM=queue-service:8001`, `BOOKING_UPSTREAM=booking-api:8000`; build args `GIT_SHA`, `RELEASE_BANNER` |

Ports: booking-api 8000, queue-service 8001, bot-detector 8002, payment-mock 8003, web 8080.

### 5.8 Vault layout

KV v2 mount `secret/`:
- `secret/tatkalguard/postgres` → `username`, `password`, `database`
- `secret/tatkalguard/redis` → `password`
- `secret/tatkalguard/app` → `admission_signing_key` (64 random bytes, hex), `admin_api_key`
- `secret/tatkalguard/dockerhub` → `username`, `token`
- `secret/tatkalguard/github` → `webhook_secret` (optional)

AppRole `jenkins` → policy `jenkins.hcl`: `read` on `secret/data/tatkalguard/*`. Jenkins stores only `VAULT_ROLE_ID` / `VAULT_SECRET_ID` as credentials. `bootstrap.sh` generates random values for every secret except Docker Hub, which it reads interactively once.

### 5.9 Kubernetes resources (defaults in `inventory/group_vars/all/services.yml`)

| Service | Replicas (base) | HPA min/max (normal) | Surge minReplicas | CPU req/limit | Mem req/limit |
|---|---|---|---|---|---|
| booking-api | 2 | 2 / 10 | 6 | 200m / 1000m | 256Mi / 512Mi |
| queue-service | 2 | 2 / 6 | 4 | 100m / 500m | 128Mi / 256Mi |
| bot-detector | 2 | 2 / 6 | 4 | 100m / 500m | 256Mi / 512Mi |
| payment-mock | 1 | 1 / 3 | 2 | 50m / 250m | 64Mi / 128Mi |
| web | 2 | 2 / 4 | 3 | 50m / 250m | 32Mi / 64Mi |

HPA target: 60 % average CPU utilisation, scale-down stabilisation 300 s. Namespace `tatkalguard` holds the app, Postgres and Redis. Namespace `observability` holds ELK.

Surge windows (`surge.yml`): `[{name: tatkal_ac, open: "10:00"}, {name: tatkal_non_ac, open: "11:00"}]`, `timezone: Asia/Kolkata`, `prescale_lead_minutes: 5`, `surge_duration_minutes: 30`. Each window gets a CronJob for up (open − lead) and one for down (open + duration), both with `timeZone: Asia/Kolkata`.

---

## 6. Testing strategy

### 6.1 Test levels

| Level | Scope | Real dependencies | Mocked / faked | Marker |
|---|---|---|---|---|
| Unit | Domain logic, adapters' pure parts, API handlers through ASGITransport with fake containers, feature extraction, ML train/gate, ops CLIs, Lua scripts via fakeredis | none | every port (fakes), httpx (`respx`), Redis (`fakeredis[lua]`), K8s client (`MagicMock`), clock (`FixedClock`) | `unit` |
| Integration | Each service's real adapters against real Postgres/Redis: SQL correctness, DB-level concurrency, Lua atomicity on real Redis, idempotency races, migrations up/down | Postgres, Redis (`docker-compose.test.yml`) | other services (`respx`) | `integration` |
| E2E | Full stack through the `web` gateway: user flow, bot block, retries, payment failure, gateway/version | Full compose stack built from the images under test | nothing (payment-mock is the mock) | `e2e` |
| Concurrency gate | 5,000 simultaneous bookings, 100 seats | Full compose stack | nothing | `concurrency` |
| Infra | Jinja templates render to valid K8s objects (kubeconform), rollout policy assertions, `ansible-playbook --syntax-check`, ansible-lint, hadolint | none | Vault lookups replaced by `-e` vars | `infra` |
| Post-deploy verification | Smoke flow + short Locust run + invariants + ES error rate on the live cluster | live K8s | nothing | (ops Job, not pytest) |

### 6.2 Mandatory test cases (minimum set; add more as needed)

**booking-api unit:** happy path → CONFIRMED; sold out vs seats-exhausted distinction; replay returns an identical body; mismatched body → 422; in-progress → 409 with Retry-After; bot enforce → 403 and no seat held; bot shadow → booked; bot unavailable → booked and `bot_check_unavailable` logged; payment FAILED → seat released; payment unavailable → PENDING and 503; before opens_at → 425; invalid/expired/wrong-user/wrong-train token → 401; CHAOS_ERROR_RATE=1 → 500 with no side effects; architecture import rule.

**booking-api integration:** migrations upgrade/downgrade; `reserve_seat` with 500 concurrent tasks on 50 seats → exactly 50 holds, distinct seats; partial unique index rejects a manual duplicate insert; `confirm` is idempotent; `fail_and_release` frees the seat exactly once; idempotency `begin` race with 50 concurrent identical keys → exactly 1 NEW; sweeper expires holds and reconciles with a `respx`-mocked payment lookup; invariants report detects a manually injected oversell.

**queue-service:** FIFO order; join is idempotent (same position); admitter admits ⌊rate×elapsed⌋ with carry; no admission before opens_at; only the leader admits (two admitters, one lock); token claims; rate limit → 429; Lua scripts on real Redis (integration).

**bot-detector:** feature vector order equals `FEATURE_NAMES`; UA regex cases; model load rejects mismatched features; rate counter sliding window (integration); `/v1/score` p95 < 20 ms over 1,000 sequential calls in-process (integration).

**payment-mock:** latency/failure-rate statistics with a seeded RNG; replay; 422 on body mismatch; 100 concurrent same-key calls → a single `payment_id` (integration).

**ml:** datagen is deterministic for a given seed; there is no feature-name drift against `libs/botfeatures`; the threshold respects max FPR on val; the gate fails when label_noise=0.35; the pipeline CLI writes all four artifacts and returns exit code 2 on gate failure.

**e2e:** listed in the folder tree (§3).

**concurrency gate** (`tests/concurrency/test_seat_gate.py`), exact procedure:
1. Admin-create train `GATE-<uuid>` with `total_seats=100` and `tatkal_opens_at = now - 1 min`.
2. Mint 5,000 admission tokens locally with the compose signing key (distinct `user_id` each), and give each a distinct UUID `Idempotency-Key`. The requests carry human-profile telemetry. The stack runs with `BOT_CHECK_MODE=shadow` and `PAYMENT_FAILURE_RATE=0`.
3. Create 5,000 coroutines that each wait on one `asyncio.Event`, then set it so all are released at once. Use 1,000 connections in total, sharded over 20 `httpx.AsyncClient(limits=Limits(max_connections=50), timeout=60)` pools (a single 1,000-connection httpx pool makes the test client CPU-bound), against booking-api directly (port 18000, bypassing nginx).
4. Assert: exactly 100 responses are 201; the other 4,900 are 409 with code `SOLD_OUT` or `SEATS_EXHAUSTED`; zero 5xx; zero transport errors; the 100 `seat_no` values are exactly `{1..100}`; `GET /v1/admin/invariants` returns `ok=true`; a SQL query on the DB confirms 100 `CONFIRMED` bookings, 100 `BOOKED` seats and 0 `HELD` seats for the train.
5. Re-send 50 of the successful requests with the same idempotency keys: each must return 201 with the identical `booking_id`. The booking count must still be 100.
6. Write `reports/concurrency-gate.json` (counts, durations, p50/p95 latency). Jenkins archives it.

To support 5,000 connections, booking-api runs in compose with `UVICORN_WORKERS=4` and `--backlog 4096`, and the gate container sets `ulimit -n 65536`.

### 6.3 Test folder layout
- Per-package tests: `<package>/tests/unit/`, `<package>/tests/integration/`, each with its own `conftest.py`. Shared fakes live in `<package>/tests/unit/fakes.py`.
- Cross-service tests: `tests/e2e/`, `tests/concurrency/`, `tests/infra/` at the repo root.
- Every test file sets `pytestmark = pytest.mark.<level>`. Root `pyproject.toml` config: `--strict-markers`, `asyncio_mode = "auto"`, `testpaths` listing every tests dir.

### 6.4 Coverage targets
- Unit suite: ≥ 85 % line coverage across `libs/*`, `services/*/src`, `ml/src` and `tools/ops/src` (`--cov-fail-under=85`).
- Domain modules (`*/domain/*`, `libs/botfeatures`, `ml/src/tatkal_ml/gate.py`): ≥ 95 % lines **and** branches. Enforced by `coverage report --include=... --fail-under=95` after the unit run.
- Excluded from coverage: `main.py` uvicorn entry blocks, `simulator/locustfile.py` user classes (exercised by the Locust smoke test instead).
- The PostgreSQL adapters (`*/adapters/pg_*.py`) are excluded from the **unit** gate because only a real database can exercise them. The integration stage measures and reports their coverage instead.

### 6.5 Fixture data
- Test trains use IDs `T-<uuid4 hex[:8]>`, so tests never collide and never need DB truncation. Integration DB fixtures run `alembic upgrade head` once per session.
- `tests/conftest.py` reads `BOOKING_URL`, `QUEUE_URL`, `WEB_URL`, `ADMIN_API_KEY` and `ADMISSION_SIGNING_KEY` from the environment, with defaults matching `deploy/compose/.env.example`.

### 6.6 How to run each suite

| Command | What it does |
|---|---|
| `make setup` | `uv sync --frozen --all-packages` + `pre-commit install` |
| `make lint` | `uv run ruff check . && uv run ruff format --check .` |
| `make typecheck` | `uv run mypy` (packages listed in root config, `strict = true`) |
| `make test-unit` | `uv run pytest -m unit --cov --cov-report=xml:reports/coverage.xml --junitxml=reports/unit.xml` + domain coverage check |
| `make test-integration` | `docker compose -f deploy/compose/docker-compose.test.yml up -d --wait` → `uv run pytest -m integration --junitxml=reports/integration.xml` → compose down |
| `make ml-train` | `uv run python -m tatkal_ml.pipeline --gates ml/gates.yaml --out ml/artifacts --git-sha $(git rev-parse --short HEAD)` |
| `make build` | `scripts/ci/build.sh` (all images tagged `$(git rev-parse --short HEAD)`) |
| `make test-e2e` | compose full stack up (`--wait`) → `uv run pytest -m e2e` → down |
| `make test-concurrency` | compose full stack up with gate overrides → `uv run pytest -m concurrency -s` → down |
| `make test-infra` | `uv run pytest -m infra` + `ansible-lint` + `ansible-playbook --syntax-check` on all playbooks |
| `make check` | lint + typecheck + test-unit + test-infra (fast; no Docker needed apart from kubeconform binary) |
| `make ci` | everything Jenkins runs before the push stage |
| `make cluster-up` / `make cluster-down` | create/delete the kind cluster (M13+) |
| `make infra-up` / `make infra-down` | Jenkins + Vault (M12+) |
| `make doctor` | `bash scripts/dev/doctor.sh` |

### 6.7 Reaching compose stacks from the host and from inside Jenkins

Every CI script that starts a compose stack must use `scripts/ci/lib/compose.sh` (bash 3.2 compatible):
- `tg_compose_up <project> <file>...` runs `docker compose -p <project> -f ... up -d --wait`, then exports the endpoint env vars the tests read (`DATABASE_URL`, `REDIS_URL`, `BOOKING_URL`, `QUEUE_URL`, `PAYMENT_URL`, `BOT_URL`, `WEB_URL`).
  - **Host mode** (default): endpoints are the published `localhost` ports from §0.3.
  - **Container mode** (`TG_IN_CONTAINER=1`, set in the Jenkins image): it runs `docker network connect <project>_default "$TG_SELF_CONTAINER"` (`tg-jenkins`), and endpoints use service DNS names and container ports (e.g. `postgresql://…@postgres:5432/…`, `http://booking-api:8000`). This is necessary because, without host networking, `localhost` inside Jenkins is not the Docker host on any OS.
- `tg_compose_down <project>` disconnects the Jenkins container from the network first (otherwise `compose down` cannot remove the network), then runs `docker compose -p <project> down -v --remove-orphans`. It is called from a `trap ... EXIT` in every script.
- Unit tests for the helper: `tests/infra/test_compose_helper.py` runs the functions with a stub `docker` on `PATH` and asserts the exported URLs and command sequence in both modes.

---

## 7. Milestones

Each milestone ends with: `make check` green, the milestone's extra suites green, a commit `M<N>: <title>`, and an updated `README.md` status table.

### 7.0 Schedule (deadline 2026-12-16, decision R8)

The dates are checkpoints. If a checkpoint slips by more than one day, record it in `docs/open-questions.md` and continue in order. Never skip a milestone's tests to catch up.

| Target date | Milestones | Checkpoint |
|---|---|---|
| Wed 2026-12-02 | M0, M1 | Tooling + shared libs green |
| Thu 12-03 | M2, M3 | Seat allocation proven at DB level |
| Fri 12-04 | M4, M5 | Payment mock; model trains and gates |
| Sat 12-05 | M6, M7 | Bot detector + booking API over HTTP |
| Sun 12-06 | M8, M9 | Queue; full compose stack; **concurrency gate 100/4,900/0** |
| Mon 12-07 | M10, M11 | Locust simulator; Kibana dashboards on compose |
| Tue 12-08 | M12 | Push → Jenkins → Docker Hub (multi-arch) via ngrok webhook |
| Wed 12-09 | M13 | kind deploy via Ansible, zero-downtime rolling update. **All mandatory rubric items done.** |
| Thu 12-10 | M14 | Pre-scaling + HPA surge demo |
| Fri 12-11 | M15 | ELK on kind |
| Sat 12-12 | M16 | Verification, auto-rollback, model promotion |
| Sun 12-13 | M17 (part 1) | Hardening + docs; full rehearsal on the **Windows** PC |
| Mon 12-14 | M17 (part 2) | Full rehearsal on the **Apple Silicon Mac**; fix portability issues |
| Tue 12-15 | buffer | Demo dry-run with `docs/demo-script.md` |
| Wed 12-16 | — | Submission / demo |

### M0 — Repository scaffolding and tooling
- **Tasks:** Create the uv workspace root `pyproject.toml` (ruff: line length 100, rule sets `E,F,I,UP,B,SIM,ASYNC,S,RUF`; mypy strict; pytest markers; coverage config). Add `.python-version`, `.gitignore` (include `ml/artifacts/`, `reports/`, `.env`, `*.joblib`), `.dockerignore`, `.editorconfig`, the lint configs, `.pre-commit-config.yaml`, and a `Makefile` with every target in §6.6 (targets whose code does not exist yet print "not yet implemented" and exit 0). Add `deploy/versions.env` with pinned versions. Add `scripts/ci/` skeleton scripts using `set -euo pipefail`. Add a `README.md` stub and `docs/open-questions.md`. Add `.gitattributes` and `scripts/dev/doctor.sh` (detects macOS / WSL2 / Linux via `uname -s` and `/proc/version`, checks §0.1, exits non-zero with remediation text). Add `ansible-core` to the root dev dependency group.
- **Files:** root config files, `.gitattributes`, `Makefile`, `deploy/versions.env`, `scripts/ci/{setup,lint,typecheck,unit}.sh`, `scripts/dev/doctor.sh`, `README.md`.
- **Tests:** `tests/infra/test_repo_hygiene.py` (marker `infra`): asserts that every `scripts/**/*.sh` has the executable bit in git (`git ls-files -s` mode 100755) and starts with `set -euo pipefail`, and that `versions.env` has no `latest` tags. `tests/infra/test_portability.py`: no CRLF in any tracked text file; `.gitattributes` has the LF rule; no banned bash/BSD constructs (§0.1 rule 2) in `scripts/**`; no banned GNU-make-4 features in `Makefile`; every Dockerfile that downloads a binary references `TARGETARCH`; no compose file under `deploy/compose/` except `docker-compose.elk.yml` has a bind-mount `volumes:` entry other than `/var/run/docker.sock`; the Makefile and Jenkinsfile only invoke scripts as `bash scripts/...`.
- **Acceptance:** `bash scripts/dev/doctor.sh && make setup && make check` exits 0 on a clean clone; `pre-commit run --all-files` passes; `shellcheck` passes on `doctor.sh`.

### M1 — Shared libraries
- **Tasks:** Implement `libs/common` (logging with redaction, settings, middleware, health router, heartbeat, clock, leader lock, error handling), `libs/contracts` (all DTOs, `ErrorCode`, `LogEvent`), `libs/botfeatures` (`FEATURE_NAMES`, `extract`) and `libs/behavior` (profiles).
- **Files:** everything under `libs/`.
- **Tests (unit):** JSON log shape and redaction; request-id propagation; health endpoint 200/503; `RedisLeaderLock` with fakeredis (exclusive, expiry); error envelope; DTO validation boundaries (age 0/1/125/126, key length 7/8/128/129); feature extraction against hand-computed vectors; profile samplers deterministic per seed, with medians within ±15 % of spec over 10k samples.
- **Acceptance:** `make check` green; libs coverage ≥ 95 %.

### M2 — Booking domain (pure)
- **Tasks:** `domain/models.py`, `ports.py`, `idempotency.py`, `errors.py`, `service.py` implementing the `book()` algorithm in §4.3 exactly; `tests/unit/fakes.py` (an in-memory store that simulates atomic reserve under `asyncio.Lock`).
- **Files:** `services/booking-api/src/booking_api/domain/*`, `services/booking-api/tests/unit/*`, `services/booking-api/pyproject.toml`.
- **Tests (unit):** every booking-api unit case in §6.2 except the HTTP-level ones; architecture import rule.
- **Acceptance:** domain coverage ≥ 95 % lines and branches.

### M3 — Booking persistence (PostgreSQL)
- **Tasks:** Alembic setup and `0001_initial` (schema §5.1); `PgBookingStore`, `PgIdempotencyStore`, `PgAdvisoryLeaderLock` (SQL §5.2); `deploy/compose/docker-compose.test.yml` (postgres with `max_connections=300` on host port 55432, redis on 56379); `scripts/ci/lib/compose.sh` (see §6.7); `scripts/ci/integration.sh` (uses that helper).
- **Files:** `services/booking-api/{alembic.ini,migrations/**,src/booking_api/adapters/pg_*.py}`, compose test file, integration tests.
- **Tests (integration):** every booking-api integration case in §6.2 that needs no HTTP.
- **Acceptance:** `make test-integration` green; the 500-on-50 DB race test passes 20 consecutive runs (`pytest --count=20` via `pytest-repeat`, run once manually and noted in the commit message).

### M4 — Payment mock service
- **Tasks:** payment-mock service (domain processor, Redis store, API, container, app factory, Dockerfile).
- **Files:** `services/payment-mock/**`.
- **Tests:** unit (processor stats, replay, mismatch, forced outcome flag off/on) + integration (100 concurrent same-key calls → one payment_id).
- **Acceptance:** `docker build services/payment-mock` succeeds (Dockerfile uses a non-root user, has a HEALTHCHECK and passes hadolint); suites green.

### M5 — ML pipeline and quality gate
- **Tasks:** `ml/` package: datagen (via `libs/behavior` + `libs/botfeatures`), train (threshold selection), evaluate, gate, pipeline CLI; `ml/gates.yaml` (`max_human_fpr: 0.02`, `min_bot_recall: 0.90`, `min_roc_auc: 0.95`, `min_stealth_recall: 0.75`, `n_humans: 20000`, `n_bots: 6000`, `seed: 42`); `scripts/ci/ml.sh`, which runs the pipeline, prints a metrics table and propagates exit code 2.
- **Files:** `ml/**`, `scripts/ci/ml.sh`.
- **Tests (unit):** the ml cases in §6.2; the pipeline completes in < 60 s.
- **Also:** `ml/Dockerfile.model` (§2.6, D7) and `scripts/ci/model-resolve.sh` (pulls `:champion`, prints its `tatkalguard.model_version` label, exits 3 if no champion exists). Unit-test `model-resolve.sh` with a stub `docker` on `PATH`.
- **Acceptance:** `make ml-train` writes `ml/artifacts/{model.joblib,metadata.json,metrics.json,gate.json}` and passes the gate; `--label-noise 0.35` exits 2; `docker build -f ml/Dockerfile.model .` produces an image whose `docker run -v tmpvol:/target` copies all three files. If the default gate cannot be met with the specified profiles, **do not loosen the gates**. Record the achieved metrics in `docs/open-questions.md` and stop for review.

### M6 — Bot-detector service
- **Tasks:** service with `LoadedModel`, `RedisRateCounter`, `ScoringService`, API, Dockerfile (service code only, with no model). At startup it loads from `MODEL_DIR`. If the model is missing or invalid, `/health/ready` returns 503 with reason `model_not_loaded` and the service retries loading every 5 s. The `model_loaded` event is logged with `model_version`. `/version` and `GET /v1/model` include `model_version`.
- **Files:** `services/bot-detector/**`.
- **Tests:** unit (scoring with a fixture model, reasons, missing telemetry → high probability for the naive-bot profile) + integration (rate counter windows, latency budget).
- **Acceptance:** suites green; the container is not ready with an empty `MODEL_DIR` and becomes ready within 10 s of the model files appearing.

### M7 — Booking API HTTP layer
- **Tasks:** API routers, deps, HTTP adapters (`HttpPaymentClient` with retries using the same key, `HttpBotScorer` fail-open, `JwtAdmissionVerifier`), workers (hold sweeper, inventory reporter under the PG leader lock), container, `create_app`, Dockerfile (entrypoint: `uvicorn booking_api.main:app --workers ${UVICORN_WORKERS} --backlog 4096 --timeout-graceful-shutdown 20`). Add `CHAOS_ERROR_RATE` handling.
- **Files:** `services/booking-api/src/booking_api/{api,adapters,workers}/**`, `main.py`, `container.py`, `settings.py`, `Dockerfile`.
- **Tests:** unit (all HTTP-level cases via ASGITransport + fakes; respx for adapters: retry with the same key, timeout → None) + integration (full app against real PG with respx-mocked payment/bot).
- **Acceptance:** suites green; OpenAPI is served at `/docs` and the generated schema matches the contracts in §5.5 (snapshot test `test_openapi_snapshot.py` compares against a committed `openapi.json`).

### M8 — Queue service
- **Tasks:** Lua scripts, `RedisQueueStore`, rate limiter, `JwtTokenIssuer`, `HttpTrainCatalog` (30 s TTL cache), `QueueService`, `Admitter` (tick every 200 ms as leader), queue reporter, API, Dockerfile.
- **Files:** `services/queue-service/**`.
- **Tests:** unit (fakeredis[lua]) + integration (real Redis: 2,000 concurrent joins → unique positions 0..1999, admission rate within ±5 % over 10 s).
- **Acceptance:** suites green; a token issued by queue-service verifies in booking-api (cross-package contract test in `tests/e2e` comes in M9; here, a unit test uses both libraries' code paths with the same key).

### M9 — Web UI, Docker images, compose stack, E2E and concurrency gate
- **Tasks:**
  1. `services/web`: `index.html` / `app.js` / `styles.css` (train list, join queue, waiting screen with position/ETA, booking form with telemetry capture, result screen, footer `Release <git_sha>` + `RELEASE_BANNER`). nginx config with `/api/queue/` and `/api/booking/` proxies, `X-Request-Id`, gzip, `version.json` with `Cache-Control: no-store`.
  2. `deploy/compose/docker-compose.yml`: postgres, redis, `migrate` one-shot (booking-api image running `alembic upgrade head`), `model-init` one-shot (image `${REGISTRY}/tatkalguard-bot-model:${MODEL_TAG}`, copies into named volume `tg-model`), the 4 services (depends_on with health conditions; bot-detector also `depends_on: model-init: condition: service_completed_successfully` and mounts `tg-model` at `/app/model:ro`), web on host port 8080, booking-api on 18000 (gate only). Images come from `${REGISTRY}/tatkalguard-<svc>:${IMAGE_TAG}`. Add a `docker-compose.gate.yml` override (`BOT_CHECK_MODE=shadow`, `UVICORN_WORKERS=4`, `PAYMENT_FAILURE_RATE=0`) and e2e overrides (`ALLOW_ADMIN_RESET=true`, `MOCK_ALLOW_FORCED_OUTCOME=true`, `FORWARD_MOCK_HEADERS=true`).
  3. `scripts/ci/build.sh` (builds 7 app images for the native architecture: booking-api, queue-service, bot-detector, payment-mock, web, simulator [Dockerfile stub OK until M10] and ops [stub until M14]; `--build-arg GIT_SHA`. Base images must be multi-arch per §0.1 rule 5. When `MODEL_STATUS=candidate` (default for local `make build`), it also builds `tatkalguard-bot-model:${GIT_SHA}`), `scripts/ci/e2e.sh`, `scripts/ci/concurrency-gate.sh`.
  4. The E2E tests and the concurrency gate (§6.2).
- **Files:** `services/web/**`, `deploy/compose/*`, `tests/e2e/**`, `tests/concurrency/**`, `tests/conftest.py`, scripts.
- **Tests:** `e2e`, `concurrency`.
- **Acceptance:** `make build && make test-e2e && make test-concurrency` green; the gate report shows 100/4,900/0 and finishes in < 120 s; manual check: opening `http://localhost:8080` and booking a seat works end to end.

### M10 — Locust simulator
- **Tasks:** `HumanUser` (weight `HUMAN_WEIGHT`, default 8), `NaiveBotUser` (default 1), `StealthBotUser` (default 1). Each uses `libs/behavior` for think times and telemetry; bots poll aggressively (0.2 s) and rotate `X-Sim-Client-Ip` across a small pool; every request sets `X-Sim-Actor`. Each Locust user picks a target train from env `TARGET_TRAIN_ID`. Add a Dockerfile (supports `--headless -u N -r R -t T`).
- **Files:** `simulator/**`.
- **Tests:** unit (identity generation, header construction, flow state machine against respx); `scripts/ci/locust-smoke.sh` runs 60 s headless against compose with 100 users and asserts: Locust failure ratio < 1 % (excluding expected 403/409/425/429, which the flows mark as success), at least 1 booking confirmed, at least 1 bot blocked.
- **Acceptance:** smoke green; with `SIM_LABEL_LOGGING=true`, compose logs show `bot_blocked` events whose `sim_actor` is bot in ≥ 90 % of cases.

### M11 — Logging pipeline and Kibana dashboards (compose)
- **Tasks:** `observability/elasticsearch/index_template.json` (mappings in §5.6); Logstash pipeline (beats input 5044; drop events where `service` is missing; `date` filter on `@timestamp`; output index `tatkalguard-logs-%{+YYYY.MM.dd}`); `filebeat.compose.yml` (`filestream` input on `/var/log/tatkalguard/*.log` from the shared `tg-logs` named volume, `ndjson` parser into root, per D19); the `LOG_FILE` file handler in `libs/common/logging.py`, set for every service in `docker-compose.yml`; `docker-compose.elk.yml` (ES with `discovery.type=single-node`, `node.store.allow_mmap=false` so no host `vm.max_map_count` change is needed on any OS, 1 GiB heap); `build_saved_objects.py` → `saved_objects.ndjson` (data view + 9 panels + dashboard); `check_dashboard_data.py` (runs each panel's aggregation against ES and asserts non-empty buckets); a `make elk-up` target that loads the template and imports the dashboards.
- **Files:** `observability/**`, `deploy/compose/docker-compose.elk.yml`.
- **Tests:** unit (`build_saved_objects.py` output is deterministic and valid JSON per line, each panel references the data view id, and the dashboard references all 9 panels); a manual/integration script `scripts/ci/elk-smoke.sh`: start the stack + ELK → run the Locust smoke → `check_dashboard_data.py` passes.
- **Acceptance:** the Kibana dashboard shows data in all panels after a Locust run (take screenshots for `docs/`).

### M12 — Vault and Jenkins CI (through Docker Hub push)
- **Tasks:**
  1. `infra/vault/*`: policies, `bootstrap.sh` (the server config is passed inline as `VAULT_LOCAL_CONFIG` in `infra/jenkins/docker-compose.yml`) (idempotent: init only if not initialised; stores the init JSON at `~/.tatkalguard/vault-init.json` with mode 600), `unseal.sh`.
  2. `infra/jenkins/*`: Dockerfile (tools from §0, the docker group GID passed as a build arg), `plugins.txt` (`workflow-aggregator`, `git`, `github`, `configuration-as-code`, `job-dsl`, `junit`, `coverage`, `credentials-binding`, `timestamper`, `ws-cleanup`, `pipeline-stage-view`), `casc.yaml` (admin user from env, credentials `vault-role-id`, `vault-secret-id`), `jobs.groovy` (pipeline job `tatkalguard`, SCM = GitHub repo URL from env, `triggers { githubPush() }`, `disableConcurrentBuilds()`), `docker-compose.yml` (Jenkins on network `tg-infra`, published on host port 8090, named volume `jenkins_home`, Docker socket mounted, `entrypoint.sh` fixing the socket group at start-up; Vault on `tg-infra`, published on `127.0.0.1:8200`, named volume `vault_data`. **No** `network_mode: host`, and no bind mounts of `~/.kube` or other host paths). `scripts/dev/infra-up.sh`: `docker compose up -d --wait`, then `docker network connect kind tg-jenkins` (ignore "already connected"), then `kind get kubeconfig --internal --name tatkalguard | docker exec -i tg-jenkins sh -c 'mkdir -p ~/.kube && cat > ~/.kube/config'`. If the cluster does not exist yet, it prints a warning and skips the kubeconfig step. Jenkins global env: `VAULT_ADDR=http://vault:8200`, `APP_URL=http://tatkalguard-control-plane` (Ingress via the kind network), `REGISTRY`, `PLATFORMS` (empty = native).
  3. `Jenkinsfile` with stages Setup → Static analysis (parallel) → Unit → ML train & gate → Build images → Integration → E2E + Concurrency gate → Image scan → Push (main only). The ML stage implements §2.6 exactly: `rc = sh(script: 'bash scripts/ci/ml.sh', returnStatus: true)`. On `0` it sets `MODEL_STATUS=candidate` and `MODEL_TAG=GIT_SHA`. On `2` it calls `unstable('Model gate failed: keeping champion model')`, sets `MODEL_STATUS=rejected` and sets `MODEL_TAG` from `bash scripts/ci/model-resolve.sh` (any non-zero exit → `error`). Anything else → `error`. Later stages must **not** be skipped on UNSTABLE. Build parameter `ML_LABEL_NOISE` (string, default `0`). Post: `junit`, coverage publish, `archiveArtifacts` for `reports/**` and `ml/artifacts/*.json`, and `scripts/ci/cleanup.sh` (compose down -v).
  4. `scripts/ci/vault-env.sh` (AppRole login with the `vault` CLI → exports a short-lived `VAULT_TOKEN`); `scripts/ci/push.sh` (reads Docker Hub creds from Vault, `docker login --password-stdin`; creates builder `tg-multi` if missing; for each app image, plus the model image when `MODEL_STATUS=candidate`, runs `docker buildx build --platform "${PLATFORMS-linux/amd64,linux/arm64}" --cache-from/--cache-to type=registry,... -t :<sha> -t :latest --push`; finally `docker buildx imagetools inspect` confirms both platforms are present in each manifest. Model images never get `:latest`. Only `promote-model.sh` moves `:champion`); `scripts/ci/trivy.sh` (`--severity CRITICAL --ignore-unfixed --exit-code 1`); `scripts/ci/secrets-scan.sh` (gitleaks).
  5. `scripts/dev/tunnel.sh` (checks that `ngrok` is installed and authenticated, runs `ngrok http 8090`, reads the public URL from ngrok's local API at `http://127.0.0.1:4040/api/tunnels`, and prints `<url>/github-webhook/`). `docs/runbook.md` section: install ngrok (macOS `brew install ngrok`; WSL2 apt repo), `ngrok config add-authtoken`, and add the GitHub webhook (content type `application/json`, event "Just the push event"). Re-paste the URL whenever ngrok restarts.
- **Files:** `infra/**`, `Jenkinsfile`, `scripts/ci/*`.
- **Tests:** `tests/infra/test_jenkinsfile.py` (every `sh` step calls `scripts/ci/*.sh`, and each script exists); shellcheck on all scripts (added to infra-lint).
- **Acceptance:** `bash scripts/dev/infra-up.sh` brings Jenkins up at `http://localhost:8090` with the job pre-created, and `docker exec tg-jenkins docker version` works (socket group fix); a push to GitHub triggers a Jenkins build automatically; all stages through Push are green; images with the commit SHA tag are visible on Docker Hub with **both** `linux/amd64` and `linux/arm64` listed; for bootstrapping, the first green build's model is manually promoted once with `bash scripts/ci/promote-model.sh` (created in M16; until then, a one-line `docker buildx imagetools create` documented in the runbook); a build with `ML_LABEL_NOISE=0.35` ends UNSTABLE, still pushes the app images, and runs E2E against the champion model; a deliberately broken seat query (local experiment, not committed) makes the concurrency gate fail the build.

### M13 — Kubernetes deployment with Ansible (core app, zero-downtime)
- **Tasks:**
  1. kind cluster: `deploy/kind/cluster.yaml` (name `tatkalguard`; `networking.apiServerAddress: 127.0.0.1`, `apiServerPort: 16443`; control-plane node labelled `ingress-ready=true` with `extraPortMappings` containerPort 80 → hostPort 8088, `listenAddress: 127.0.0.1`; 2 workers; `kindest/node` image pinned in `versions.env`). `scripts/dev/cluster-up.sh` is idempotent (skips creation if `kind get clusters` lists it) and re-runs `infra-up.sh`'s network-connect + kubeconfig step if Jenkins is running. `cluster-down.sh` deletes it. Makefile targets `cluster-up` and `cluster-down`.
  2. Ansible skeleton: `ansible.cfg`, `requirements.yml`, inventory, group_vars (§5.9). `vault_addr` comes from env `VAULT_ADDR` (host default `http://127.0.0.1:8200`; Jenkins `http://vault:8200`). The kubeconfig context comes from env `K8S_CONTEXT` (default `kind-tatkalguard`).
  3. Roles `cluster_addons` (apply the pinned ingress-nginx kind-provider manifest and the metrics-server manifest patched with `--kubelet-insecure-tls`; wait for both to be Available; `kubectl top nodes` equivalent via `k8s_info` on `nodes.metrics.k8s.io` returns data), `namespace`, `vault_secrets` (`community.hashi_vault.vault_kv2_get` → Secrets `tatkalguard-db`, `tatkalguard-redis`, `tatkalguard-app`, `dockerhub-pull`), `postgres` (StorageClass `standard`), `redis`, `ingress` (no host rule, path-based: `/` → `web`), `db_migrate` (Job named `migrate-<sha>`; `wait_condition` Complete; fail on Failed), `app_service` (Deployment with `RollingUpdate maxSurge:1 maxUnavailable:0`, readiness `/health/ready` period 5 s, liveness `/health/live`, `preStop: sleep 5`, `terminationGracePeriodSeconds: 30`, `POD_NAME` from the downward API, resources from vars, `imagePullSecrets`; Service; PDB `minAvailable: 1` when replicas > 1; HPA autoscaling/v2), `release_record`.
  4. Playbooks `bootstrap.yml` (starts with `cluster_addons`) and `deploy.yml`. `deploy.yml` takes `-e image_tag=<sha> -e model_tag=<sha>`, refreshes secrets, runs migrations, applies `app_service` for each service in dependency order (payment-mock, bot-detector, booking-api, queue-service, web), waits for each rollout (`kubernetes.core.k8s` with `wait: true`, `wait_condition: {type: Available}` and the generation observed), then updates ConfigMap `tatkalguard-release` (`app_previous ← app_current`, `app_current ← image_tag`, `model_previous ← model_current`, `model_current ← model_tag`). `app_service` supports an optional `init_containers` var. bot-detector uses it to run `tatkalguard-bot-model:{{ model_tag }}` into an `emptyDir` mounted at `/app/model`, so changing only `model_tag` also triggers a rolling update.
  5. `scripts/ci/deploy.sh`; Jenkins stage `Deploy` (main only), running `scripts/demo/zero_downtime_probe.sh` in parallel for the duration of the deploy, which fails the stage if any non-2xx response is seen. The probe targets `${APP_URL:-http://localhost:8088}`.
  6. Seed a demo train after deploy (`ops seed`, temporary: run via `kubectl run` until the ops image exists in M14).
- **Files:** `deploy/kind/cluster.yaml`, `scripts/dev/cluster-{up,down}.sh`, `deploy/ansible/**`, `scripts/ci/deploy.sh`, `scripts/demo/zero_downtime_probe.sh`, `Jenkinsfile`.
- **Tests (infra):** render every template with sample vars → kubeconform (strict, with the K8s version from `versions.env`); `test_rollout_policy.py`: every Deployment has `maxUnavailable: 0`, readiness and liveness probes, resource requests/limits, a non-root `securityContext`, preStop; every Deployment with ≥ 2 replicas has a PDB; HPAs exist for the 5 services; ansible-lint profile `production`.
- **Acceptance:** `make cluster-up` followed by `uv run ansible-playbook bootstrap.yml && uv run ansible-playbook deploy.yml -e image_tag=<sha>` on a fresh kind cluster yields a working app at `http://localhost:8088/` (no hosts-file edits); `kubectl get --raw /apis/metrics.k8s.io/v1beta1/nodes` returns 3 nodes; a Jenkins-run deploy reaches the cluster through the internal kubeconfig; changing `RELEASE_BANNER`, pushing and letting Jenkins deploy shows the new banner on browser refresh, with the probe reporting 0 failed requests.

### M14 — Autoscaling and scheduled pre-scaling
- **Tasks:** `tools/ops` package + Dockerfile (`tatkalguard-ops` image, added to build/push); `prescale.py` (for each target from a mounted ConfigMap, patch the HPA `spec.minReplicas`; if the deployment's current replicas < min, patch the deployment scale too; log `prescale_applied`); role `prescale` (ServiceAccount, Role limited to `get/patch` on `horizontalpodautoscalers` and `deployments/scale` in the namespace, RoleBinding, ConfigMap with targets, CronJobs per surge window with `timeZone`, `concurrencyPolicy: Forbid`, `startingDeadlineSeconds: 120`); `scripts/demo/surge.sh` (seeds a train opening in N minutes, runs `kubectl create job --from=cronjob/prescale-up-tatkal_ac`, then starts Locust as a K8s Job with 1,000 users).
- **Files:** `tools/ops/**`, `deploy/ansible/roles/prescale/**`, `scripts/demo/surge.sh`.
- **Tests:** unit (prescale logic with a mocked K8s API: up/down, idempotent, never lowers minReplicas below the base value); infra (CronJob schedules computed correctly from `surge.yml`: 10:00 with lead 5 → `55 9 * * *`; RBAC least privilege asserted).
- **Acceptance:** a manually triggered prescale-up raises booking-api to 6 ready pods within 2 minutes; the surge demo makes HPA scale booking-api beyond surge min under load (`kubectl get hpa -w` shows it); prescale-down returns min to 2.

### M15 — ELK on Kubernetes
- **Tasks:** roles `elasticsearch` (single-node StatefulSet, 1 GiB heap, PVC 10 Gi on StorageClass `standard`, `xpack.security.enabled=false`, `node.store.allow_mmap=false` so kind nodes need no `vm.max_map_count` change on any host OS, index template applied by a Job), `logstash` (Deployment + ConfigMap pipeline), `kibana` (Deployment + Service with `server.basePath=/kibana` and `server.rewriteBasePath=true`; path `/kibana` added to the `ingress` role, so Kibana is at `http://localhost:8088/kibana/`), `filebeat` (DaemonSet with RBAC, autodiscover restricted to namespace `tatkalguard`, `add_kubernetes_metadata`), `kibana_dashboards` (Job using the ops image: wait for Kibana status green → import `saved_objects.ndjson`); playbook `observability.yml`, included from `bootstrap.yml`.
- **Files:** `deploy/ansible/roles/{elasticsearch,logstash,kibana,filebeat,kibana_dashboards}/**`, `deploy/ansible/playbooks/observability.yml`.
- **Tests:** infra render/kubeconform/policy tests extended to these roles.
- **Acceptance:** after the surge demo, `kubectl -n observability port-forward svc/elasticsearch 9201:9200` + `check_dashboard_data.py --es-url http://localhost:9201` passes; the Kibana dashboard shows bookings/sec, seats left, queue length, bots blocked and pod-count rising during prescale/HPA.

### M16 — Post-deploy verification and automatic rollback
- **Tasks:**
  1. `verify_release.py` steps: (a) wait until all deployments report `updatedReplicas == replicas` with the new image; (b) seed train `VERIFY-<sha>` with 50 seats, opening now; (c) smoke flow (join → admitted → book) passes; (d) run an in-process load burst (300 human-profile booking attempts via httpx, concurrency 50) on the verify train; (e) invariants `ok=true` for **all** trains; (f) wait 30 s for log ingestion, then query ES for the window since deploy start: 5xx ratio of `http_request` events from the new `version` ≤ `MAX_ERROR_RATE` (default 0.02, minimum 200 requests, else use the burst's own measured ratio); (g) emit `release_verified` or `release_verification_failed` with the reasons; exit 0/1.
  2. Role `ops_job` (generic: create Job from the ops image with args, wait up to timeout, fetch logs, register rc). Playbooks `verify.yml`, `event.yml` (wraps `ops_job` to run `tatkal_ops.events`) and `rollback.yml` (read `app_previous`/`model_previous` from `tatkalguard-release`; if empty → fail loudly; run `deploy.yml` logic with `image_tag=app_previous model_tag=model_previous` and skip migrations; swap the ConfigMap; emit `rollback_triggered --from <app_current> --to <app_previous> --reason <text>`). `verify_release.py` additionally asserts that bot-detector's `GET /v1/model` reports `MODEL_TAG`.
  3. Jenkins: stage `Verify release` (main only). In `post { failure }`: if `env.DEPLOY_STARTED == 'true'` → `bash scripts/ci/rollback.sh`. In `post { success }` **and** `post { unstable }` (both on main, after verification passed): emit `release_deployed`, then run `bash scripts/ci/promote-model.sh`. With `MODEL_STATUS=candidate` it retags `:champion` and emits `model_promoted`. With `rejected` it emits `model_rejected` (with metrics from `ml/artifacts/gate.json`). A rolled-back release never promotes its model.
  4. `scripts/demo/break_release.sh`: commit a change to `inventory/group_vars/all/services.yml` setting `CHAOS_ERROR_RATE: 0.3` for booking-api on a demo branch merged to main. CI passes (CI stacks don't use that var), the deploy happens, verification fails, and rollback restores the previous version.
- **Files:** `tools/ops/src/tatkal_ops/{verify_release,invariants,es_queries,events}.py`, `deploy/ansible/roles/ops_job/**`, `deploy/ansible/playbooks/{verify,rollback,event}.yml`, `scripts/ci/{rollback,promote-model}.sh`, `Jenkinsfile`, scripts.
- **Tests:** unit (verify_release decision logic with mocked HTTP/ES/K8s: passes on a healthy release; fails on oversell, on error rate 3 %, on a wrong model version, and when the rollout is incomplete; `promote-model.sh` with a stub `docker` for candidate vs rejected); infra (playbook syntax check, rollback uses `app_previous` and `model_previous`).
- **Acceptance:** running `break_release.sh` makes Jenkins deploy, verification fail and rollback complete automatically. Afterwards `GET /version` shows the previous SHA, Kibana's "Releases, rollbacks & models" panel shows `rollback_triggered`, and the build is marked FAILED. A build with `ML_LABEL_NOISE=0.35` deploys new app code with the unchanged champion model, ends UNSTABLE, and shows `model_rejected` in Kibana. The next normal build ends SUCCESS and shows `model_promoted`.

### M17 — Hardening, documentation and demo rehearsal
- **Tasks:** Fix all Trivy CRITICAL findings (base image bumps). Confirm every container runs as non-root with a read-only root filesystem where feasible. Write `README.md` (architecture diagram, quickstart, links), `docs/runbook.md` (from-zero setup with **separate, side-by-side steps for macOS and Windows (WSL2)**: Docker Desktop install and resource settings, `.wslconfig`, cloning inside WSL2, host tools, `doctor.sh`, `make cluster-up`, Vault bootstrap/unseal, `infra-up.sh`, webhook tunnel, bootstrap playbook; troubleshooting table covering at least CRLF line endings, docker.sock permission denied, Docker Desktop memory too low, port already in use, Apple Silicon `exec format error`, and kind cluster lost after a Docker Desktop restart → `make cluster-up` + redeploy), `docs/demo-script.md` (ordered demo covering every row in Appendix A, with expected outputs) and `docs/rubric-traceability.md`. Do a full from-scratch rehearsal following only the runbook, first on the **primary Windows PC**, then on the **Apple Silicon Mac**. On the Mac, deploy the exact image tags pushed from the Windows build, to prove the multi-arch images work. If the agent only has access to one machine, rehearse there and record the other as a pending human check in `docs/open-questions.md`.
- **Acceptance:** a clean-machine rehearsal following the runbook succeeds without undocumented steps on each available OS; every Appendix A row is demonstrated; the Jenkins pipeline is green on `main`.

---

## 8. CI setup

### 8.1 Pre-commit (every local commit)
`.pre-commit-config.yaml` hooks: `ruff` (with `--fix`), `ruff-format`, `check-yaml` (allow multiple documents), `end-of-file-fixer`, `trailing-whitespace`, `yamllint`, `gitleaks`, `shellcheck`. Mypy and tests are **not** pre-commit hooks (too slow); they run in `make check` and Jenkins.

### 8.2 Jenkins pipeline (every push to GitHub, via webhook)

| # | Stage | Script | Must pass | Notes |
|---|---|---|---|---|
| 1 | Setup | `scripts/ci/setup.sh` | yes | `uv sync --frozen --all-packages`; `ansible-galaxy collection install -r deploy/ansible/requirements.yml` |
| 2a | Lint | `scripts/ci/lint.sh` | yes | `ruff check .` and `ruff format --check .` |
| 2b | Type check | `scripts/ci/typecheck.sh` | yes | `mypy` strict over all `src/` packages |
| 2c | Infra lint | `scripts/ci/infra-lint.sh` | yes | `hadolint` on every Dockerfile, `yamllint .`, `ansible-lint`, `shellcheck scripts/**/*.sh`, `pytest -m infra` (includes kubeconform) |
| 2d | Secret scan | `scripts/ci/secrets-scan.sh` | yes | `gitleaks detect --redact --exit-code 1` |
| 3 | Unit tests | `scripts/ci/unit.sh` | yes | coverage gates §6.4; JUnit + Cobertura XML |
| 4 | ML train & gate | `scripts/ci/ml.sh`, `scripts/ci/model-resolve.sh` | exit 2 → UNSTABLE, not failure | §2.6: gate fail → champion model, build continues; no champion or exit 1 → FAILURE; artifacts archived |
| 5 | Build images | `scripts/ci/build.sh` | yes | 7 app images tagged `${GIT_SHA}` (native arch) + model image if candidate |
| 6 | Integration | `scripts/ci/integration.sh` | yes | compose project `tg-ci-int` |
| 7 | E2E + Concurrency | `scripts/ci/e2e.sh`, then `scripts/ci/concurrency-gate.sh` | yes | compose project `tg-ci-e2e`; gate report archived |
| 8 | Image scan | `scripts/ci/trivy.sh` | yes | CRITICAL, fixed-only |
| 9 | Push | `scripts/ci/push.sh` | yes (main) | multi-arch (`linux/amd64,linux/arm64`) `:${GIT_SHA}` + `:latest`; model image `:${GIT_SHA}` only if candidate |
| 10 | Deploy | `scripts/ci/deploy.sh` ‖ `scripts/demo/zero_downtime_probe.sh` | yes (main) | sets `DEPLOY_STARTED=true` first |
| 11 | Verify release | `scripts/ci/verify.sh` | yes (main) | ansible `verify.yml` |
| post | always | `scripts/ci/cleanup.sh` | — | compose down -v, publish reports |
| post | failure && DEPLOY_STARTED | `scripts/ci/rollback.sh` | — | ansible `rollback.yml` |
| post | success or unstable (main) | `scripts/ci/promote-model.sh` | — | emits `release_deployed`; candidate → `:champion` + `model_promoted`; rejected → `model_rejected` |

Pipeline options: `timestamps()`, `disableConcurrentBuilds()`, `timeout(time: 60, unit: 'MINUTES')` (the multi-arch push dominates; target < 15 min once the registry cache is warm), `buildDiscarder(logRotator(numToKeepStr: '20'))`. Env: `GIT_SHA = sh(script: 'git rev-parse --short=12 HEAD', returnStdout: true).trim()`, `REGISTRY` = Docker Hub namespace (non-secret, from Jenkins global env).

### 8.3 Branch policy
- `main` runs every stage including deploy.
- Other branches (if a multibranch job is added later, see Q12) run stages 1–8 only.

---

## 9. Assumptions and open questions

### 9.1 Assumptions (defaults the agent uses unless told otherwise)

| # | Assumption |
|---|---|
| A1 | The deployment target is **one local kind cluster** on the same machine that runs Jenkins and Vault in Docker (R1). The **primary machine is a Windows PC (WSL2, amd64)**. The full stack must also run on an **Apple Silicon Mac** (R3). Linux also works but isn't a target. |
| A2 | "Tatkal opening" windows are 10:00 IST (AC) and 11:00 IST (non-AC). Pre-scaling starts 5 min before and ends 30 min after. All are configurable in `surge.yml`. Demo trains can open at any time via the admin API. |
| A3 | One booking = one passenger = one seat. The lowest-numbered available seat is allocated. No berth preferences, quotas or waitlist. |
| A4 | No per-user booking limit is enforced (the spec does not state one). |
| A5 | "5,000 simultaneous bookings" means 5,000 requests released together by a barrier, with ≤ 1,000 concurrent TCP connections from one client process, sent directly to booking-api with valid admission tokens and bot checks in shadow mode. "Exactly 100 succeed" means exactly 100 HTTP 201 / CONFIRMED bookings. |
| A6 | Users are identified by an `X-User-Id` header with no authentication. Bot resistance comes from the queue, admission tokens, rate limits and the ML detector. |
| A7 | Bot-detector training data is **synthetic**, from `libs/behavior` profiles. No real user data exists. |
| A8 | Model quality gates: human FPR ≤ 2 %, bot recall ≥ 90 %, stealth-bot recall ≥ 75 %, ROC-AUC ≥ 0.95 on the held-out test split. A gate failure **keeps the champion model and marks the build UNSTABLE** (R2, §2.6). |
| A9 | The bot check **fails open** when the detector is unavailable or slower than 100 ms (R4). |
| A10 | The payment service is a mock with no money semantics beyond `amount_paise = train.fare_paise`. |
| A11 | Auto-rollback is triggered by the post-deploy verification stage: invariants fail (any oversell/duplicate) **or** the 5xx ratio of the new version is > 2 % in the verification window. There is no continuous guard after that window (R5). |
| A12 | The concurrency gate and E2E tests run on Docker Compose inside CI, **before** pushing images, not on Kubernetes. |
| A13 | DB migrations follow expand/contract, so a rollback to the previous image never needs a schema downgrade. |
| A14 | Elasticsearch/Kibana run without X-Pack security inside the cluster, which is reachable only from the local machine. Vault protects application and registry credentials. |
| A15 | GitHub reaches Jenkins through **ngrok** (R6). The repository is on GitHub with the `main` branch. On the free ngrok plan the public URL changes whenever ngrok restarts, and the runbook explains how to update the webhook URL. `scripts/dev/tunnel.sh` starts `ngrok http 8090` and prints the exact webhook URL to paste. **Changed in M17:** ngrok runs as the official container `tg-ngrok` on `tg-infra` (antivirus quarantined the Windows binary), the token lives in `~/.tatkalguard/ngrok.env`, and the free plan's fixed `ngrok-free.dev` domain keeps the webhook URL stable. |
| A16 | A minimal web UI is in scope, because the guidelines require visible changes on refresh even though the spec does not mention a UI. |
| A17 | Log retention: daily indices, no ILM policy (demo lifetime). |

### 9.2 Decisions confirmed by the user (2026-12-02)

These are fixed requirements. Do not revisit them.

| # | Decision |
|---|---|
| R1 | Kubernetes target is **kind** (§0.2). |
| R2 | When the retrained model fails its quality gate, **keep the previous approved (champion) model, deploy the app anyway, and mark the build UNSTABLE** (§2.6, D7). |
| R3 | **Windows is the primary machine**, and everything must also run on an **Apple Silicon Mac**. Every pushed image is multi-arch `linux/amd64` + `linux/arm64` (D18). |
| R4 | The bot check **fails open** during a detector outage (D9). |
| R5 | Auto-rollback covers the **post-deploy verification window only**. No continuous release guard. |
| R6 | GitHub → Jenkins webhook goes through **ngrok** (A15). |
| R7 | Docker Hub repositories are **public**. A pull secret is still configured to avoid anonymous rate limits. |
| R8 | **Deadline: 2026-12-16** (two weeks from 2026-12-02). The **full plan M0–M17 is in scope**. Follow the schedule in §7.0. |

### 9.3 Remaining open questions (the agent proceeds with the default)

| # | Question | Default used |
|---|---|---|
| Q2 | How much RAM does the primary Windows PC have? ELK + app + Jenkins need ≈ 14 GB given to WSL2. With 16 GB, run the surge demo with Jenkins stopped. With less, ELK and a surge test cannot run at the same time. | ≥ 16 GB host |
| Q4 | Docker Hub namespace (username) | read from Vault `secret/tatkalguard/dockerhub` + Jenkins env `REGISTRY` |
| Q7 | Is a per-user booking cap or a multi-passenger booking (real Tatkal allows up to 4 passengers) required? | no (A3, A4) |
| Q8 | What error-rate threshold and verification window define "a spike in errors"? | > 2 % 5xx during the ~3-minute verification window |
| Q10 | Should Elasticsearch security be enabled, with its credentials in Vault? | disabled (A14) |
| Q11 | Should the bot model be retrained on labelled traffic exported from ELK simulation runs, as well as synthetic data? | synthetic only (A7) |
| Q12 | Single pipeline job on `main`, or a multibranch pipeline with PR builds? | single job on `main` |
| Q15 | Is Docker Desktop's licence acceptable on every team machine? (It is free for education and personal use.) If not, use Colima on macOS and Docker Engine inside WSL2 on Windows; the plan works unchanged on both. | Docker Desktop |

---

## Appendix A — Rubric traceability

| Guideline requirement | Where it is implemented | Milestone | How to demonstrate |
|---|---|---|---|
| Git + GitHub version control | repo, commits per milestone | M0+ | `git log` |
| Jenkins with GitHub hook trigger for GITScm polling, Jenkins pipeline | `infra/jenkins/jobs.groovy` (`githubPush()`), `Jenkinsfile` | M12 | push → build starts automatically |
| Jenkins fetches and builds the code | stages Setup / Build images | M12 | Jenkins stage view |
| Automated tests | stages Unit / Integration / E2E / Concurrency gate / ML gate | M12 | JUnit + coverage reports in Jenkins |
| Push images to Docker Hub | `scripts/ci/push.sh` | M12 | Docker Hub tags = git SHA |
| Deploy to target system | Ansible `deploy.yml` → kind cluster | M13 | `kubectl get pods`, `http://localhost:8088/` |
| Changes visible on refresh | rolling update + `RELEASE_BANNER` + zero-downtime probe | M13 | change banner → push → refresh |
| Docker + Docker Compose | Dockerfiles, `deploy/compose/*` | M4–M11 | `docker compose up` |
| Ansible playbooks | `deploy/ansible/playbooks/*` | M13–M16 | Jenkins deploy logs |
| Kubernetes orchestration & scaling | `app_service` role, HPA, prescale CronJobs | M13–M14 | `kubectl get hpa -w` during surge |
| ELK: logs → Kibana dashboard | Filebeat, Logstash, ES, Kibana, `saved_objects.ndjson` | M11, M15 | "TatkalGuard — Surge Control" dashboard |
| **Adv:** Vault | `infra/vault`, `vault_secrets` role, `push.sh` | M12–M13 | `vault kv get`; no secrets in repo (gitleaks) |
| **Adv:** Ansible roles | 15+ roles incl. generic `app_service` | M13–M16 | `deploy/ansible/roles/` |
| **Adv:** K8s HPA | autoscaling/v2 HPAs | M13–M14 | HPA scale-out under Locust |
| **Adv:** Live patching | RollingUpdate maxUnavailable 0, probes, PDB, preStop | M13 | probe reports 0 errors during deploy |
| **Innovation** | CI concurrency gate (5,000→100), ML quality gate, time-zone-aware pre-scaling, invariant-based auto-rollback, detector-accuracy panel from simulation labels | M5, M9, M14, M16 | demo script |
| **Domain-specific** | MLOps (retrain every build, quality gate, champion/challenger promotion with Docker Hub as model registry, model version tracked per release and restored on rollback) + DevSecOps (Vault, gitleaks, Trivy, non-root images, bot defence) | M5–M6, M12, M16, M17 | ML gate stage; `ML_LABEL_NOISE=0.35` build → UNSTABLE + `model_rejected`; next build → `model_promoted` |
