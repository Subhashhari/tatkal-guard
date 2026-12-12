# TatkalGuard

A surge-proof, bot-resistant Tatkal-style train ticket booking system with a fully automated
DevOps pipeline (CSE 816 Software Production Engineering final project).

When Tatkal booking opens, thousands of users and bots arrive in the same second for a few
hundred seats. TatkalGuard:

* **never oversells a seat:** one atomic SQL statement per hold, backed by a database
  constraint, and proven on every build by firing 5,000 simultaneous requests at 100 seats;
* **admits users fairly** through a Redis waiting room, first come first served, at a fixed
  rate;
* **blocks bots** with an ML detector that is retrained and quality-gated on every build;
* **scales before the surge** with time-zone-aware pre-scaling, then CPU autoscaling;
* **ships every change automatically:** push → tests and gates → Docker Hub → Ansible →
  Kubernetes with zero downtime → post-deploy verification → automatic rollback.

## Documentation

| Document | For |
|---|---|
| [docs/project-guide.md](docs/project-guide.md) | the whole project explained: how it works, every design choice and its alternatives, every file |
| [docs/runbook.md](docs/runbook.md) | setting up from nothing on macOS or Windows, operating, troubleshooting |
| [docs/demo-script.md](docs/demo-script.md) | the ordered demo, with expected output for each step |
| [docs/rubric-traceability.md](docs/rubric-traceability.md) | where each course requirement is implemented and its evidence |
| [docs/open-questions.md](docs/open-questions.md) | questions raised while building, and the defaults chosen |
| [plan.md](plan.md) | the full design, contracts and milestone plan |

## Architecture

```mermaid
flowchart LR
  U["Browser"] --> ING
  L["Locust simulator<br/>(humans + bots)"] --> ING
  subgraph K8S["kind cluster, namespace tatkalguard"]
    ING["Ingress<br/>localhost:8088"] --> WEB["web<br/>(nginx UI + API proxy)"]
    WEB -->|/api/queue| Q["queue-service<br/>(waiting room)"]
    WEB -->|/api/booking| B["booking-api"]
    B -->|score, fail-open| BD["bot-detector<br/>(model image)"]
    B -->|pay, idempotent| P["payment-mock"]
    Q --> R[("Redis")]
    BD --> R
    P --> R
    B --> PG[("PostgreSQL")]
    CJ["prescale CronJobs<br/>(Asia/Kolkata)"] -->|minReplicas| HPA["HPAs"]
  end
  subgraph OBS["namespace observability"]
    FB["Filebeat"] --> LS["Logstash"] --> ES[("Elasticsearch")] --> KB["Kibana"]
  end
  K8S -. JSON logs .-> FB
```

```mermaid
flowchart LR
  GH["git push"] -->|webhook via ngrok| J["Jenkins"]
  J --> T["lint, types, infra lint,<br/>secret scan, unit tests"]
  T --> ML["train bot model<br/>+ quality gate"]
  ML --> BLD["build images"]
  BLD --> G["integration, E2E,<br/>concurrency gate 5,000 → 100"]
  G --> SC["Trivy scan"]
  SC --> PU["push multi-arch<br/>to Docker Hub"]
  PU --> D["Ansible deploy<br/>(rolling, zero downtime)"]
  D --> V["verify release"]
  V -->|pass| OK["release_deployed,<br/>promote model"]
  V -->|fail| RB["automatic rollback"]
  V2["Vault"] -.->|credentials| PU
  V2 -.->|Secrets| D
```

| Piece | Technology |
|---|---|
| Services | Python 3.12, FastAPI, Pydantic v2 (booking-api, queue-service, bot-detector, payment-mock); nginx (web) |
| Data | PostgreSQL 16 (SQLAlchemy Core, Alembic), Redis 7 |
| ML | scikit-learn logistic regression on synthetic behaviour data; the model ships as its own image |
| CI/CD | Jenkins (configured as code), Docker, Docker Compose, Docker Hub, Trivy, gitleaks |
| Deployment | Ansible (17 roles) → Kubernetes on kind, HPA, CronJobs |
| Secrets | HashiCorp Vault (KV v2, AppRole) |
| Logs | Filebeat → Logstash → Elasticsearch → Kibana |
| Load | Locust |

## Quickstart

Windows: run every command in a **WSL2 Ubuntu** shell with the repo cloned inside WSL (for
example `~/projects/tatkal-guard`). macOS: Terminal. Full machine setup:
[runbook §1](docs/runbook.md#1-machine-setup).

```bash
make doctor        # check prerequisites
make setup         # install dependencies and git hooks
make check         # lint, type check, unit and infra tests

make ml-train build && make up    # whole app on Docker Compose: http://localhost:8080
make seed                         # a demo train that opens in 60 s
make test-concurrency             # 5,000 simultaneous bookings on 100 seats
```

Kubernetes, Vault and Jenkins: [runbook §3–§5](docs/runbook.md#3-vault-and-jenkins).

## Repository layout

| Path | Contents |
|---|---|
| `services/` | the five services |
| `libs/` | shared contracts, logging, behaviour profiles, bot features |
| `ml/` | model training, evaluation and quality gate |
| `simulator/` | Locust human and bot users |
| `tools/ops/` | seeding, pre-scaler, release verifier, invariants, events |
| `deploy/` | Compose stacks, kind cluster, Ansible playbooks and roles, pinned versions |
| `infra/` | Vault bootstrap and policies; Jenkins image and configuration |
| `observability/` | Logstash pipeline, index template, Kibana dashboard |
| `scripts/` | one script per Jenkins stage (`ci/`), developer helpers (`dev/`), demo helpers (`demo/`) |
| `tests/` | concurrency gate, E2E and infrastructure tests (unit tests live beside each package) |

## Milestone status

| Milestone | Title | Status |
|---|---|---|
| M0 | Repository scaffolding and tooling | done |
| M1 | Shared libraries | done |
| M2 | Booking domain (pure) | done |
| M3 | Booking persistence (PostgreSQL) | done |
| M4 | Payment mock service | done |
| M5 | ML pipeline and quality gate | done |
| M6 | Bot-detector service | done |
| M7 | Booking API HTTP layer | done |
| M8 | Queue service | done |
| M9 | Web UI, images, compose stack, E2E and concurrency gate | done |
| M10 | Locust simulator | done |
| M11 | Logging pipeline and Kibana dashboards (compose) | done (screenshots pending, OQ5) |
| M12 | Vault and Jenkins CI | done: GitHub push → webhook (ngrok) → Jenkins build #2 green end to end; multi-arch images on Docker Hub (`subhashh2005/tatkalguard-*`) |
| M13 | Kubernetes deployment with Ansible | done (live on kind: bootstrap, deploy, zero-downtime redeploy with 0 failed probes) |
| M14 | Autoscaling and scheduled pre-scaling | done live: prescale 6 pods in 13 s; 1,000-user surge at 200 admissions/s scaled booking-api to its maximum of 10, queue-service and web to theirs (4 failures in 120,000 requests) |
| M15 | ELK on Kubernetes | done live on kind: bootstrap with ELK in 9 min, Kibana at /kibana/, 371,000 log documents from a 1,000-user surge, every dashboard panel has data |
| M16 | Post-deploy verification and automatic rollback | done: Jenkins build #2 deployed dbfd3b3 with 0 failed probe requests, verified it and promoted its model to `:champion`; rollback done live on kind (chaos release caught at 9.1 % 5xx). Rollback through Jenkins not yet demonstrated |
| M17 | Hardening, documentation and demo rehearsal | in progress: runbook, demo script and rubric traceability written; hardening audit and rehearsals pending |
