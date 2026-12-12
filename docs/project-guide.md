# TatkalGuard: the complete project guide

This guide explains the whole project in one place: what it does, how every part works, why
each choice was made, which alternatives were considered, what went wrong along the way, and
what every file is for. Read it top to bottom once; after that, use the contents list to jump
around.

It is written to be read alongside the other documents, not to replace them:

| Document | Use it for |
|---|---|
| [../plan.md](../plan.md) | the original, detailed design and the exact contracts (names, SQL, APIs) |
| [runbook.md](runbook.md) | step-by-step setup on a new machine, and operations |
| [demo-script.md](demo-script.md) | the ordered demo with expected output |
| [rubric-traceability.md](rubric-traceability.md) | where each course requirement is met, with evidence |
| [open-questions.md](open-questions.md) | problems found while building (OQ1–OQ14) and the decisions taken |

State as of **2026-12-11**. Milestones M0–M16 are done; M17 (hardening, docs, rehearsals) is
in progress. The deadline is **2026-12-16**.

---

## Contents

**Part A: the big picture**

1. [What TatkalGuard is](#1-what-tatkalguard-is)
2. [The project in two journeys](#2-the-project-in-two-journeys)
3. [Glossary](#3-glossary)

**Part B: how it works**

4. [Runtime architecture](#4-runtime-architecture)
5. [The booking flow, step by step](#5-the-booking-flow-step-by-step)
6. [Data: PostgreSQL tables and Redis keys](#6-data-postgresql-tables-and-redis-keys)
7. [APIs, error codes and configuration](#7-apis-error-codes-and-configuration)
8. [The bot detector and the ML pipeline](#8-the-bot-detector-and-the-ml-pipeline)
9. [Logging, metrics and the Kibana dashboard](#9-logging-metrics-and-the-kibana-dashboard)
10. [The CI/CD pipeline, stage by stage](#10-the-cicd-pipeline-stage-by-stage)
11. [Kubernetes deployment with Ansible](#11-kubernetes-deployment-with-ansible)
12. [Release verification, rollback and model promotion](#12-release-verification-rollback-and-model-promotion)
13. [Autoscaling and pre-scaling](#13-autoscaling-and-pre-scaling)
14. [Secrets: Vault](#14-secrets-vault)
15. [Testing strategy](#15-testing-strategy)

**Part C: why it is built this way**

16. [Design decisions, with the alternatives](#16-design-decisions-with-the-alternatives)
17. [Where the build differs from the plan](#17-where-the-build-differs-from-the-plan)

**Part D: every file**

18. [File-by-file reference](#18-file-by-file-reference)

**Part E: running it, history and status**

19. [How it runs on the Windows development PC](#19-how-it-runs-on-the-windows-development-pc)
20. [History: milestones and timeline](#20-history-milestones-and-timeline)
21. [Problems hit and how they were fixed](#21-problems-hit-and-how-they-were-fixed)
22. [Measured results](#22-measured-results)
23. [Known limitations](#23-known-limitations)
24. [Current status and what is left](#24-current-status-and-what-is-left)
25. [Questions you may be asked, with answers](#25-questions-you-may-be-asked-with-answers)
26. [Cheat sheet](#26-cheat-sheet)

---

# Part A: the big picture

## 1. What TatkalGuard is

### 1.1 The problem

Indian Railways' *Tatkal* quota opens for booking at a fixed time (10:00 for AC classes, 11:00
for non-AC). In the first seconds, huge numbers of people and booking bots arrive at once for a
few hundred seats. That causes three classic failures:

1. **Overselling.** Two requests grab the same seat because the check ("is it free?") and the
   update ("mark it taken") are not atomic.
2. **Unfairness.** Whoever happens to hit the server first, or sends the most requests, wins.
   Bots win.
3. **Collapse.** The system is sized for normal traffic and falls over under the surge.

### 1.2 What TatkalGuard does

TatkalGuard is a simplified Tatkal booking system plus a complete DevOps pipeline around it:

| Promise | How |
|---|---|
| A seat is never sold twice | One atomic SQL statement holds a seat, a database constraint backs it up, and **every CI build** fires 5,000 simultaneous requests at 100 seats and requires exactly 100 bookings |
| Fair admission | A Redis waiting room admits users first come, first served, at a fixed rate |
| Bots are blocked | An ML model scores every booking attempt; it is retrained and quality-gated on every build |
| It survives the surge | Pods are pre-scaled before the window opens (time-zone aware), then CPU autoscaling handles the rest |
| Every change ships automatically and safely | push → tests and gates → Docker Hub → Ansible → Kubernetes rolling update with zero downtime → post-deploy verification → automatic rollback |
| You can see what happens | All logs go through ELK into a Kibana dashboard |
| Secrets stay secret | Every credential lives in Vault; CI scans for leaked secrets and vulnerable images |

### 1.3 The course context

This is the final project for **CSE 816, Software Production Engineering**. The grading rubric
weights (as recorded when the plan was made):

| Part | Marks | What it asks for |
|---|---|---|
| Working pipeline | 20 | Git/GitHub, Jenkins with a GitHub webhook, automated tests, Docker Hub, Ansible, Kubernetes, ELK, changes visible on refresh |
| Advanced features | 3 | Vault, Ansible roles, Kubernetes HPA, live patching |
| Innovation | 2 | something beyond the basics |
| Domain-specific | 5 | here: **MLOps** and **DevSecOps** |

Every requirement is mapped to code and evidence in
[rubric-traceability.md](rubric-traceability.md) (rows R1–R17).

### 1.4 What it deliberately does not do

From plan §1.3. These were left out on purpose, to keep the project finishable and focused:

* Real payments, real IRCTC integration, real PNR formats.
* Real login, KYC or CAPTCHA. A user is identified by an `X-User-Id` header.
* Coach classes, quotas, berth choice, waitlists, cancellations, refunds, multi-passenger
  bookings. One booking = one passenger = one seat (the lowest-numbered free one).
* Database replication, Redis clustering, cloud or multi-node clusters.
* Autoscaling on custom metrics (queue length). The HPA uses CPU only.
* Vault Agent sidecars. Secrets reach pods as Kubernetes Secrets written by Ansible.
* Elasticsearch security inside the cluster.
* A continuously running "release guard". Rollback only happens in the post-deploy check.

---

## 2. The project in two journeys

The easiest way to understand the project is to follow two things through it: one person
booking a ticket, and one code change going to production.

### 2.1 Journey 1: a person books a ticket

1. The browser opens `http://localhost:8088`. The kind cluster's **Ingress** passes the request
   to **web** (nginx), which serves the static page.
2. The page lists trains (`GET /api/booking/v1/trains`; nginx forwards `/api/booking/*` to
   **booking-api**).
3. The user clicks *Join queue*. `POST /api/queue/v1/queue/{train}/join` goes to
   **queue-service**, which adds the user to a Redis sorted set (the waiting room) and answers
   `WAITING, position N`.
4. The page polls `.../status` every 1–3 seconds. Once booking opens, a single *leader*
   queue-service pod admits users from the front of the queue at `ADMIT_RATE_PER_SEC`
   (200/s on the cluster). An admitted user gets an **admission token**: a signed JWT.
5. The user fills in the passenger form. Meanwhile the page records behaviour: how long the
   form took, mouse moves, key presses, paste use.
6. `POST /api/booking/v1/bookings` carries the token, an `Idempotency-Key` and the behaviour
   data. **booking-api**:
   1. checks the token's signature, expiry, user and train;
   2. checks the train is open;
   3. records the idempotency key (or replays an earlier answer for the same key);
   4. asks **bot-detector** for a score (100 ms timeout; if it is slow or down, the booking
      goes ahead: *fail open*);
   5. holds the lowest free seat with one atomic SQL statement;
   6. charges **payment-mock** with key `booking:{id}` (retried up to 3 times with the same
      key);
   7. confirms the booking and returns `201 CONFIRMED, seat 17`.
7. Every service writes JSON logs. **Filebeat** ships them to **Logstash** → **Elasticsearch**,
   and **Kibana** shows bookings per second, seats left, queue length, bots blocked, pods
   running and errors.

### 2.2 Journey 2: a code change goes to production

1. You `git push origin main`.
2. GitHub sends a webhook to a public **ngrok** address, which forwards it to **Jenkins** on
   your machine.
3. Jenkins runs the `Jenkinsfile`. Every stage calls one script in `scripts/ci/`:
   lint, type check, infra lint, secret scan → unit tests with coverage gates → train the bot
   model and run its quality gate → build images → integration tests → E2E tests and the
   5,000-request concurrency gate → Trivy image scan → multi-arch push to **Docker Hub**.
4. **Deploy**: Ansible reads secrets from **Vault**, runs database migrations as a Kubernetes
   Job, then rolls every service over to the new image one pod at a time. A probe hits the
   app every 100 ms throughout; a single failed request fails the stage.
5. **Verify**: a Job inside the cluster books real seats, runs a 300-booking burst, checks the
   booking invariants and the error rate in Elasticsearch, and checks the bot model version.
6. If verification passes: the release is recorded, and the new bot model is promoted to
   `:champion`. If it fails: Jenkins **rolls back automatically** to the previous release.
7. Refresh the browser: the footer shows the new `Release <sha>`.

---

## 3. Glossary

| Term | Meaning here |
|---|---|
| **Tatkal window** | The moment booking opens (10:00 / 11:00 IST in `surge.yml`) and the rush after it |
| **Waiting room / queue** | The Redis sorted set `q:{train}` that orders users by arrival time |
| **Admission** | Being let out of the waiting room; you receive an admission token |
| **Admission token** | A short-lived JWT (HS256) signed by queue-service, checked by booking-api |
| **Hold** | A seat marked `HELD` for one booking while payment runs; expires after 300 s |
| **Idempotency key** | A client-chosen ID that makes retries safe: the same key always gives the same answer |
| **Fail open** | If the bot check is unavailable, let the booking through rather than block everyone |
| **Champion / challenger** | The approved bot model in service / the newly trained model of this build |
| **Quality gate** | Pass/fail thresholds a model (or a build) must meet before release |
| **Concurrency gate** | The CI test that fires 5,000 simultaneous bookings at 100 seats |
| **UNSTABLE** | A Jenkins result between success and failure; used when only the model gate failed |
| **Release record** | ConfigMap `tatkalguard-release`: current and previous app and model versions |
| **Pre-scaling** | Raising the minimum pod count shortly before a Tatkal window opens |
| **HPA** | Kubernetes HorizontalPodAutoscaler: adds or removes pods based on CPU |
| **PDB** | PodDisruptionBudget: keeps at least one pod running during voluntary disruptions |
| **Zero downtime / live patching** | Updating the app while it serves traffic, with no failed requests |
| **kind** | "Kubernetes in Docker": each cluster node is a Docker container |
| **AppRole** | A Vault login method for machines (role ID + secret ID) |
| **JCasC** | Jenkins Configuration as Code: Jenkins is set up from a YAML file, not by clicking |
| **Job DSL** | Groovy that defines Jenkins jobs in code (`jobs.groovy`) |
| **Multi-arch image** | One image tag that holds both `linux/amd64` (Windows PC) and `linux/arm64` (Apple Silicon Mac) builds |
| **Leader** | The single pod (out of many replicas) that runs a background loop, chosen with a lock |
| **Invariants** | Facts that must always hold: no seat oversold, no seat in two active bookings, and so on |
| **SHA** | The short git commit ID; every image and release is tagged with it |

---

# Part B: how it works

## 4. Runtime architecture

### 4.1 Components

| Component | Port | What it does | Talks to |
|---|---|---|---|
| `web` (nginx) | 8080 | Serves the static UI and `/version.json`; proxies `/api/queue/` → queue-service and `/api/booking/` → booking-api | queue-service, booking-api |
| `queue-service` | 8001 | Waiting room: join, position, admission at a fixed rate after opening, signed admission tokens, per-IP join rate limit, `queue_snapshot` log every 2 s | Redis, booking-api (train schedule, cached 30 s) |
| `booking-api` | 8000 | Trains, seat holds, idempotency, bot check, payment, confirm/release, hold sweeper, `inventory_snapshot` logs, admin and invariants endpoints | PostgreSQL, bot-detector, payment-mock |
| `bot-detector` | 8002 | Turns request behaviour plus Redis rate counters into features and scores them with the model in `MODEL_DIR` | Redis |
| `payment-mock` | 8003 | Fake payment with configurable latency and failure rate; idempotent per key | Redis |
| PostgreSQL 16 | 5432 | System of record: trains, seats, bookings, idempotency keys | — |
| Redis 7 | 6379 | Waiting room, admissions, rate counters, payment records, leader locks | — |
| CronJobs `prescale-up/down-*` | — | Raise/lower HPA minimums around each Tatkal window | Kubernetes API |
| HPAs | — | CPU autoscaling of all five services | metrics-server |
| Filebeat → Logstash → Elasticsearch → Kibana | 9200, 5601 | Log shipping, parsing, storage, dashboard | every pod's stdout |
| Locust simulator | — | Human, naive-bot and stealth-bot traffic | web |
| Jenkins | 8090 (host) | CI/CD | GitHub, Docker, Vault, Kubernetes |
| Vault | 8200 (host loopback only) | Secrets | — |
| ngrok (`tg-ngrok`) | — | Public HTTPS address for the GitHub webhook | Jenkins |

### 4.2 Diagram

```mermaid
flowchart LR
  U["Browser"] --> ING
  L["Locust simulator"] --> ING
  subgraph K8S["kind cluster, namespace tatkalguard"]
    ING["Ingress localhost:8088"] --> WEB["web (nginx)"]
    WEB -->|/api/queue| Q["queue-service"]
    WEB -->|/api/booking| B["booking-api"]
    Q --> R[("Redis")]
    Q -->|train schedule| B
    B -->|score, 100 ms, fail-open| BD["bot-detector"]
    BD --> R
    B -->|charge, Idempotency-Key| P["payment-mock"]
    P --> R
    B --> PG[("PostgreSQL")]
    CJ["prescale CronJobs"] -->|minReplicas| HPA["HPAs"]
  end
  subgraph OBS["namespace observability"]
    FB["Filebeat"] --> LS["Logstash"] --> ES[("Elasticsearch")] --> KB["Kibana /kibana/"]
  end
  K8S -. JSON logs .-> FB
```

### 4.3 Where things run

| Place | What runs there |
|---|---|
| kind cluster `tatkalguard` (3 Docker containers: 1 control-plane, 2 workers) | namespace `tatkalguard`: the 5 services, Postgres, Redis, CronJobs, ops Jobs; namespace `observability`: ELK; plus ingress-nginx and metrics-server |
| Docker network `tg-infra` | `tg-jenkins`, `tg-vault`, `tg-ngrok` |
| Docker network `kind` | the kind nodes; `tg-jenkins` is also attached here so it can reach the cluster |
| Docker Compose projects | dev stack (`tatkalguard-dev`) and CI test stacks (`tg-ci-int`, `tg-ci-e2e`, `tg-ci-sim`, `tg-ci-elk`) |
| Docker Hub `docker.io/subhashh2005/` | the released images and the model registry (`tatkalguard-bot-model:champion`) |
| `~/.tatkalguard/` on the host | every local secret: Vault init file, AppRole files, Jenkins admin password, ngrok token |

---

## 5. The booking flow, step by step

This is `BookingService.book()` in
`services/booking-api/src/booking_api/domain/service.py`, which follows plan §4.3 exactly.

| Step | What happens | Failure answer |
|---|---|---|
| 0 | (Demo only) `CHAOS_ERROR_RATE` > 0 makes that share of requests fail with 500 **before** any side effect | 500 `INTERNAL` |
| 1 | Verify the admission JWT: issuer, expiry (5 s leeway), `sub` = `X-User-Id`, `train_id` = body's train | 401 `ADMISSION_INVALID` |
| 2 | The train must exist and be open (`now >= tatkal_opens_at`) | 404 `TRAIN_NOT_FOUND`, 425 `BOOKING_NOT_OPEN` |
| 3 | `idempotency.begin(user, key, hash(body))` | replay the stored answer; 409 `REQUEST_IN_PROGRESS` (+`Retry-After: 1`); 422 `IDEMPOTENCY_KEY_REUSED` |
| 4 | Bot check unless `BOT_CHECK_MODE=off`. No answer → log `bot_check_unavailable`, continue. `is_bot` and mode `enforce` → block. Mode `shadow` → log only | 403 `BOT_SUSPECTED` (stored, so retries get the same answer) |
| 5 | Hold the lowest free seat (one SQL statement). No seat → if some seats are still on hold: 409 `SEATS_EXHAUSTED` (retryable), else 409 `SOLD_OUT` | 409 |
| 6 | Log `booking_held`. Charge payment with key `booking:{booking_id}`; up to 3 attempts on timeout/5xx, always the same key | — |
| 7a | Payment `SUCCEEDED` → confirm (seat `BOOKED`, booking `CONFIRMED`), log `booking_confirmed` | 201 |
| 7b | Payment `FAILED` → booking `FAILED`, seat released | 402 `PAYMENT_FAILED` |
| 7c | Payment unreachable after retries → booking stays `PENDING_PAYMENT`; the sweeper settles it later | 503 `PAYMENT_PENDING` (retryable) |
| 8 | Any unexpected exception → delete the `IN_PROGRESS` idempotency row, re-raise | 500 `INTERNAL` |

Every answer from step 4 on is stored against the idempotency key, so a retried request gets
exactly the same answer and never a second booking.

**Background workers in booking-api** (run only on the leader, chosen by a Postgres advisory
lock):

* **Hold sweeper** (every 5 s): finds holds past `held_until`, asks payment-mock whether
  `booking:{id}` was actually paid, then confirms (`payment_reconciled`) or releases the seat
  (`hold_expired`).
* **Inventory reporter** (every 2 s): logs `inventory_snapshot` (total, available, held, booked)
  for each open train. This feeds the "Seats left" Kibana panel.

**queue-service background workers** (leader chosen by a Redis lock):

* **Admitter** (every 200 ms): for each open train, admits `floor(rate × elapsed + carry)` users.
  The fractional *carry* and the last tick time live in Redis, so a new leader carries on
  smoothly. Elapsed time is capped at 1 s, so a leadership gap never releases a burst.
* **Queue reporter** (every 2 s): logs `queue_snapshot` (queue length, admitted total).

---

## 6. Data: PostgreSQL tables and Redis keys

### 6.1 PostgreSQL (Alembic migration `0001_initial`)

| Table | Key columns | Important rules |
|---|---|---|
| `trains` | `id`, `name`, `journey_date`, `tatkal_opens_at`, `fare_paise`, `total_seats` | 1–5,000 seats; fare > 0 |
| `seats` | PK `(train_id, seat_no)`, `status` AVAILABLE/HELD/BOOKED, `booking_id`, `held_until` | CHECK: AVAILABLE ⇔ no booking; HELD ⇔ `held_until` set. Partial index on AVAILABLE seats |
| `bookings` | `id` (UUID), `train_id`, `seat_no`, `user_id`, passenger name/age, `status` PENDING_PAYMENT/CONFIRMED/FAILED/EXPIRED, `idempotency_key`, `payment_id` | UNIQUE `(user_id, idempotency_key)`; **partial UNIQUE index `(train_id, seat_no)` where status is PENDING_PAYMENT or CONFIRMED**: the database itself refuses a second active booking for a seat |
| `idempotency_keys` | PK `(user_id, key)`, `request_hash`, `state` IN_PROGRESS/COMPLETED, stored `response_code`/`response_body`, `locked_until` | An IN_PROGRESS row older than `locked_until` (30 s) can be taken over (crash recovery) |

**The reserve statement** (the heart of the project, in `pg_store.py`): a single statement with
three parts. `picked` selects the lowest AVAILABLE seat `FOR UPDATE SKIP LOCKED LIMIT 1`;
`held` flips it to HELD; the final `INSERT` creates the PENDING_PAYMENT booking. Because it is
one statement in one transaction, a seat can never be half-held, and `SKIP LOCKED` lets 5,000
concurrent requests each grab a *different* seat instead of queueing on the same row.

**Confirm** and **fail-and-release** are conditional UPDATEs (`WHERE status IN (...)`), so
running them twice is harmless.

**Invariants** (per train, served by `GET /v1/admin/invariants`): no oversell
(`booked + held <= total`), zero duplicate active bookings per seat, zero orphan holds (HELD
seat with no pending booking), zero confirmed bookings whose seat is not BOOKED.

Postgres runs with `max_connections=300`.

### 6.2 Redis keys

| Key | Type | Owner | Purpose |
|---|---|---|---|
| `q:{train}` | sorted set, member = user, score = µs | queue | the waiting room |
| `q_last:{train}` | string | queue | last score handed out (keeps scores strictly increasing) |
| `adm:{train}:{user}` | string `jti\|issued_ms`, TTL 300 s | queue | admission record |
| `adm_total:{train}` | int | queue | admitted counter |
| `admit_carry:{train}` | hash | queue | fractional admission carry-over |
| `rl:join:{ip}:{window}` | int, TTL | queue | per-IP join rate limit (20 per 10 s) |
| `lock:{name}` | string, TTL | all | leader locks |
| `bd:ip:{ip}`, `bd:ipu:{ip}`, `bd:user:{user}` | sorted sets | bot-detector | sliding-window request rates per IP, distinct users per IP, requests per user |
| `pay:{key}` | JSON, TTL 24 h | payment-mock | payment record (`SET NX`) |

Each service uses its own Redis database number on Kubernetes: queue 0, payment 1, bot 2.

The two Lua scripts in `services/queue-service/src/queue_service/adapters/lua/`:

* `join.lua`: if already admitted, say so; else add the user with score = Redis server `TIME`
  in microseconds, forced strictly increasing. The order in which joins execute inside Redis
  **is** the queue order, and the returned position is final.
* `admit.lua`: atomically `ZPOPMIN` N users, write an admission record for each, increment
  the counter.

---

## 7. APIs, error codes and configuration

### 7.1 Public paths (through the gateway)

| Path | Service | Purpose |
|---|---|---|
| `GET /api/booking/v1/trains`, `/v1/trains/{id}` | booking-api | train list with seats left |
| `POST /api/booking/v1/bookings` | booking-api | book (needs `Authorization: Bearer <token>`, `Idempotency-Key`, `X-User-Id`) |
| `GET /api/booking/v1/bookings/{id}` | booking-api | a booking (owner only) |
| `POST /api/booking/v1/admin/trains` | booking-api | create a train (`X-Admin-Key`) |
| `GET /api/booking/v1/admin/invariants` | booking-api | invariant report (`X-Admin-Key`) |
| `POST /api/booking/v1/admin/trains/{id}/reset` | booking-api | test-only reset (`ALLOW_ADMIN_RESET=true`) |
| `POST /api/queue/v1/queue/{train}/join` | queue-service | join the waiting room |
| `GET /api/queue/v1/queue/{train}/status` | queue-service | WAITING / ADMITTED / NOT_IN_QUEUE |
| `GET /api/queue/v1/queue/{train}/stats` | queue-service | queue length, admitted total, rate |
| `GET /version.json` | web | `{git_sha, release_banner}` for the footer (`Cache-Control: no-store`) |
| `GET /healthz` | web | nginx health |

Internal only: bot-detector `POST /v1/score`, `GET /v1/model`; payment-mock
`POST /v1/payments`, `GET /v1/payments/{key}`. Every Python service also has
`/health/live`, `/health/ready` and `/version`. booking-api serves its OpenAPI docs at `/docs`.

### 7.2 Error envelope

Every non-2xx answer looks like this:

```json
{"error": {"code": "SOLD_OUT", "message": "No seats remain on train T-1", "retryable": false, "request_id": "..."}}
```

| Code | HTTP | Retryable |
|---|---|---|
| `VALIDATION_ERROR` | 400 | no |
| `ADMISSION_INVALID` | 401 | no |
| `PAYMENT_FAILED` | 402 | no |
| `BOT_SUSPECTED`, `ADMIN_UNAUTHORIZED` | 403 | no |
| `TRAIN_NOT_FOUND`, `BOOKING_NOT_FOUND`, `NOT_FOUND` | 404 | no |
| `SOLD_OUT`, `TRAIN_EXISTS` | 409 | no |
| `SEATS_EXHAUSTED`, `REQUEST_IN_PROGRESS` | 409 | yes |
| `IDEMPOTENCY_KEY_REUSED` | 422 | no |
| `BOOKING_NOT_OPEN`, `QUEUE_NOT_OPEN` | 425 | yes |
| `RATE_LIMITED` | 429 | yes |
| `INTERNAL` | 500 | yes |
| `PAYMENT_PENDING`, `DEPENDENCY_UNAVAILABLE` | 503 | yes |

### 7.3 Configuration (environment variables)

Common to every service: `SERVICE_NAME`, `VERSION` (git SHA, baked into the image),
`POD_NAME`, `LOG_LEVEL`, `RUN_BACKGROUND`, `UVICORN_WORKERS` (2), `LOG_FILE`.

| Service | Main settings (default) |
|---|---|
| booking-api | `DATABASE_URL`, `BOT_DETECTOR_URL`, `PAYMENT_URL`, `ADMISSION_SIGNING_KEY`, `ADMIN_API_KEY`, `BOT_CHECK_MODE` (enforce), `BOT_CHECK_TIMEOUT_MS` (100), `HOLD_TTL_S` (300), `PAYMENT_MAX_ATTEMPTS` (3), `PAYMENT_TIMEOUT_MS` (2000), `DB_POOL_SIZE` (20; **8 on Kubernetes**), `DB_MAX_OVERFLOW` (10; **4 on Kubernetes**), `CHAOS_ERROR_RATE` (0), test switches `ALLOW_ADMIN_RESET`, `TRUST_SIM_CLIENT_IP`, `SIM_LABEL_LOGGING`, `FORWARD_MOCK_HEADERS` |
| queue-service | `REDIS_URL`, `BOOKING_API_URL`, `ADMISSION_SIGNING_KEY`, `ADMISSION_TTL_S` (300), `ADMIT_RATE_PER_SEC` (50; **200 on Kubernetes and in E2E**), `QUEUE_PREOPEN_MINUTES` (15), `JOIN_RATE_LIMIT_PER_IP` (20), `TRUST_SIM_CLIENT_IP` |
| bot-detector | `REDIS_URL`, `MODEL_DIR` (`/app/model`) |
| payment-mock | `REDIS_URL`, `PAYMENT_LATENCY_MS` (50), `PAYMENT_FAILURE_RATE` (0), `PAYMENT_SEED`, `MOCK_ALLOW_FORCED_OUTCOME` |
| web | `QUEUE_UPSTREAM`, `BOOKING_UPSTREAM`; build args `GIT_SHA`, `RELEASE_BANNER` |

On Kubernetes these come from `deploy/ansible/inventory/group_vars/all/services.yml`; secrets
come from Kubernetes Secrets (`tatkalguard-db`, `tatkalguard-redis`, `tatkalguard-app`) and the
connection strings are assembled inside the pod (`$(POSTGRES_PASSWORD)` substitution), so no
secret value is ever written into a manifest.

---

## 8. The bot detector and the ML pipeline

### 8.1 Features

The shared library `libs/botfeatures` turns a request into 12 numbers. The **same code** is used
for training and serving, so the model never sees features computed differently in production
(*training/serving skew*).

| Feature | Meaning |
|---|---|
| `log_form_fill_ms` | log of the time spent filling in the form |
| `log_page_dwell_ms` | log of the time on the page |
| `mouse_moves`, `key_presses` | counts from the browser |
| `paste_used` | 1 if the form was pasted into |
| `ua_headless` | 1 if the User-Agent matches headless/curl/python-requests/httpx/aiohttp/go-http-client |
| `ua_missing` | 1 if there is no User-Agent |
| `log_admission_age_ms` | log of the time between admission and submitting the booking |
| `ip_req_10s`, `ip_req_60s` | requests from this IP in the last 10 s / 60 s |
| `ip_distinct_users_60s` | different user IDs seen from this IP in 60 s |
| `user_req_60s` | requests from this user in 60 s |

Missing behaviour data maps to the bot-like extreme (0 ms, 0 moves): a client that sends no
signal looks like a script.

### 8.2 Synthetic training data

There is no real user data, so `libs/behavior/src/tatkal_behavior/profiles.py` defines three
statistical profiles. The same profiles drive the Locust simulator, so the simulated traffic
and the training data agree.

| Signal | Human | Naive bot | Stealth bot |
|---|---|---|---|
| Form fill | median 25 s | 50–400 ms | median 3 s |
| Mouse moves | ~120 | 0 | ~15 |
| User-Agent | browser | 70 % headless/library | browser |
| **Admission → submit** | **median 30 s** | **20–500 ms** | **median 4 s** |
| Requests per IP per minute | ~4 | 60–300 | 15–60 |
| Distinct users per IP | 1–2 | 5–50 | 3–15 |

Stealth bots overlap humans on purpose, so that the quality gate means something.

### 8.3 Training and the quality gate

`ml/src/tatkal_ml/pipeline.py`, run by `scripts/ci/ml.sh` on every build:

1. **Generate** 20,000 humans and 6,000 bots (40 % stealth), seed 42 (`ml/gates.yaml`).
   `--label-noise` flips that share of labels (used to demonstrate a failing gate).
2. **Split** 60/20/20 train/validation/test, stratified and seeded.
3. **Train** `StandardScaler` + `LogisticRegression`.
4. **Pick the threshold** on validation data: the smallest threshold at which at most 1 % of
   humans are flagged (`threshold_target_fpr: 0.01`), leaving headroom under the gate's 2 %.
5. **Evaluate on the test split only** and check the gate:

| Gate | Threshold |
|---|---|
| Human false-positive rate | ≤ 2 % |
| Bot recall | ≥ 90 % |
| Stealth-bot recall | ≥ 75 % |
| ROC-AUC | ≥ 0.95 |

6. Write `model.joblib`, `metadata.json`, `metrics.json`, `gate.json`. Exit **0** (passed),
   **2** (gate failed) or **1** (error).

Achieved on the real profiles (OQ3): human FPR 0.008, bot and stealth recall 1.00, AUC 1.00.
The data is almost perfectly separable, so the gate only fails when labels are corrupted
(`ML_LABEL_NOISE=0.35` → recall 0.02, exit 2). The chosen threshold is very low (about 0.002),
because real humans score near zero.

### 8.4 Serving

* The model is **not** inside the bot-detector image. It ships as its own tiny image
  `tatkalguard-bot-model:<sha>` (busybox + the three files, label
  `tatkalguard.model_version=<sha>`). On Kubernetes an **initContainer** copies it into an
  `emptyDir` at `/app/model`; in Compose a one-shot `model-init` service copies it into the
  named volume `tg-model`.
* At start-up bot-detector loads it and checks the feature names match `FEATURE_NAMES`. Until a
  valid model is loaded, `/health/ready` returns 503 and loading is retried every 5 s.
* The scikit-learn pipeline is unpacked into plain numpy arrays, so a prediction is one dot
  product (microseconds). The **reasons** returned are the top three features pushing towards
  "bot" (`coefficient × standardised value`), e.g. `["ua_headless", "ip_req_60s"]`.
* `GET /v1/model` returns the metadata; verification uses it to check the right model is live.

### 8.5 Champion and challenger (MLOps)

| Situation | Model used for tests and deploy | Build result | After successful verification |
|---|---|---|---|
| Gate passes | this build's model (`:<sha>`), built and pushed | SUCCESS | `:champion` is pointed at `:<sha>`; `model_promoted` logged |
| Gate fails (exit 2), a champion exists | the champion's SHA (read from its image label by `model-resolve.sh`) | **UNSTABLE**: the app still ships | `model_rejected` logged with the failed checks; champion unchanged |
| Gate fails, no champion yet | — | FAILURE ("no approved model to fall back to") | — |
| Pipeline error (exit 1) | — | FAILURE | — |

Docker Hub acts as the model registry. Deploys always use a concrete SHA, never the moving
`:champion` tag, and the model SHA is recorded per release, so a rollback restores the exact
(app, model) pair that ran before.

---

## 9. Logging, metrics and the Kibana dashboard

### 9.1 One log line = one JSON object

`libs/common/src/tatkal_common/logging.py` configures `structlog` to print JSON to stdout.
Every line has `@timestamp`, `service`, `version` (git SHA), `pod`, `level` and `event`, plus
fields such as `train_id`, `status_code`, `latency_ms`, `seats_available`, `queue_length`,
`bot_probability`, `reasons`, `model_version`.

A redaction step removes `authorization`, `admission_token`, `password` and `secret*` keys;
passenger names are never logged and idempotency keys only by their first 8 characters.

The event names form a closed list (`LogEvent` in `libs/contracts`): `http_request`,
`heartbeat`, `queue_joined`, `queue_admitted`, `queue_rate_limited`, `queue_snapshot`,
`booking_held`, `booking_confirmed`, `booking_sold_out`, `booking_failed`, `booking_rejected`,
`idempotent_replay`, `hold_expired`, `payment_reconciled`, `payment_processed`, `bot_scored`,
`bot_blocked`, `bot_check_unavailable`, `model_loaded`, `inventory_snapshot`,
`prescale_applied`, `release_deployed`, `release_verified`, `release_verification_failed`,
`rollback_triggered`, `model_promoted`, `model_rejected`.

### 9.2 The pipeline

* **Kubernetes:** a Filebeat DaemonSet reads container logs from `/var/log/containers` on each
  kind node, keeps only the `tatkalguard` namespace, decodes the JSON and adds pod metadata.
* **Compose:** services also write their log to a shared named volume (`tg-logs`), which
  Filebeat reads. (Reading Docker's own log files from a container is unreliable on Docker
  Desktop.)
* **Logstash** drops anything without a `service` field, parses `@timestamp`, removes Beats
  noise, and writes to the daily index `tatkalguard-logs-YYYY.MM.dd`.
* **Elasticsearch** runs as a single node with a 1 GiB heap, security off and memory-mapping
  off (so the kind nodes need no `vm.max_map_count` change).
* **Kibana** is served at `http://localhost:8088/kibana/` on the cluster, `:5601` on Compose.

### 9.3 Logs are the metrics

There is no Prometheus. Services log periodic snapshots (`inventory_snapshot`,
`queue_snapshot`, `heartbeat`) and Kibana aggregates them. The dashboard
**"TatkalGuard — Surge Control"** has nine panels:

| Panel | Source |
|---|---|
| Bookings per second | count of `booking_confirmed` per second |
| Seats left | max `seats_available` per train from `inventory_snapshot` |
| Queue length | max `queue_length` per train from `queue_snapshot` |
| Bots blocked | count of `bot_blocked`, split by `reasons` |
| Detector accuracy (simulation) | `bot_scored` with `sim_actor`, actor × verdict |
| Pod scaling | unique count of `pod` per service in `heartbeat` |
| Error rate | `http_request` with status ≥ 500 vs all |
| p95 latency | 95th percentile of `latency_ms` |
| Releases, rollbacks & models | table of `release_deployed`, `rollback_triggered`, `prescale_applied`, `model_promoted`, `model_rejected`, `model_loaded` |

The dashboard is generated by `observability/kibana/build_saved_objects.py` into
`saved_objects.ndjson` (committed), and `check_dashboard_data.py` proves every panel's query
returns data.

---

## 10. The CI/CD pipeline, stage by stage

Defined in the `Jenkinsfile`. Options: 60-minute timeout, timestamps, no concurrent builds,
keep 20 builds. Parameter `ML_LABEL_NOISE` (default `0`).

```mermaid
flowchart TD
  GH["git push main"] -->|webhook via ngrok| J["Jenkins"]
  J --> S1["Setup"] --> S2["Static analysis (parallel)"] --> S3["Unit tests"] --> S4["ML train & gate"]
  S4 -->|pass| S5["Build images"]
  S4 -->|gate failed: UNSTABLE, use champion| S5
  S5 --> S6["Integration"] --> S7["E2E + Concurrency gate"] --> S8["Image scan"] --> S9["Push (multi-arch)"]
  S9 --> S10["Deploy + zero-downtime probe"] --> S11["Verify release"]
  S11 -->|pass| OK["release-done: release_deployed, promote or reject model"]
  S11 -->|fail| RB["rollback.sh"]
  S10 -->|fail| RB
```

| # | Stage | Script | What it checks / does | Fails the build when |
|---|---|---|---|---|
| 1 | Setup | `scripts/ci/setup.sh` | sets `GIT_SHA`, `MODEL_STATUS=candidate`; `uv sync --frozen --all-packages`; installs Ansible collections | install fails |
| 2a | Lint | `scripts/ci/lint.sh` | `ruff check` + `ruff format --check` | any lint/format issue |
| 2b | Type check | `scripts/ci/typecheck.sh` | `mypy --strict` over every package | any type error |
| 2c | Infra lint | `scripts/ci/infra-lint.sh` | hadolint (Dockerfiles), yamllint, ansible-lint (production profile), `ansible-playbook --syntax-check`, shellcheck, `pytest -m infra` (kubeconform, policies, portability, docs) | any finding |
| 2d | Secret scan | `scripts/ci/secrets-scan.sh` | gitleaks over the **whole git history** | a secret is found |
| 3 | Unit tests | `scripts/ci/unit.sh` | each package's unit tests; coverage ≥ 85 % overall and ≥ 95 % (lines + branches) for domain modules, `libs/botfeatures` and the ML gate | a test fails or coverage drops |
| 4 | ML train & gate | `scripts/ci/ml.sh`, `scripts/ci/model-resolve.sh` | trains the model and runs the gate | exit 1, or gate fails with no champion. Gate failure with a champion → **UNSTABLE**, pipeline continues |
| 5 | Build images | `scripts/ci/build.sh` | builds 7 app images (+ model image if candidate) for the native architecture, tagged with the SHA; removes superseded local images | a build fails |
| 6 | Integration | `scripts/ci/integration.sh` | real Postgres + Redis in Compose project `tg-ci-int` | a test fails |
| 7 | E2E + Concurrency gate | `scripts/ci/e2e.sh`, `scripts/ci/concurrency-gate.sh` | full stack in `tg-ci-e2e`: user flow, bot block, idempotent retry, payment failure, gateway; then 5,000 requests on 100 seats | any E2E failure; gate ≠ 100 / 4,900 / 0 |
| 8 | Image scan | `scripts/ci/trivy.sh` | Trivy on every image: CRITICAL, fixable only | any fixable CRITICAL CVE |
| 9 | Push (main) | `scripts/ci/push.sh` | Docker Hub login from Vault; `docker buildx` for `linux/amd64,linux/arm64` with a registry cache; tags `:<sha>` and `:latest` (model: `:<sha>` only); checks both platforms are in each manifest | push or platform check fails |
| 10 | Deploy (main) | `scripts/ci/deploy-zero-downtime.sh` → `deploy.sh` + `zero_downtime_probe.sh` | sets `DEPLOY_STARTED=true`; Ansible deploy while probing the app every 100 ms | deploy fails, or **any** non-2xx answer during the rollout |
| 11 | Verify release (main) | `scripts/ci/verify.sh` | in-cluster verification Job (section 12) | verification fails |
| post always | | `scripts/ci/cleanup.sh` | publish JUnit and coverage, archive `reports/**` and `ml/artifacts/*.json`, tear down every CI Compose stack | — |
| post failure | | `scripts/ci/rollback.sh` | only if `DEPLOY_STARTED=true` | — |
| post success / unstable | | `scripts/ci/release-done.sh` | only if verification passed: log `release_deployed`, then `promote-model.sh` | — |

Jenkins checks out `main` (`*/main`) from the repository URL captured when `infra-up.sh` ran.
The pipeline runs inside the `tg-jenkins` container and uses the **host's** Docker through the
mounted socket; to reach the Compose stacks it starts, it attaches itself to each stack's
network (*container mode*, see `scripts/ci/lib/compose.sh`).

Timing: build #2 (the first full run, no registry cache) took 29 minutes. With a warm cache, a
push-to-deployed release takes about 13 minutes; the emulated arm64 build is the slowest part.

---

## 11. Kubernetes deployment with Ansible

### 11.1 The cluster

`deploy/kind/cluster.yaml` defines cluster `tatkalguard`: one control-plane node labelled
`ingress-ready=true` with port 80 mapped to `127.0.0.1:8088`, and two workers. The API server
listens on `127.0.0.1:16443`. The node image (`kindest/node:v1.37.0`) is pinned in
`deploy/versions.env`. `make cluster-up` creates it (idempotent) and, if Jenkins is running,
connects Jenkins to the `kind` network and installs an *internal* kubeconfig
(`https://tatkalguard-control-plane:6443`) inside it.

### 11.2 Playbooks

| Playbook | When | What |
|---|---|---|
| `bootstrap.yml` | first deploy on an empty cluster (automatic), or `TG_BOOTSTRAP=1` | add-ons, namespaces, Secrets, Postgres, Redis, Ingress, then `observability.yml` (skip with `TG_OBSERVABILITY=0`) |
| `deploy.yml` | every release | refresh Secrets from Vault → migrations Job → roll out each service in order → prescale CronJobs → release record |
| `verify.yml` | after deploy | runs the verification Job and fails unless it passes |
| `rollback.yml` | when a deployed build fails | restore every service's previous pod template, swap the release record, log `rollback_triggered` |
| `event.yml` | release events | runs `tatkal_ops.events` as a Job so the event reaches ELK |
| `observability.yml` | from bootstrap | Elasticsearch, Logstash, Kibana, Filebeat, dashboards |

`scripts/ci/deploy.sh` decides about bootstrapping: `TG_BOOTSTRAP=auto` (default) bootstraps
only if namespace `tatkalguard` is missing; `1` always; `0` never. **A normal deploy never
re-applies Postgres, Redis or Ingress settings**; changing those needs `TG_BOOTSTRAP=1`.

With `REGISTRY=local`, `deploy.sh` loads the locally built images into the kind worker nodes
first (no registry needed) and afterwards removes old images from the nodes, keeping only the
current and previous releases (rollback needs the previous one).

### 11.3 The 17 roles

| Role | Used by | What it does |
|---|---|---|
| `cluster_addons` | bootstrap | downloads the pinned ingress-nginx (kind provider) and metrics-server manifests, applies them, adds `--kubelet-insecure-tls` to metrics-server, pins the ingress controller to the `ingress-ready` node (OQ7), waits for both and for node metrics |
| `namespace` | bootstrap | namespaces `tatkalguard` and `observability` |
| `vault_secrets` | bootstrap, deploy | reads `secret/tatkalguard/{postgres,redis,app,dockerhub}` with the AppRole and writes Secrets `tatkalguard-db`, `tatkalguard-redis`, `tatkalguard-app` and the image pull secret `dockerhub-pull` (all `no_log`) |
| `postgres` | bootstrap | StatefulSet + PVC + Service; `max_connections=300`; probes with 5 s timeouts and 6 failures before restart; CPU limit 2, memory 1 Gi |
| `redis` | bootstrap | Deployment + Service, password from the Secret, no persistence |
| `ingress` | bootstrap | path-based Ingress: `/` → web, `/kibana` → Kibana |
| `db_migrate` | deploy | Job `migrate-<sha>` running `alembic upgrade head` with the new booking-api image; waits for Complete |
| `app_service` | deploy | **the generic role**: Deployment, Service, PDB, HPA for any one service (section 11.4) |
| `prescale` | deploy | ServiceAccount, least-privilege Role, targets ConfigMap, up/down CronJobs per window; deletes CronJobs of windows removed from `surge.yml` |
| `release_record` | deploy, rollback | updates ConfigMap `tatkalguard-release`; shifts the (app, model) pair to *previous* only when it changes |
| `ops_job` | verify, event | generic: run one `tatkal_ops` command as a Job from the ops image, wait, show its log, fail on error |
| `rollback_service` | rollback | restores one Deployment's pod template from its ReplicaSet history (section 12.2) |
| `elasticsearch` | observability | single-node StatefulSet, 10 Gi PVC, index template loaded by a Job |
| `logstash` | observability | Deployment + pipeline ConfigMap |
| `kibana` | observability | Deployment + Service with base path `/kibana` |
| `filebeat` | observability | DaemonSet with read-only RBAC, autodiscover limited to the app namespace |
| `kibana_dashboards` | observability | Job that waits for Kibana and imports `saved_objects.ndjson` |

### 11.4 What every app Deployment looks like (`app_service`)

* **Rolling update:** `maxSurge: 1`, `maxUnavailable: 0`: a new pod must be ready before an old
  one is removed.
* **Readiness probe** on `/health/ready` every 5 s (checks real dependencies such as the
  database or the model); **liveness** on `/health/live` every 10 s, restart after 6 failures.
* **Graceful stop:** `preStop: sleep 5` (lets the Service stop sending traffic first),
  `terminationGracePeriodSeconds: 30`, uvicorn `--timeout-graceful-shutdown 20`.
* **Security:** non-root (uid 10001; web 101), `seccompProfile: RuntimeDefault`, no privilege
  escalation, all Linux capabilities dropped, **read-only root filesystem** for every service,
  a writable `/tmp` emptyDir (web also gets `/etc/nginx/conf.d` and `/var/cache/nginx`, where
  nginx writes its rendered config and cache; option `writable_dirs` in `services.yml`).
* **Resources and HPA** from `services.yml`; **PDB** `minAvailable: 1` when replicas > 1.
* **Labels** `tatkalguard/version=<sha>` (and `tatkalguard/model=<sha>` on bot-detector) on the
  pod template. These labels are what rollback searches for.
* **Model init:** bot-detector gets the `model-init` initContainer. Changing only the model tag
  changes the pod template, so it also triggers a rolling update.
* **Keeps live scaling:** before applying, the role reads the live replica count and the live
  HPA minimum, so a deploy during a Tatkal window does not undo the pre-scaling.
* **Order:** payment-mock → bot-detector → booking-api → queue-service → web. Dependencies roll
  first, so a new caller never meets an old dependency that lacks something it needs.

| Service | Base replicas | HPA min / max | Surge min | CPU request / limit | Memory request / limit |
|---|---|---|---|---|---|
| booking-api | 2 | 2 / 10 | 6 | 200m / 1 | 256Mi / 512Mi |
| queue-service | 2 | 2 / 6 | 4 | 100m / 500m | 128Mi / 256Mi |
| bot-detector | 2 | 2 / 6 | 4 | 100m / 500m | 256Mi / 512Mi |
| payment-mock | 1 | 1 / 3 | 2 | 50m / 250m | 64Mi / 128Mi |
| web | 2 | 2 / 4 | 3 | 50m / 250m | 32Mi / 64Mi |

**Postgres connection budget** (`tests/infra/test_db_budget.py`): HPA max 10 pods × 2 uvicorn
workers × (pool 8 + overflow 4) = 240 connections, which must stay ≤ 300 − 30 headroom for
migrations and ops Jobs.

---

## 12. Release verification, rollback and model promotion

### 12.1 Verification (`tools/ops/src/tatkal_ops/verify_release.py`)

Runs inside the cluster as Job `verify-<sha>` (ops image). Steps:

| Step | Check |
|---|---|
| a | every Deployment fully rolled out on the new image |
| b | seed train `VERIFY-<sha>-<time>` with 50 seats, open now |
| c | smoke booking: join → admitted → wait like a human → book → CONFIRMED. Up to 3 users; one confirmation is enough (a human false positive must not fail a release, OQ8) |
| d | burst: 300 human-profile booking attempts at concurrency 50 |
| e | invariants OK for **all** trains; bot-detector's `GET /v1/model` reports the expected model SHA |
| f | wait 30 s for logs, then the 5xx share of this release's `http_request` events in Elasticsearch since the deploy started must be ≤ `MAX_ERROR_RATE` (2 %). Below 200 requests, the burst's own ratio is used |
| g | log `release_verified` or `release_verification_failed` with reasons; exit 0 / 1 |

### 12.2 Rollback

When a build fails after the Deploy stage started, Jenkins runs `scripts/ci/rollback.sh` →
`rollback.yml`:

1. Read `app_previous` / `model_previous` from ConfigMap `tatkalguard-release`. If there is no
   previous release, fail loudly.
2. For each service (dependencies first), find the ReplicaSet labelled with the previous
   version (highest revision) and **replace the Deployment's pod template with that one**.
   This restores image **and** configuration together, like `kubectl rollout undo`. Only if
   that history is gone does it re-render the previous image with today's settings.
3. Wait for each rollout, swap the release record, log `rollback_triggered` (with reason).

Why not simply redeploy the old image? Because the bad release is often a **configuration**
change. Live testing showed that redeploying the old image with the current settings kept
`CHAOS_ERROR_RATE: 0.3` and booking-api kept failing (OQ10).

### 12.3 The demos

* **Rollback:** `bash scripts/demo/break_release.sh` commits `CHAOS_ERROR_RATE: "0.3"` for
  booking-api. CI stays green (the Compose stacks don't read that setting), the deploy happens,
  verification sees the 5xx rate, and Jenkins rolls back. `--undo` reverts the commit.
* **Rejected model:** Jenkins → *Build with Parameters* → `ML_LABEL_NOISE=0.35`. The gate
  fails, the build is UNSTABLE, the app still ships with the champion model, `model_rejected`
  appears in Kibana. The next normal build promotes again.

---

## 13. Autoscaling and pre-scaling

* **HPA** (all five services): target 60 % average CPU; scale-down waits 300 s so pods are not
  removed in the middle of a rush.
* **Pre-scaling:** HPAs react only after CPU has risen, which is too late for a rush that peaks
  in seconds. So `surge.yml` declares the windows (10:00 AC, 11:00 non-AC, `Asia/Kolkata`,
  5 minutes lead, 30 minutes duration). The `prescale` role creates CronJobs:

| CronJob | Schedule (IST) | Effect |
|---|---|---|
| `prescale-up-tatkal-ac` | 09:55 | HPA minimums → surge minimums (booking-api 6, queue 4, bot 4, payment 2, web 3) |
| `prescale-down-tatkal-ac` | 10:30 | back to base minimums |
| `prescale-up-tatkal-non-ac` | 10:55 | up |
| `prescale-down-tatkal-non-ac` | 11:30 | down |

The CronJobs use Kubernetes' `timeZone` field, so the nodes' own time zone does not matter.
They run `tatkal_ops.prescale` from the ops image, which patches HPA `minReplicas` (and scales
the Deployment up immediately if it is below the new minimum). It never lowers a minimum below
the base value. Its RBAC role only allows `get`/`patch` on HPAs and `deployments/scale`.

The surge demo (`scripts/demo/surge.sh`) seeds a train, triggers prescale-up by hand, runs
Locust in the cluster with 1,000 users, then triggers prescale-down.

---

## 14. Secrets: Vault

* Vault runs as `tg-vault` (official image) with file storage on a named volume, no TLS on the
  private Docker network, and its API published only on `127.0.0.1:8200`.
* `infra/vault/bootstrap.sh` (run by `infra-up.sh`, idempotent):
  1. initialises Vault once (1 key share) and saves the init JSON to
     `~/.tatkalguard/vault-init.json` (mode 600);
  2. unseals it;
  3. enables KV v2 at `secret/` and AppRole auth;
  4. writes two **read-only** policies and AppRoles, `jenkins` and `ansible` (tokens live 30
     minutes, at most 2 hours);
  5. seeds random secrets, never overwriting existing ones;
  6. writes the AppRole credentials to `~/.tatkalguard/jenkins.env` and `ansible.env`.

| Vault path | Contents |
|---|---|
| `secret/tatkalguard/postgres` | `username`, `password`, `database` |
| `secret/tatkalguard/redis` | `password` |
| `secret/tatkalguard/app` | `admission_signing_key` (64 random bytes), `admin_api_key` |
| `secret/tatkalguard/dockerhub` | `username`, `token` |

* Jenkins stores only the AppRole role ID and secret ID as credentials. `vault-env.sh` logs in
  and gets a short-lived token; `push.sh` reads the Docker Hub token from Vault and pipes it to
  `docker login --password-stdin`.
* Ansible's `vault_secrets` role reads the secrets and writes Kubernetes Secrets.
* After any Docker restart, Vault is **sealed**: run `make infra-up` or
  `bash infra/vault/unseal.sh`.
* Compose stacks use non-secret development values from `deploy/compose/.env.example`.
* gitleaks runs in pre-commit and in CI over the full history.

---

## 15. Testing strategy

### 15.1 Test levels

| Level | Marker | Runs against | Count | Where |
|---|---|---|---|---|
| Unit | `unit` | nothing real: fakes, `fakeredis[lua]`, `respx`, `FixedClock` | 241 cases | `<package>/tests/unit/` |
| Integration | `integration` | real Postgres + Redis (Compose `docker-compose.test.yml`) | 24 tests | `<package>/tests/integration/` |
| Infra | `infra` | the repo files themselves | 79 cases | `tests/infra/` |
| E2E | `e2e` | full Compose stack through nginx | 6 tests | `tests/e2e/` |
| Concurrency gate | `concurrency` | full Compose stack, booking-api directly | 1 test | `tests/concurrency/` |
| Locust smoke | (script) | full Compose stack | — | `scripts/ci/locust-smoke.sh` |
| ELK smoke | (script) | stack + ELK | — | `scripts/ci/elk-smoke.sh` |
| Post-deploy verification | (Job) | the live cluster | — | `verify_release.py` |

`make check` = lint + type check + unit + infra (no Docker needed beyond kubeconform). It is
the gate for every milestone commit.

### 15.2 Coverage gates

* Unit suite: ≥ 85 % line coverage across all packages.
* Domain modules (`*/domain/*`), `libs/botfeatures` and `ml/.../gate.py`: ≥ 95 % **lines and
  branches**.
* PostgreSQL adapters (`*/adapters/pg_*`) are excluded from the unit gate (only a real
  database can exercise them); the integration stage reports their coverage instead.

### 15.3 Architecture tests

`tests/unit/test_architecture.py` in booking-api and queue-service parse every import with
`ast` and fail if `domain/` imports FastAPI, SQLAlchemy, redis, httpx, or the service's own
`api/` or `adapters/`. This keeps the business logic pure and testable.

### 15.4 The concurrency gate (`tests/concurrency/test_seat_gate.py`)

1. Create train `GATE-<uuid>` with 100 seats, already open.
2. Mint 5,000 admission tokens locally (distinct users) and 5,000 idempotency keys, with
   human-like telemetry. The stack runs with `BOT_CHECK_MODE=shadow` (bots are logged, not
   blocked, to isolate the seat logic), payment failure rate 0, 4 uvicorn workers.
3. Park 5,000 coroutines on one `asyncio.Event`, then release them all at once, over 1,000
   connections (20 httpx clients × 50), straight at booking-api on port 18000.
4. Assert: exactly 100 × `201`, 4,900 × `409 SOLD_OUT/SEATS_EXHAUSTED`, zero 5xx, zero transport
   errors, seat numbers exactly 1..100, invariants OK, and a direct SQL check: 100 CONFIRMED, 100
   BOOKED, 0 HELD.
5. Re-send 50 successful requests with the same keys: same `booking_id`, still 100 bookings.
6. Write `reports/concurrency-gate.json`.

### 15.5 E2E tests

| Test | Proves |
|---|---|
| `test_user_flow.py` | join → admitted → book → CONFIRMED through nginx |
| `test_bot_blocked.py` | bot telemetry (instant submit, headless UA) → 403 `BOT_SUSPECTED` |
| `test_idempotent_retry.py` | the same key sent 10 times concurrently → one booking |
| `test_payment_failure.py` | a forced payment failure → 402, seat released, booking FAILED |
| `test_web_gateway.py` | `index.html`, `version.json`, `/api` proxying |

Since 2026-12-11 the shared helper `admitted_token()` in `tests/conftest.py` waits 2.5 s after
admission before returning, like a person filling in the form (`HUMAN_SUBMIT_DELAY_S`). The bot
test passes `submit_after_s=0`. Without the wait, "human" test users submitted within
milliseconds of admission, which the detector rightly treats as bot-like; build #3 failed at
random because of it (section 21).

### 15.6 Infra tests (`tests/infra/`)

| File | Enforces |
|---|---|
| `test_repo_hygiene.py` | every script is executable in git, starts with `set -euo pipefail`; no `latest` tags in `versions.env` |
| `test_portability.py` | no CRLF; LF rule in `.gitattributes`; no bash-4/GNU-only constructs in scripts; Makefile works with GNU make 3.81; Dockerfiles that download binaries use `TARGETARCH`; no bind mounts in CI Compose files; scripts called as `bash scripts/...` |
| `test_k8s_manifests.py` | every role template renders and passes **kubeconform** (strict, pinned Kubernetes version); every Deployment has `maxUnavailable: 0`, probes, resources, non-root, preStop; PDBs; HPAs for all 5 services |
| `test_observability_manifests.py` | ELK manifests: settings, resources, RBAC |
| `test_prescale.py` | CronJob schedules from `surge.yml` (10:00, lead 5 → `55 9 * * *`), time zone, least-privilege RBAC |
| `test_release_flow.py` | verify, rollback and promotion wiring; rollback uses the previous pair |
| `test_db_budget.py` | the Postgres connection budget; Postgres probe tolerance |
| `test_jenkinsfile.py` | every `sh` step calls an existing `scripts/ci/*.sh` |
| `test_model_resolve.py` | `model-resolve.sh` with a fake `docker` |
| `test_compose_helper.py` | `lib/compose.sh` in host and container mode with a fake `docker` |
| `test_docs.py` | README and docs only mention scripts, make targets and links that exist |

---

# Part C: why it is built this way

## 16. Design decisions, with the alternatives

Each entry gives the choice, the reason, and what else was considered. The "D" numbers refer
to plan §2.5 and the "R" numbers to the decisions you confirmed on 2026-12-02 (plan §9.2).

### 16.1 Language and frameworks

**Python 3.12 everywhere** (services, ML, ops tools, simulator, tests).
*Why:* one toolchain; scikit-learn and Locust are Python-native; async I/O suits thousands of
waiting connections. *Alternatives:* Go or Java for the services (faster, but a second language
for the ML and test code, and more code for the same features); Node.js (no ML story).

**FastAPI + uvicorn + Pydantic v2.** *Why:* async, fast, and the Pydantic models are the API
contracts (shared in `libs/contracts`) and generate OpenAPI. *Alternatives:* Flask (sync),
Django (too heavy, ORM-centred).

**uv workspace with one lockfile.** *Why:* very fast, reproducible installs in CI; one
`uv.lock` for 11 packages. *Alternatives:* pip + requirements files (no workspace, slower),
Poetry (slower, weaker monorepo support).

**Ports-and-adapters inside each service** (`api → domain ← adapters`, dependency injection via
a `Container`). *Why:* the booking logic is tested without a database, so the domain modules can
reach 95 % branch coverage cheaply, and the architecture test keeps it that way.
*Alternative:* call SQL and HTTP directly from route handlers (less code, much harder to test).

### 16.2 Never overselling

**One SQL statement with `FOR UPDATE SKIP LOCKED` (D1).**
*Why:* the hold is atomic, and `SKIP LOCKED` lets each concurrent transaction take a different
free seat instead of all waiting on seat 1.
*Alternatives considered:*

| Alternative | Problem |
|---|---|
| Read "is it free?" then UPDATE | race: two requests both see "free" |
| Plain conditional `UPDATE ... WHERE status='AVAILABLE'` on the lowest seat | under READ COMMITTED, losers re-check the same row and give false "sold out" answers |
| `SERIALIZABLE` isolation | correct, but thousands of serialization failures and retries under a surge |
| Seat counter / list in Redis | fast, but Redis is not the system of record; keeping it consistent with Postgres is its own problem |
| Optimistic locking with version numbers | many retries under contention |

**Defence in depth (D2):** the partial unique index on active bookings per seat means that
even an application bug cannot double-sell; the database refuses it.

**Hold → pay → confirm, with payment outside the transaction (D3).**
*Why:* never hold a database lock during a network call. Holds that are never confirmed expire
through the sweeper. *Alternative:* one long transaction around the payment call (locks held for
the payment's latency; one slow payment blocks others).

**SQLAlchemy Core, not the ORM.** *Why:* the critical SQL must be exact and visible.
*Alternative:* the ORM, which would hide the `SKIP LOCKED` statement and add overhead.

### 16.3 Safe retries

**Two idempotency layers (D4).** (a) The client's `Idempotency-Key`, stored in Postgres with the
full response, so a retry replays the same answer. (b) booking-api → payment-mock uses key
`booking:{id}`, stored with Redis `SET NX`, so a retried charge never charges twice.
Confirmation is a conditional UPDATE, so applying it twice is harmless.
*Alternative:* deduplicate on (user, train) — but that would block legitimate second bookings
and does not cover payment retries.

### 16.4 Fair admission

**Redis sorted set + Lua scripts, scored by Redis server time.**
*Why:* atomic, FIFO, very fast; the order joins execute in Redis is the queue order, so
positions are final. *Alternatives:* Kafka or RabbitMQ (far more infrastructure for a FIFO
list, and plan §0 says to avoid Kafka and Celery); a rate limiter alone (no fairness, whoever
retries most wins); client timestamps (clients could lie).

**Stateless JWT admission tokens (D5).** *Why:* booking-api checks the signature locally and
scales without asking Redis on every request; tokens expire after 300 s. *Alternative:* look up
admission in Redis on each booking (another network hop and a shared dependency on the hot
path).

**Leader-only background loops (D6).** *Why:* with autoscaling there may be 10 booking-api pods;
admission rate and snapshot logs must not multiply by the replica count. queue-service uses a
Redis lock (`SET NX PX`), booking-api a Postgres advisory lock (no extra dependency).
*Alternative:* a separate single-replica worker Deployment (one more thing to deploy and scale).

**Admission rate 200/s on the cluster (OQ11, your decision on 2026-12-09).** At the plan's 50/s
the waiting room protected booking-api so well that it never reached its CPU target, and the
HPA demo showed no booking-api scaling. At 200/s booking-api scales from its surge minimum to
its maximum. The trade-off: more load reaches the database, which exposed the connection-budget
problem (OQ14).

### 16.5 Bot defence

**Logistic regression on 12 features.** *Why:* trains in seconds (so retraining on every build
is cheap), deterministic with a seed, predicts in microseconds (the 100 ms budget), and its
coefficients give readable reasons for every block. *Alternatives:* gradient boosting or a
neural network (more accurate on messy real data, but slower to train, harder to explain, and
unnecessary on this synthetic data).

**Synthetic training data from shared behaviour profiles (A7).** *Why:* no real user data
exists; the same profiles drive the simulator, so training and simulated traffic agree.
*Limitation:* the data is almost separable (OQ3), and live simulated humans were flagged at
3.8 % versus 0.8 % offline (OQ4). *Alternative for later:* retrain on labelled simulation
traffic exported from ELK (plan Q11).

**Shared feature library (D8).** Prevents training/serving skew.

**Fail open (D9, R4).** *Why:* during the 10-minute Tatkal window, a detector outage must not
stop every real user from booking. Bots are still slowed by the waiting room, admission tokens
and rate limits. *Alternative:* fail closed (more secure, but a detector crash becomes a full
outage). Modes `enforce` / `shadow` / `off` allow testing (the concurrency gate uses `shadow`).

**Model as its own image (D7), Docker Hub as model registry, champion/challenger (R2).**
*Why:* a failed model gate must keep the last approved model **while still shipping new app
code**. Separating the model image makes that possible, and versioning it by SHA lets each
release record exactly which model it ran. *Alternatives:* bake the model into the service image
(a bad model blocks the whole release, or forces shipping it); MLflow model registry (another
server to run); store the model in a volume (not versioned, not portable to the Mac).

**UNSTABLE, not FAILURE, on a model-gate failure (R2).** The app is fine; only the model is
not. Failing the whole build would block unrelated fixes.

### 16.6 Kubernetes target

**kind (D16, R1).**

| Option | Verdict |
|---|---|
| Docker Compose / Swarm only | not enough: the rubric names Kubernetes and HPA; Compose has no autoscaling or readiness-gated rollouts. Compose is still used for dev and CI test stacks |
| Docker Desktop's built-in Kubernetes | GUI toggle (not scriptable), version tied to Docker Desktop, absent on Colima/Linux |
| Minikube | needs `minikube tunnel` (admin rights) for the Ingress on macOS/Windows; its API address is hard for the Jenkins container to reach |
| **kind** | nodes are Docker containers on the Docker you already have; cluster defined in a YAML file; Ingress on `localhost:8088` with no tunnel; `--internal` kubeconfig works from Jenkins; multi-node, so rolling updates and PDBs are realistic; ~1 minute to create; used by Kubernetes' own CI |
| A cloud cluster (EKS/GKE/AKS) | costs money, needs an account, and the demo must run offline on a laptop |

kind's trade-off: no add-ons. ingress-nginx and metrics-server are installed by the
`cluster_addons` role (which also counts towards the "Ansible roles" rubric item). Note:
ingress-nginx was retired by Kubernetes SIG Network in 2026; the last release is pinned and
still works on kind (OQ2).

### 16.7 Ansible, not Helm

**Ansible roles with Jinja-templated manifests (D10), no Helm.**
*Why:* the course requires Ansible playbooks, and roles earn advanced-feature marks. Ansible
also does the non-Kubernetes work (reading Vault, running Jobs and waiting, recording releases,
rollback logic). Helm would duplicate the templating. *Alternatives:* Helm charts (standard for
packaging, but a second templating system beside Ansible); Kustomize (no logic, can't read
Vault); plain `kubectl apply` (no idempotent orchestration).

**One generic `app_service` role for every service.** One place defines probes, rolling
strategy, security, resources, PDB and HPA; every service gets the same guarantees, and the
infra tests check them once.

### 16.8 Zero-downtime updates (D11)

`maxUnavailable: 0` + `maxSurge: 1`, readiness probes on real dependencies, `preStop` sleep,
graceful uvicorn shutdown, PDB, at least 2 replicas, and **expand/contract-only migrations**
(A13: a migration may add, never remove, so the previous image still works and rollback never
needs a schema downgrade). The Deploy stage proves it with a probe every 100 ms.
*Alternatives:* blue/green (two full copies of the app: double memory on a laptop);
canary releases (needs traffic splitting, e.g. a service mesh, which plan §0 rules out).

### 16.9 Rollback

**Release record ConfigMap (D12) + restore previous ReplicaSet templates (OQ10).**
*Why:* deterministic; covers all services at once (no mixed versions); restores app and model
together; restores configuration, not just images. *Alternatives:* `kubectl rollout undo` per
Deployment (only goes one revision back, per service, and doesn't know about the model or the
release as a whole); GitOps with Argo CD (a whole extra system; rollback would be a git revert).

**Rollback only in the post-deploy verification window (R5).** A continuously running release
guard was excluded: after verification, a human decides. *Alternative:* continuous canary
analysis (Argo Rollouts/Flagger) — much more machinery.

**Ops actions as Kubernetes Jobs (D13).** Verification and events run *inside* the cluster
using the ops image. *Why:* no host-to-cluster networking problems, the same on every OS, and
the Job's JSON output reaches ELK like any other log.

### 16.10 Observability

**ELK with logs as the metrics source (D14).** *Why:* the course requires ELK and a Kibana
dashboard; periodic snapshot events give the numbers without adding Prometheus.
*Alternatives:* Prometheus + Grafana for metrics (better for metrics, but a second stack);
Loki (not ELK).

**Filebeat via a shared volume in Compose (D19).** Reading Docker's log files from a
container is unreliable on Docker Desktop for macOS and Windows; named volumes behave the same
everywhere.

**Elasticsearch security off (A14).** The cluster is only reachable from the local machine;
Vault protects the real credentials. Turning it on would add certificates and another secret
for little gain in a demo.

### 16.11 Jenkins and the webhook

**Jenkins in Docker, configured entirely as code** (JCasC + Job DSL).
*Why:* the course requires Jenkins; configuration as code means a fresh machine gets an
identical, working Jenkins from `make infra-up`, with no clicking. *Alternative:* GitHub Actions
(not allowed by the course).

**Docker socket mounted, not Docker-in-Docker.** *Why:* privileged DinD is fragile and slow and
plan §0 avoids it. The entrypoint matches the socket's group ID at start-up, because it differs
on macOS, Windows and Linux. *Trade-off:* Jenkins has full control of the host's Docker, which
is acceptable on a single-user dev machine.

**Every stage is a script (D15).** The Jenkinsfile stays thin and readable, and any stage can
be reproduced on a laptop with the same command. `test_jenkinsfile.py` enforces it.

**GitHub webhook through ngrok, as a container (R6, A15).** *Why:* GitHub must reach Jenkins on
a laptop behind NAT. The ngrok program was quarantined by antivirus on Windows, so it runs as
the official `ngrok/ngrok` container on the `tg-infra` network (forwarding to `jenkins:8080`);
the free plan's fixed `ngrok-free.dev` domain keeps the webhook URL stable across restarts.
*Alternatives:* SCM polling every minute (works without a tunnel, but the rubric asks for the
GitHub hook trigger); Cloudflare Tunnel or smee.io (similar; ngrok was the decided option).

### 16.12 Multi-arch images (D18, R3)

*Why:* the Windows PC is amd64 and the Mac is Apple Silicon (arm64); every pushed tag must run
on both. Tests run on fast native builds; only the push stage builds both architectures with
`docker buildx` (arm64 under QEMU emulation) and a registry cache keeps that incremental.
*Alternatives:* native builds on two machines (needs both online in CI); amd64 only (the Mac
would run everything under slow emulation or fail with `exec format error`).

### 16.13 No host networking (D17)

`network_mode: host` behaves differently (or not at all) on Docker Desktop. Everything uses
user-defined networks (`tg-infra`, `kind`, Compose project networks), and Jenkins joins them as
needed. Inside Jenkins, `localhost` is not the Docker host, so CI scripts use service DNS names
(`scripts/ci/lib/compose.sh` container mode).

### 16.14 Where the tests run

**The concurrency gate and E2E run on Compose, in CI, before pushing (A12).** *Why:* a broken
seat query must never reach Docker Hub; Compose stacks start in seconds and are isolated per
build. *Alternative:* test on Kubernetes after deploy (slower feedback, and the bad version is
already published).

### 16.15 DevSecOps

* **Vault** for every credential, read-only AppRoles, short-lived tokens, secrets turned into
  Kubernetes Secrets by Ansible. *Alternatives:* Jenkins credentials only (no single source of
  truth, Ansible can't read them); SOPS-encrypted files in git; Sealed Secrets (Kubernetes-only);
  Vault Agent injection (excluded as more complex than needed).
* **gitleaks** in pre-commit and in CI over the whole history.
* **Trivy**: fail on CRITICAL vulnerabilities **that have a fix** (`--ignore-unfixed`), so the
  gate is actionable rather than permanently red.
* **Non-root containers, dropped capabilities, read-only root filesystems, seccomp**, enforced
  by `test_k8s_manifests.py`.
* **Pinned versions** of every image and tool in `deploy/versions.env` (no `latest`), so
  builds are reproducible.

### 16.16 Portability rules (plan §0.1)

Because the project must run on Windows (WSL2) **and** macOS: LF line endings everywhere;
scripts compatible with bash 3.2 and BSD tools (no `declare -A`, `sed -i`, `readlink -f`,
`grep -P`, `date -d`...); Makefile compatible with GNU make 3.81; scripts always invoked as
`bash scripts/...` (lost executable bits never matter); every image multi-arch; no bind mounts
in CI Compose files; no `/etc/hosts` edits; avoid ports 5000/7000 (macOS AirPlay) and 80/443.
`test_portability.py` enforces these.

---

## 17. Where the build differs from the plan

The plan says: if a name or behaviour must change, record it. These are the differences.

| Area | Plan | What was built | Why |
|---|---|---|---|
| Webhook tunnel | host `ngrok` binary on port 8090 | `tg-ngrok` container on `tg-infra` → `jenkins:8080`; token in `~/.tatkalguard/ngrok.env` | antivirus quarantined the Windows binary; fixed free domain |
| Rollback | re-run deploy with previous tags | new role `rollback_service` restores ReplicaSet pod templates | redeploying kept the bad config (OQ10) |
| First deploy | bootstrap by hand | `deploy.sh` bootstraps automatically when the namespace is missing | undocumented manual step (OQ13) |
| Admission rate on Kubernetes | 50/s | 200/s | HPA demo (OQ11) |
| booking-api DB pool on Kubernetes | 20 + 10 | 8 + 4; Postgres probes relaxed; CPU limit 2 | "too many clients" and probe kills at 200/s (OQ14) |
| Simulator trust on the cluster | off | on for the demo cluster (`TG_SIMULATOR_TRUST`) | one Locust pod = one IP would hit the per-IP limit (OQ6) |
| Ingress controller placement | from the manifest | patched nodeSelector | the new manifest no longer pins it (OQ7) |
| Verification smoke | one booking | up to 3 users, needs one confirmation; the user waits a human-like time | human false positives (OQ8) |
| Banner demo | change `RELEASE_BANNER` and push | edit the `<h1>` heading in `index.html` and push | `RELEASE_BANNER` is a build variable, not a file (OQ12) |
| Post-release step | Jenkins calls `promote-model.sh` | `release-done.sh` logs `release_deployed`, then calls `promote-model.sh` | one script for both events |
| Deploy stage | deploy ‖ probe in the Jenkinsfile | `deploy-zero-downtime.sh` runs both and combines the results | keep the Jenkinsfile thin (D15) |
| Filebeat config on Kubernetes | `observability/filebeat/filebeat.k8s.yml` | inside the `filebeat` role template | rendered with Ansible variables |
| ELK setup | — | `observability/setup_elk.py` loads the template and dashboard | shared by `make elk-up` and the ELK smoke |
| Compose overrides | — | `docker-compose.e2e.yml`, `docker-compose.gate.yml` | test-only switches kept out of the base file |
| Web image | `nginx:stable-alpine` | `nginxinc/nginx-unprivileged` + `apk upgrade` | non-root by default; patched packages for the Trivy gate |
| Redis client | default pool | blocking pool (`redis_client.py`) | the default pool raised `MaxConnectionsError` under a surge |
| `GIT_SHA` | 12 characters | git's default short SHA (7) | simpler tags |
| Roles | "15+" | 17 | `rollback_service`, `ops_job` added |
| E2E "humans" | book immediately | wait 2.5 s after admission | bot-detector admission-age feature (build #3) |
| gitleaks | default rules | plus `.gitleaksignore` for 3 reviewed test fixtures | build #1 failed on fake keys in test files |

---

# Part D: every file

## 18. File-by-file reference

### 18.1 Repository root

| File | What it is |
|---|---|
| `plan.md` | the full implementation plan: stack, architecture, contracts, milestones, assumptions, decisions |
| `README.md` | overview, architecture diagrams, quickstart, layout, milestone status |
| `pyproject.toml` | uv workspace root: the 11 member packages, dev tools (pinned), ruff, mypy (strict), pytest markers, coverage settings |
| `uv.lock` | the single lockfile for every Python dependency |
| `.python-version` | 3.12 |
| `Makefile` | developer entry points; every target calls a script (GNU make 3.81 compatible) |
| `Jenkinsfile` | the declarative pipeline (section 10) |
| `.pre-commit-config.yaml` | hooks: check-yaml, end-of-file, trailing whitespace, ruff, ruff-format, yamllint, shellcheck, gitleaks |
| `.gitattributes` | `* text=auto eol=lf`; binary types |
| `.gitignore` | Python caches, `reports/`, `ml/artifacts/`, `.env`, `vault-init.json`, Ansible collections, PDFs |
| `.dockerignore` | keeps the Docker build context small |
| `.editorconfig` | editor defaults (LF, indentation) |
| `.yamllint.yaml` | YAML lint rules |
| `.hadolint.yaml` | Dockerfile lint: trusted registries; ignores apt pinning (DL3008) |
| `.shellcheckrc` | lets shellcheck follow sourced files |
| `.ansible-lint` | production profile; two documented skips |
| `.gitleaks.toml` | gitleaks rules + allowlist for `.env.example` and `uv.lock` |
| `.gitleaksignore` | fingerprints of three reviewed false positives (fake keys in test files) |
| `.ansible/.lock` | a stray lock file from Ansible tooling; harmless (could be untracked) |

### 18.2 `libs/` (shared Python libraries)

| File | What it does |
|---|---|
| `contracts/src/tatkal_contracts/booking.py` | `BookingRequest`, `BookingResponse`, `Passenger`, `TrainOut`, `InvariantReport` |
| `contracts/.../queue.py` | `QueueStatus`, `AdmissionClaims` |
| `contracts/.../bot.py` | `Telemetry`, `BotScoreRequest`, `BotScoreResponse`, `ModelMetadata` |
| `contracts/.../payment.py` | `ChargeRequest`, `ChargeResponse`, `PaymentStatus` |
| `contracts/.../errors.py` | `ErrorCode` enum and the error envelope |
| `contracts/.../events.py` | `LogEvent` enum: every log event name |
| `contracts/.../types.py` | shared field rules: user ID and train ID patterns, idempotency key length 8–128 |
| `common/src/tatkal_common/logging.py` | structlog JSON logging, redaction, optional rotating log file |
| `common/.../settings.py` | `BaseServiceSettings` (service name, version, pod, log level, workers) |
| `common/.../middleware.py` | request ID propagation; `http_request` access log with route template and latency |
| `common/.../health.py` | `/health/live`, `/health/ready` (per-check), `/version` |
| `common/.../heartbeat.py` | periodic `heartbeat` log (feeds the pod-scaling panel) |
| `common/.../clock.py` | `Clock` protocol, `SystemClock`, `FixedClock` for tests |
| `common/.../leader.py` | `LeaderLock` protocol, `RedisLeaderLock`, `run_as_leader()` |
| `common/.../errors.py` | `ApiError` and FastAPI handlers that produce the error envelope |
| `common/.../redis_client.py` | Redis client with a **blocking** pool (waits instead of failing under a surge) |
| `botfeatures/.../schema.py` | `FEATURE_NAMES` (ordered) and `RateStats` |
| `botfeatures/.../extract.py` | pure feature extraction; headless User-Agent regex |
| `behavior/.../profiles.py` | the human / naive-bot / stealth-bot distributions (section 8.2) |
| `*/tests/unit/` | each library's unit tests |
| `*/src/*/py.typed` | marks the package as typed for mypy |

### 18.3 `services/booking-api/`

| File | What it does |
|---|---|
| `Dockerfile` | multi-stage: uv builds a venv, slim runtime, uid 10001, HEALTHCHECK; runs uvicorn (2 workers, backlog 4096, graceful shutdown 20 s); also contains Alembic for the migrate Job |
| `alembic.ini`, `migrations/env.py`, `migrations/script.py.mako` | Alembic setup |
| `migrations/versions/0001_initial.py` | the schema (section 6.1) |
| `openapi.json` | committed OpenAPI snapshot; a test fails if the API drifts |
| `src/booking_api/main.py` | `create_app(container)`; lifespan starts/stops background workers; `app` for uvicorn |
| `src/booking_api/settings.py` | `BookingSettings` (section 7.3) |
| `src/booking_api/container.py` | builds the real adapters and wires them into `BookingService` |
| `api/deps.py` | FastAPI dependencies: container, `X-User-Id`, idempotency key, bearer token, client IP (`X-Forwarded-For` or trusted `X-Sim-Client-Ip`) |
| `api/trains.py` | `GET /v1/trains`, `GET /v1/trains/{id}` |
| `api/bookings.py` | `POST /v1/bookings` (with the chaos switch), `GET /v1/bookings/{id}` |
| `api/admin.py` | create train, invariants, reset (all need `X-Admin-Key`) |
| `domain/models.py` | `Train`, `Booking`, `BookingStatus`, `SeatHold`, `ReserveCommand`, `BookCommand`, `BookingOutcome`, `BookingPolicy`, `BotCheckMode` |
| `domain/ports.py` | Protocols: `BookingStore`, `IdempotencyStore`, `PaymentClient`, `BotScorer`, `AdmissionVerifier` |
| `domain/service.py` | `BookingService.book()` / `get()` (section 5) |
| `domain/idempotency.py` | `request_hash()` and the idempotency decision types |
| `domain/errors.py` | domain exceptions mapped to error codes |
| `adapters/pg_engine.py` | async SQLAlchemy engine (pool size, overflow, pre-ping, recycle) |
| `adapters/pg_store.py` | `PgBookingStore`: reserve, confirm, fail-and-release, expired holds, invariants (the critical SQL) |
| `adapters/pg_idempotency.py` | `PgIdempotencyStore`: begin/complete/abandon with crash takeover |
| `adapters/pg_leader.py` | Postgres advisory-lock leader election |
| `adapters/payment_http.py` | payment client: retries with the same key; 4xx never retried |
| `adapters/bot_http.py` | bot client: 100 ms timeout; any failure → `None` (fail open) |
| `adapters/admission_jwt.py` | JWT verification (issuer, expiry with 5 s leeway, user, train) |
| `workers/hold_sweeper.py` | expire holds, reconcile with payment-mock |
| `workers/inventory_reporter.py` | `inventory_snapshot` every 2 s |
| `tests/unit/` | domain service (22 tests), HTTP API, adapters and workers, idempotency, architecture rule, OpenAPI snapshot; `fakes.py` holds the in-memory doubles |
| `tests/integration/` | real Postgres: reserve race (500 tasks on 50 seats), unique index, confirm/release idempotency, idempotency race, sweeper, full app |

### 18.4 `services/queue-service/`

| File | What it does |
|---|---|
| `Dockerfile` | same pattern as booking-api, port 8001 |
| `src/queue_service/main.py`, `settings.py`, `container.py` | app factory, settings, wiring |
| `api/queue.py` | join / status / stats endpoints |
| `domain/ports.py` | `QueueStore`, `TokenIssuer`, `TrainCatalog`, `RateLimiter` |
| `domain/service.py` | `QueueService`: join rules (unknown train 404, too early 425, rate limit 429, already admitted) |
| `domain/admitter.py` | rate-based admission with carry-over (section 5) |
| `adapters/redis_queue.py` | runs the Lua scripts; admit state |
| `adapters/lua/join.lua`, `adapters/lua/admit.lua` | atomic join and admit (section 6.2) |
| `adapters/redis_rate_limit.py` | fixed-window per-IP limiter |
| `adapters/jwt_issuer.py` | signs admission tokens |
| `adapters/train_catalog_http.py` | asks booking-api for train schedules; 30 s cache |
| `workers/queue_reporter.py` | `queue_snapshot` every 2 s |
| `tests/` | unit (fakeredis with Lua) and integration (2,000 concurrent joins get unique positions; admission rate within ±5 %) |

### 18.5 `services/bot-detector/`

| File | What it does |
|---|---|
| `Dockerfile` | service only, **no model inside** |
| `src/bot_detector/main.py`, `settings.py`, `container.py` | app, settings, wiring; retries model loading every 5 s |
| `api/score.py` | `POST /v1/score`, `GET /v1/model` |
| `model.py` | `LoadedModel` (validated load, numpy prediction, reasons), `ModelHolder` |
| `rate_counter.py` | one Lua call records the request and returns the four rate signals |
| `scoring.py` | `ScoringService`: features → model → verdict; logs `bot_scored` |
| `tests/` | unit (fixture model, reasons, missing telemetry) and integration (rate windows, latency p95 < 20 ms) |

### 18.6 `services/payment-mock/`

| File | What it does |
|---|---|
| `Dockerfile` | port 8003 |
| `src/payment_mock/domain/processor.py` | latency with ±20 % jitter, failure rate, seeded RNG, replay and key-reuse rules, forced outcome (test only) |
| `adapters/redis_store.py` | `SET NX` record store, 24 h TTL |
| `api/payments.py` | `POST /v1/payments`, `GET /v1/payments/{key}` |
| `main.py`, `settings.py`, `container.py` | app, settings, wiring |
| `tests/` | unit (statistics, replay, 422) and integration (100 concurrent same-key calls → one payment ID) |

### 18.7 `services/web/`

| File | What it does |
|---|---|
| `Dockerfile` | `nginx-unprivileged` (uid 101); upgrades Alpine packages for the Trivy gate; writes `version.json` at build time |
| `nginx.conf.template` | `/healthz`, `/version.json` (no-store), `/api/queue/` and `/api/booking/` proxies (prefix stripped, `X-Request-Id`, `X-Forwarded-For`), static files |
| `write-version.sh` | writes `{"git_sha", "release_banner"}` |
| `public/index.html` | the single page: train list → waiting room → passenger form → result; release footer. Its `<h1>` is what the "visible on refresh" demo edits |
| `public/app.js` | calls the APIs, polls the queue, records telemetry (form time, dwell, mouse moves, keys, paste), generates the idempotency key |
| `public/styles.css` | styling |

### 18.8 `ml/`

| File | What it does |
|---|---|
| `gates.yaml` | gate thresholds, dataset sizes, seed (section 8.3) |
| `src/tatkal_ml/datagen.py` | generates the labelled dataset from the behaviour profiles (+ optional label noise) |
| `src/tatkal_ml/train.py` | split, train, threshold selection |
| `src/tatkal_ml/evaluate.py` | human FPR, bot recall, AUC, per-profile recall |
| `src/tatkal_ml/gate.py` | pass/fail with a list of failures |
| `src/tatkal_ml/pipeline.py` | CLI; writes the four artifacts; exit 0/2/1 |
| `Dockerfile.model` | busybox model image, label `tatkalguard.model_version`; copies `/model/*` to `/target` |
| `tests/unit/test_pipeline.py` | determinism, no feature drift, threshold respects FPR, noise fails the gate, CLI artifacts and exit codes |
| `artifacts/` (gitignored) | the trained model of the last local or CI run |

### 18.9 `simulator/`

| File | What it does |
|---|---|
| `src/tatkal_sim/locustfile.py` | `HumanUser` (weight 8), `NaiveBotUser` (1), `StealthBotUser` (1); target train from `TARGET_TRAIN_ID`; writes a JSON outcome summary |
| `src/tatkal_sim/flows.py` | the shared join → poll → book flow; the booking body is built once and reused on retries (same idempotency key, same body) |
| `src/tatkal_sim/identity.py` | user IDs and simulated IPs: humans get their own IP, bots share a small pool per "farm"; sets `X-Sim-Actor` and `X-Sim-Client-Ip` |
| `Dockerfile` | the Locust image used by the in-cluster surge Job |
| `tests/unit/test_simulator.py` | identities, headers, flow state machine, retry reuses the body |

### 18.10 `tools/ops/` (the ops image)

| File | What it does |
|---|---|
| `src/tatkal_ops/prescale.py` | patch HPA minimums up/down (never below base); log `prescale_applied` |
| `src/tatkal_ops/verify_release.py` | post-deploy verification (section 12.1) |
| `src/tatkal_ops/invariants.py` | fetch and evaluate `/v1/admin/invariants` |
| `src/tatkal_ops/es_queries.py` | error-rate and event-count queries against `tatkalguard-logs-*` |
| `src/tatkal_ops/seed.py` | create a train through the admin API (409 = already exists = OK) |
| `src/tatkal_ops/events.py` | print one release event as a JSON log line |
| `Dockerfile` | image `tatkalguard-ops` |
| `tests/unit/` | prescale logic with a mocked Kubernetes API; verification decision logic (healthy, oversell, 3 % errors, wrong model, incomplete rollout) |

### 18.11 `observability/`

| File | What it does |
|---|---|
| `elasticsearch/index_template.json` | field mappings for `tatkalguard-logs-*` |
| `logstash/pipeline/tatkalguard.conf` | beats input → drop non-service lines → timestamp → daily index |
| `filebeat/filebeat.compose.yml` | Compose Filebeat reading the `tg-logs` volume |
| `kibana/build_saved_objects.py` | generates the dashboard (data view, 9 panels) deterministically |
| `kibana/saved_objects.ndjson` | the generated dashboard (committed) |
| `kibana/check_dashboard_data.py` | proves every panel has data |
| `setup_elk.py` | loads the index template and imports the dashboard (waits for both services) |
| `tests/unit/test_saved_objects.py` | the generated file is deterministic, valid and complete |

### 18.12 `deploy/`

| File | What it does |
|---|---|
| `versions.env` | every pinned image and tool version (one place to upgrade) |
| `kind/cluster.yaml` | the kind cluster (section 11.1) |
| `compose/docker-compose.yml` | full app stack: postgres, redis, `migrate` and `model-init` one-shots, 4 services, web (8080), booking-api also on 18000 |
| `compose/docker-compose.test.yml` | Postgres (55432) + Redis (56379) for integration tests |
| `compose/docker-compose.e2e.yml` | test switches: admin reset, forced payment outcome, simulator trust, admission 200/s |
| `compose/docker-compose.gate.yml` | concurrency gate: shadow bot mode, 4 workers, no payment failures, Postgres published |
| `compose/docker-compose.elk.yml` | Elasticsearch, Logstash, Kibana, Filebeat for local dev |
| `compose/.env.example` | non-secret development defaults |
| `ansible/ansible.cfg`, `inventory/hosts.yml` | Ansible settings; localhost inventory |
| `ansible/requirements.yml` | pinned collections `kubernetes.core`, `community.hashi_vault` |
| `ansible/inventory/group_vars/all/main.yml` | namespace, registry, image/model tags, Vault address, pinned add-on versions, simulator trust; everything overridable from environment variables |
| `.../services.yml` | per-service port, replicas, HPA bounds, resources, environment; rollout order |
| `.../surge.yml` | Tatkal windows and timings |
| `.../observability.yml` | ELK versions, heap sizes, resources, Kibana base path |
| `ansible/playbooks/*.yml` | section 11.2 |
| `ansible/roles/*` | section 11.3 |

### 18.13 `infra/`

| File | What it does |
|---|---|
| `jenkins/Dockerfile` | Jenkins LTS (JDK 21) + Docker CLI/compose/buildx, kind, kubectl, Vault CLI, Trivy, gitleaks, hadolint, kubeconform, shellcheck, uv + Python 3.12 (all by `TARGETARCH`), plugins, JCasC |
| `jenkins/entrypoint.sh` | aligns the docker.sock group, adds `jenkins` to it, drops root |
| `jenkins/casc.yaml` | admin user, global env (`VAULT_ADDR`, `APP_URL`, `REGISTRY`, `PLATFORMS`), Vault AppRole credentials, job seed |
| `jenkins/jobs.groovy` | pipeline job `tatkalguard`: `githubPush()` trigger, branch `*/main`, `ML_LABEL_NOISE` parameter |
| `jenkins/plugins.txt` | the Jenkins plugins |
| `jenkins/docker-compose.yml` | `tg-vault` and `tg-jenkins` (host 8090) on `tg-infra`; named volumes only |
| `vault/bootstrap.sh` | section 14 |
| `vault/unseal.sh` | unseal after a restart |
| `vault/policies/jenkins.hcl`, `ansible.hcl` | read-only access to `secret/data/tatkalguard/*` |

### 18.14 `scripts/`

**`scripts/ci/`: one script per pipeline step** (all runnable locally)

| Script | What it does |
|---|---|
| `setup.sh` | `uv sync --frozen --all-packages` + Ansible collections |
| `lint.sh`, `typecheck.sh` | ruff; mypy |
| `infra-lint.sh` | hadolint, yamllint, ansible-lint, syntax checks, shellcheck, `pytest -m infra` |
| `secrets-scan.sh` | gitleaks over history |
| `unit.sh` | unit tests per package + coverage gates |
| `ml.sh` | train + gate; propagates exit 0/2/1 |
| `model-resolve.sh` | prints the champion's model SHA; exit 3 if none |
| `build.sh` | native images tagged with the SHA (+ model image); prunes old images |
| `integration.sh` | Compose `tg-ci-int` + integration tests |
| `e2e.sh` | Compose `tg-ci-e2e` + E2E tests |
| `concurrency-gate.sh` | Compose with gate overrides + the 5,000-request gate |
| `trivy.sh` | Trivy scan of every image |
| `vault-env.sh` | AppRole login; `tg_vault_read` helper |
| `push.sh` | multi-arch push to Docker Hub with registry cache |
| `deploy.sh` | load local images if needed, bootstrap if needed, `deploy.yml`, prune node images |
| `deploy-zero-downtime.sh` | `deploy.sh` with the zero-downtime probe running alongside |
| `verify.sh` | `verify.yml` with the deploy start time |
| `rollback.sh` | `rollback.yml` with a reason |
| `release-done.sh` | `release_deployed` event + `promote-model.sh` |
| `promote-model.sh` | candidate → `:champion` + `model_promoted`; rejected → `model_rejected` |
| `event.sh` | log any release event through an in-cluster Job |
| `cleanup.sh` | tear down every CI Compose project |
| `locust-smoke.sh` | 100 users for 60 s; failure ratio < 1 %, ≥ 1 confirmed, ≥ 1 bot blocked, ≥ 90 % of blocks are bots |
| `elk-smoke.sh` | stack + ELK + Locust smoke + dashboard data check |
| `lib/common.sh` | `TG_ROOT`, logging, `tg_git_sha`, `tg_load_versions` |
| `lib/compose.sh` | `tg_compose_up` / `tg_compose_down` in host or container mode |
| `lib/stack.sh` | loads Compose env and test credentials |
| `lib/ansible.sh` | Ansible settings as environment variables; installs collections once |

**`scripts/dev/`: setting up and running locally**

| Script | What it does |
|---|---|
| `doctor.sh` | checks tools, Docker memory, Compose, buildx platforms, repo location, line endings, ports |
| `infra-up.sh` / `infra-down.sh` | build Jenkins, start and bootstrap Vault, start Jenkins, connect it to kind / stop them (and the tunnel) |
| `cluster-up.sh` / `cluster-down.sh` | create / delete the kind cluster; connect Jenkins |
| `tunnel.sh` | start (`--stop` removes) the ngrok container and print the webhook URL |
| `up.sh` / `down.sh` | the local Compose app at `localhost:8080` |
| `elk-up.sh` | Compose app + ELK + dashboard |
| `seed.sh` | create a demo train on the Compose stack |

**`scripts/demo/`: the demo**

| Script | What it does |
|---|---|
| `surge.sh` | seed, prescale up, 1,000-user Locust Job, prescale down |
| `zero_downtime_probe.sh` | every 100 ms: `/version.json` and `/api/booking/v1/trains`; counts failures; lists versions seen |
| `break_release.sh` | commit (or `--undo`) the `CHAOS_ERROR_RATE` change |
| `seed_cluster.sh` | create a demo train on the cluster (admin key read from the cluster Secret, never printed) |

### 18.15 `tests/` (cross-service suites)

| File | What it does |
|---|---|
| `conftest.py` | base URLs and keys from the environment; token minting; `admitted_token()` (with the human-like 2.5 s wait) |
| `e2e/*.py` | section 15.5 |
| `concurrency/test_seat_gate.py` | section 15.4 |
| `infra/*.py` | section 15.6; helpers `_repo.py` (repo paths, tracked files), `k8s_render.py` (renders role templates outside Ansible), `conftest.py` |

### 18.16 `docs/`

| File | What it is |
|---|---|
| `runbook.md` | setup and operations |
| `demo-script.md` | 13-step demo with expected results |
| `rubric-traceability.md` | R1–R17 with status |
| `open-questions.md` | OQ1–OQ14 |
| `project-guide.md` | this guide |

---

# Part E: running it, history and status

## 19. How it runs on the Windows development PC

The runbook describes the recommended setup (everything inside WSL2 with Docker's WSL
integration). This PC works a little differently, and it is worth knowing why:

| Topic | On this PC |
|---|---|
| Repo location | `C:\Users\user\Documents\projects\spe\tatkal-guard` (on the Windows drive) |
| Docker commands | run from **Git Bash**: Docker Desktop's WSL integration is not enabled for Ubuntu, so Docker is not reachable from WSL |
| `make check` | runs in WSL Ubuntu 24.04 (Python venv at `~/.venvs/tatkal-guard`), started from Git Bash with `wsl.exe -d Ubuntu-24.04 -- bash -lc '...'` |
| PowerShell | its `bash` is WSL's bash, not Git Bash; run Git Bash commands in Git Bash (or call `C:\Program Files\Git\bin\bash.exe`) |
| kubectl | the host's kubectl has no kind context; use the one inside Jenkins: `k() { MSYS_NO_PATHCONV=1 docker exec -u jenkins tg-jenkins kubectl "$@"; }` |
| Memory | host 15.2 GB; `%UserProfile%\.wslconfig` has `memory=11GB`, `processors=8` (backup `.wslconfig.bak`); Docker sees 10.7 GiB |
| Before pushing | scale ELK down, or a build can run out of memory: `k -n observability scale statefulset/elasticsearch deployment/logstash deployment/kibana --replicas=0` (back to 1 afterwards) |
| Disk | Docker's disk image was moved to `D:\Dockerdata` (C: had filled up) |
| Jenkins registry | `REGISTRY=docker.io/subhashh2005`, saved in `~/.tatkalguard/infra.env`; `infra-up.sh` reads it from there when `REGISTRY` is not set (without either it falls back to `local`) |
| After a Docker restart | `docker start tg-vault tg-jenkins` and `bash infra/vault/unseal.sh` (or `make infra-up`); the kind nodes come back on their own; the ngrok container restarts by itself |
| Secrets | only in `~/.tatkalguard/` (Vault init, AppRoles, Jenkins admin password, ngrok token), Vault, and Jenkins credentials |

---

## 20. History: milestones and timeline

| Milestone | Commit date | What it delivered |
|---|---|---|
| Plan | 2026-12-02 | `plan.md` |
| M0 Scaffolding | 12-02 | workspace, lint configs, Makefile, versions, doctor, hygiene and portability tests |
| M1 Shared libraries | 12-02 | contracts, common, botfeatures, behavior |
| M2 Booking domain | 12-02 | pure booking logic + fakes; 95 % domain coverage |
| M3 Persistence | 12-02 | Alembic schema, Postgres adapters, test Compose, 500-on-50 race test |
| M4 Payment mock | 12-02 | idempotent mock payments |
| M5 ML pipeline | 12-02 | data, training, gate, model image, `model-resolve.sh` |
| M6 Bot detector | 12-02 | scoring service, model loading, rate counters |
| M7 Booking HTTP | 12-02 | routers, HTTP adapters, workers, Dockerfile, OpenAPI snapshot |
| M8 Queue | 12-02 | waiting room, Lua scripts, admitter, tokens |
| M9 Web, images, Compose, E2E, gate | 12-08 | UI, full Compose stack, E2E tests, **concurrency gate 100/4,900/0** |
| M10 Simulator | 12-08 | Locust humans and bots, smoke test |
| M11 ELK on Compose | 12-08 | log pipeline, dashboard, ELK smoke |
| M12 Vault + Jenkins | 12-08 | Vault bootstrap, Jenkins as code, push stage |
| M13 Kubernetes | 12-08 / 12-09 | kind, Ansible roles and playbooks, zero-downtime deploy |
| M14 Scaling | 12-09 | ops image, prescale CronJobs, surge demo |
| M15 ELK on Kubernetes | 12-09 | roles; verified live with all 9 panels |
| M16 Verify and rollback | 12-09 | verification Job, rollback from ReplicaSet history, model promotion |
| M17 (part) | 12-09 → 12-11 | runbook, demo script, traceability, auto-bootstrap, admission 200/s, DB budget, ngrok container, gitleaks ignores, first end-to-end Jenkins run (build #2), E2E admission-age fix; rollback demo commit and its revert pushed on 12-11 |

---

## 21. Problems hit and how they were fixed

These are worth knowing: they are the real engineering stories of the project.

| # | Problem | Cause | Fix |
|---|---|---|---|
| 1 | Docker had only 7.3 GB; app + kind + Jenkins + ELK didn't fit | WSL2's default memory limit | `.wslconfig` `memory=11GB` → 10.7 GiB; peak use 9.6 GiB during a surge (OQ1, OQ9) |
| 2 | C: drive filled up; Docker stopped responding | Docker's growing disk image on C: | moved the disk image to D: |
| 3 | ngrok vanished after install | antivirus quarantined the Windows binary | run ngrok as the official container instead (no antivirus bypass) |
| 4 | Surge at 200/s: 38.7 % of bookings failed | Postgres "too many clients" (8 pods × 2 workers × 30 connections > 300) and the 1 s `pg_isready` liveness probe timing out, so Kubernetes restarted Postgres mid-surge | pool 8 + 4, probes with 5 s timeout and 6 failures, CPU limit 2, `TG_BOOTSTRAP=1` to apply; a test keeps the budget (OQ14). Re-run: 4 failures in 120,000 |
| 5 | Simulator got 422 `IDEMPOTENCY_KEY_REUSED` | retries re-sampled the telemetry, so the same key came with a different body | build the booking body once and reuse it on retries |
| 6 | Rollback restored the old image but bookings still failed | re-rendering kept the bad config (`CHAOS_ERROR_RATE`) | restore the previous ReplicaSet's pod template (OQ10) |
| 7 | Build #1 failed at the secret scan | fake API keys in three test files, in git history | reviewed, then ignored by fingerprint in `.gitleaksignore` |
| 8 | Build #3 failed in E2E: 403 `BOT_SUSPECTED` instead of 402 | test "humans" submitted milliseconds after admission, matching the naive-bot profile; build #2 passed by timing luck | E2E humans wait 2.5 s (`HUMAN_SUBMIT_DELAY_S`); the bot test opts out |
| 9 | First Jenkins deploy failed on an empty cluster | the bootstrap playbook had to be run by hand | `deploy.sh` bootstraps automatically (OQ13) |
| 10 | Ingress at `localhost:8088` sometimes unreachable | new ingress-nginx manifest no longer pins the controller to the port-mapped node | patch the nodeSelector (OQ7) |
| 11 | Surge throttled before reaching booking-api | all Locust users share one pod IP → per-IP limit | trust `X-Sim-Client-Ip` on the demo cluster only (OQ6) |
| 12 | Redis errors under load | redis-py's default async pool fails when it runs out | blocking pool that waits |
| 13 | Trivy CRITICAL findings in the web image | unpatched Alpine packages in the nginx base | `apk upgrade` in the Dockerfile |
| 14 | Ansible ignored `ansible.cfg` | it refuses config files in world-writable directories (a Windows drive mounted in WSL) | pass every setting as environment variables (`lib/ansible.sh`) |
| 15 | Jenkins couldn't use Docker | the docker.sock group differs per OS | entrypoint aligns the group at start-up |
| 16 | CI scripts couldn't reach Compose stacks from Jenkins | `localhost` in a container is not the host | container mode: join the stack's network, use service names |
| 17 | Vault scripts failed on Windows | `python3` is only a Microsoft Store stub there | fall back to `python` |
| 18 | Coverage looked higher than it was | never-imported modules were invisible | list each package's `src` in coverage sources |
| 19 | Docker Desktop was closed by accident | Vault comes back sealed, Jenkins stopped | `docker start` + `unseal.sh` (now in the runbook) |
| 20 | A wrapped `make check` run reported exit 0 while its log showed a lint error (line too long in a new test) | the wrapper's exit status was not the one from `make` | fix the lint error; always read the log, not just the exit status |
| 21 | Build #5 (the first rollback-demo push) failed at Push, so nothing was deployed | Docker Hub refused the connection mid-upload (`connect: connection refused`), a network blip | re-ran the demo later (build #11); a transient registry error fails the build *before* Deploy, so the cluster is untouched |
| 22 | Build #7 failed the concurrency gate on 1 request in 5,000 (bookings themselves were correct: 100 / 4,899, invariants OK) | one connection-level error under heavy load (median latency 16 s); the report only said `<Attempt object>` so the exact error was unknown | the gate now records each transport error's type and message (`transport_error_samples`); the next five builds had 0 errors. If it recurs, retrying with the same idempotency key is the candidate fix |

---

## 22. Measured results

| What | Result |
|---|---|
| Concurrency gate (builds #2, #8–#12) | 100 created / 4,900 sold out / 0 errors in 24–26 s |
| Surge on kind, 1,000 users, 200 admissions/s | booking-api 6 → 8 → 10 pods (max), queue-service 4 → 6, web 3 → 4; ~400 req/s; 4 failures in about 120,000 requests; booking p95 340 ms |
| Surge at 50 admissions/s (before OQ11) | 786 req/s, 4 failures in 234,998, booking p99 89 ms, but booking-api never scaled |
| Pre-scaling | booking-api to 6 ready pods in 13 s |
| Zero-downtime | 0 failed requests over two redeploys (2,830 probe requests); build #2 deploy: 3,892 ok, 0 failed |
| Rollback | a broken release caught at 9.1 % 5xx and rolled back on kind |
| Rollback through Jenkins (build #11) | `break_release.sh` push deployed `7af79f3`; verification measured 8.7 % 5xx (limit 2 %); every service rolled back to `2f77a2a`; build FAILED; `rollback_triggered` logged |
| Rejected model through Jenkins (build #10) | `ML_LABEL_NOISE=0.35`: recall 0.017, AUC 0.59 → gate failed; app deployed and verified with the unchanged champion; build UNSTABLE; `model_rejected` logged |
| ELK on kind | 371,000 documents from a surge; all 9 panels have data |
| Bot model (offline test split) | human FPR 0.008; bot and stealth recall 1.00; AUC 1.00 |
| Bot model (live Locust smoke) | 3.8 % of human attempts blocked; 100 % of bot attempts blocked (OQ4) |
| Pipeline duration | build #2 29 min (cold cache); ~13 min push-to-deployed with a warm cache |
| Peak memory (app + kind + Jenkins + ELK) | about 9.6 GiB |
| Local checks | `make check`: 241 unit and 83 infra test cases, coverage gates pass |

---

## 23. Known limitations

Be ready to name these honestly; each is a deliberate trade-off for a laptop-scale demo.

* **No real authentication.** Anyone can claim any `X-User-Id`. Bot defence relies on the
  queue, tokens, rate limits and the model.
* **Synthetic training data.** The model is near-perfect offline but flags some simulated
  humans live (OQ3, OQ4).
* **Single instances.** One Postgres (no replica or backups), one Redis (no persistence), one
  Elasticsearch node, one machine.
* **Vault simplifications.** One unseal key, root token stored in `~/.tatkalguard`, no TLS
  inside the Docker network. Production would use several key shares or cloud auto-unseal, and
  TLS.
* **Elasticsearch without security.** Fine locally, not on a shared network.
* **Simulator trust on the demo cluster.** `TRUST_SIM_CLIENT_IP` must be off anywhere real.
* **Rollback window.** Only failures found during verification roll back automatically.
* **ingress-nginx is retired upstream.** Pinned to its last release.
* **Docker socket in Jenkins.** Jenkins effectively controls the host's Docker.
* **Admission rate is fixed**, not adaptive to booking-api's health.

---

## 24. Current status and what is left

**Done:** M0–M16; M17 docs (runbook, demo script, traceability, this guide); the full pipeline
verified end to end on Jenkins (build #2: webhook → tests → multi-arch push → zero-downtime
deploy → verification → model promotion); the E2E flakiness fix (`777b7f0`); hardening (web
now read-only too, build #9); and both demos through Jenkins on 2026-12-11: the UNSTABLE
rejected-model build (#10) and the automatic rollback (#11), followed by a clean build of the
revert (#12, `2b1fd3e`, deployed and promoted). Jenkins history therefore already holds the builds the demo script points at.

**Left before 2026-12-16:**

1. Kibana and Jenkins screenshots into `docs/screenshots/` (OQ5). ELK was scaled to 0 during
   builds #10–#12, so their release events may not be in Kibana; with ELK up, repeat one demo
   (or the live demo will create fresh events).
2. Windows rehearsal following the runbook only.
3. Mac rehearsal deploying the exact image tags pushed from Windows (proves multi-arch).
4. Timed dry runs of [demo-script.md](demo-script.md), then the demo.
5. Housekeeping: rotate the Docker Hub and ngrok tokens that were pasted into chat sessions.

---

## 25. Questions you may be asked, with answers

**How do you guarantee a seat is never sold twice?**
One SQL statement picks the lowest free seat with `FOR UPDATE SKIP LOCKED`, marks it HELD and
inserts the booking, all in one transaction. A partial unique index rejects a second active
booking for the same seat even if the code had a bug. Every build proves it with 5,000
simultaneous requests on 100 seats: exactly 100 succeed, the seats are exactly 1–100.

**Why `SKIP LOCKED`?** Without it, all concurrent requests wait on the same "lowest free seat"
row and are processed one by one; some then wrongly see "sold out". With it, each transaction
skips rows locked by others and takes the next free seat.

**What happens if a user double-clicks or the network retries?** The same `Idempotency-Key`
returns the stored answer (same booking ID). A second request while the first is still running
gets 409 with `Retry-After: 1`. Reusing a key with a different body gets 422.

**What if payment succeeds but the response is lost?** booking-api retries with the same key
`booking:{id}`; payment-mock returns the original record, so the user is charged once. If
payment-mock is unreachable, the booking stays pending and the sweeper asks payment-mock later
whether it was paid, then confirms or releases the seat.

**How is the queue fair?** Users are ordered by Redis server time at the moment their join runs
inside Redis, and admitted from the front at a fixed rate by one leader pod. Retrying doesn't
help: joining is idempotent and keeps your position.

**Why does the bot check fail open?** Availability during a 10-minute window matters more than
blocking every bot; other layers (queue, tokens, rate limits) still slow bots down. It's a
conscious decision (R4).

**How does the ML model get to production?** Every build trains a challenger and runs a
quality gate on a held-out test set. If it passes, its image is pushed and, after the release is
verified, promoted to `:champion`. If it fails, the build keeps the champion, ships the app
anyway and is marked UNSTABLE.

**Why logistic regression?** Fast to train on every build, microsecond predictions within a
100 ms budget, deterministic, and explainable: each block lists the features that caused it.

**How do you achieve zero downtime?** New pods must pass readiness before old ones go
(`maxUnavailable: 0`), old pods stop receiving traffic before shutting down (`preStop`, graceful
shutdown), a PDB keeps one pod up, migrations are additive only. The Deploy stage probes the app
every 100 ms and fails on a single error.

**How does rollback work?** Verification runs real bookings, checks invariants, the model
version and the 5xx rate. If anything fails, Jenkins restores every Deployment's previous pod
template from Kubernetes' own ReplicaSet history, which brings back the old image and the old
config together, then records and logs the rollback.

**Why pre-scale if you have an HPA?** The HPA reacts to CPU after it rises, and pods take time
to start. The Tatkal rush is predictable, so CronJobs raise the minimum 5 minutes before
opening (in IST, whatever the server's time zone) and the HPA handles anything beyond.

**Where are the secrets?** In Vault. Jenkins and Ansible log in with read-only AppRoles and get
short-lived tokens. Ansible writes Kubernetes Secrets; pods build connection strings from them.
Nothing secret is in git, and gitleaks checks every commit and the whole history.

**Why kind instead of Minikube?** Scriptable from a file in the repo, works the same on Windows
and Mac, no admin rights or tunnel for the Ingress, and the Jenkins container can reach it
through Docker's network.

**Why Ansible and not Helm?** The course requires Ansible; Ansible also handles Vault, Jobs and
rollback logic, so Helm would only duplicate the templating.

**Why multi-arch images?** The Windows PC is amd64 and the Mac is arm64; one tag must run on
both.

**What is innovative here?** The concurrency gate in CI, the ML quality gate with
champion/challenger promotion using Docker Hub as the model registry, time-zone-aware
pre-scaling, invariant-based verification with automatic rollback that restores app, model and
config together, and the detector-accuracy panel built from simulation labels.

**What would you change for real production?** Real authentication, a managed database with
replicas and backups, Redis persistence or a cluster, Vault with TLS and auto-unseal, secured
Elasticsearch, training on real labelled traffic, canary releases, autoscaling on queue length.

---

## 26. Cheat sheet

### 26.1 Ports

| Port | What |
|---|---|
| 8088 | kind Ingress: app `/`, Kibana `/kibana/` |
| 8090 | Jenkins |
| 8200 | Vault (loopback only) |
| 16443 | kind API server |
| 8080 / 18000 | Compose app / Compose booking-api |
| 55432 / 56379 | Compose test Postgres / Redis |
| 5601 / 9200 | Compose Kibana / Elasticsearch |

### 26.2 Everyday commands

| Task | Command |
|---|---|
| Fast checks | `make check` |
| Everything CI runs before Push | `make ci` |
| Start Jenkins and Vault | `make infra-up` (`REGISTRY` comes from `~/.tatkalguard/infra.env`) |
| Unseal Vault | `bash infra/vault/unseal.sh` |
| Webhook tunnel | `bash scripts/dev/tunnel.sh` |
| Create the cluster | `make cluster-up` |
| Release | `git push origin main` |
| Deploy by hand | `bash scripts/ci/deploy-zero-downtime.sh` |
| Re-apply data stores / add-ons | `TG_BOOTSTRAP=1 bash scripts/ci/deploy.sh` |
| Verify / roll back by hand | `bash scripts/ci/verify.sh` / `bash scripts/ci/rollback.sh` |
| Current release | `k -n tatkalguard get cm tatkalguard-release -o jsonpath='{.data}'` |
| Pods / autoscalers | `k -n tatkalguard get pods` / `k -n tatkalguard get hpa -w` |
| Demo train on the cluster | `bash scripts/demo/seed_cluster.sh` |
| Surge demo | `bash scripts/demo/surge.sh` |
| Rollback demo | `bash scripts/demo/break_release.sh`, push; then `--undo`, push |
| Local app without Kubernetes | `make ml-train build` then `make up` (`make down` to stop) |
| Local app with ELK | `make elk-up` |

### 26.3 Where secrets live

| Secret | Location |
|---|---|
| Vault unseal key and root token | `~/.tatkalguard/vault-init.json` |
| Jenkins / Ansible AppRoles | `~/.tatkalguard/jenkins.env`, `~/.tatkalguard/ansible.env` |
| Jenkins admin password | `~/.tatkalguard/jenkins-admin.env` |
| ngrok token | `~/.tatkalguard/ngrok.env` |
| Jenkins image registry (not secret) | `~/.tatkalguard/infra.env` |
| Postgres, Redis, app keys, Docker Hub token | Vault `secret/tatkalguard/*` |
| Compose development values (not secret) | `deploy/compose/.env.example` |
