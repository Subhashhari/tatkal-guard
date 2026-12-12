# Rubric traceability

Where each course requirement is implemented, how to see it working, and the current evidence.
Row numbers (R1–R17) are referenced from [demo-script.md](demo-script.md). The source table is
plan.md Appendix A.

Status values:
* **Verified**: shown working end to end, with the result noted.
* **Verified (parts)**: the pieces work, but the full Jenkins-driven run is still pending.
* **Pending**: not yet shown.

## Core requirements

| # | Requirement | Implemented in | Demo step | Status |
|---|---|---|---|---|
| R1 | Version control with Git and GitHub | this repository; one commit per milestone on `main` | 1 | Verified: M0–M16 pushed to GitHub |
| R2 | Jenkins with *GitHub hook trigger for GITScm polling* | [infra/jenkins/jobs.groovy](../infra/jenkins/jobs.groovy) (`githubPush()`), [scripts/dev/tunnel.sh](../scripts/dev/tunnel.sh) (ngrok container) | 2 | Verified: `git push` → GitHub webhook → "Started by GitHub push" (builds #1, #2) |
| R3 | Jenkins pipeline fetches and builds the code | [Jenkinsfile](../Jenkinsfile), one script per stage in [scripts/ci/](../scripts/ci/), Jenkins configured as code ([infra/jenkins/casc.yaml](../infra/jenkins/casc.yaml)) | 2, 3 | Verified: build #2 green in 29 min (first run without a registry cache) |
| R4 | Automated tests | unit (`make test-unit`, coverage gate 85 %), integration, E2E, concurrency gate, ML quality gate; JUnit and coverage published in Jenkins | 3 | Verified: `make check` and every suite green |
| R5 | Push images to Docker Hub | [scripts/ci/push.sh](../scripts/ci/push.sh): multi-arch (`linux/amd64`, `linux/arm64`), tags = commit SHA, credentials from Vault | 8 | Verified: `docker.io/subhashh2005/tatkalguard-*:dbfd3b3`, both platforms in every manifest |
| R6 | Deploy to the target system | Ansible [deploy.yml](../deploy/ansible/playbooks/deploy.yml) → kind cluster, app at http://localhost:8088 | 6, 7 | Verified on kind (M13) |
| R7 | Changes visible on refresh | rolling update; footer shows `Release <sha>`; [zero_downtime_probe.sh](../scripts/demo/zero_downtime_probe.sh) | 7 | Verified on kind: 2,830 probe requests, 0 failed |
| R8 | Docker and Docker Compose | a Dockerfile per service; [deploy/compose/](../deploy/compose/) stacks for dev, integration, E2E, the concurrency gate and ELK | 3 | Verified (M4–M11) |
| R9 | Ansible playbooks | [deploy/ansible/playbooks/](../deploy/ansible/playbooks/): bootstrap, deploy, verify, rollback, event, observability | 5, 7, 10 | Verified on kind (deploy, verify, rollback) |
| R10 | Kubernetes orchestration and scaling | generic [app_service](../deploy/ansible/roles/app_service/) role (Deployment, Service, PDB, HPA); [prescale](../deploy/ansible/roles/prescale/) CronJobs | 11 | Verified on kind (M14) |
| R11 | ELK: logs → Kibana dashboard | Filebeat → Logstash → Elasticsearch → Kibana; [observability/](../observability/), roles `elasticsearch`, `logstash`, `kibana`, `filebeat`, `kibana_dashboards` | 12 | Verified on Compose (M11) and on kind (M15): 371,000 documents from a 1,000-user surge, `check_dashboard_data.py` passes for all 9 panels. Screenshots pending (OQ5) |

## Advanced features

| # | Requirement | Implemented in | Demo step | Status |
|---|---|---|---|---|
| R12 | Vault for secrets | [infra/vault/](../infra/vault/) (init, unseal, KV v2, read-only AppRoles for Jenkins and Ansible); Ansible `vault_secrets` role → Kubernetes Secrets; `push.sh` reads Docker Hub credentials | 4 | Verified (M12–M13) |
| R13 | Ansible roles | 17 roles in [deploy/ansible/roles/](../deploy/ansible/roles/), including the generic `app_service`, `rollback_service`, `prescale`, `ops_job` | 5 | Verified |
| R14 | Kubernetes HPA | `autoscaling/v2` HPAs on CPU (60 %) for all five services | 11 | Verified on kind under 1,000 users at 200 admissions/s: booking-api 6 → 8 and 8 → 10 (max) beyond its pre-scaled minimum, queue-service 4 → 6, web 3 → 4; 4 failures in 120,000 requests |
| R15 | Live patching (zero-downtime updates) | `RollingUpdate` with `maxUnavailable: 0`, `maxSurge: 1`; readiness probes; `preStop` sleep; PDB `minAvailable: 1`; expand/contract migrations | 7 | Verified on kind: 0 failed requests across two redeploys |

## Innovation and domain-specific work

| # | Requirement | Implemented in | Demo step | Status |
|---|---|---|---|---|
| R16 | Innovation | **Concurrency gate**: 5,000 simultaneous requests on 100 seats must give exactly 100 bookings ([tests/concurrency/](../tests/concurrency/)).<br>**ML quality gate** ([ml/gates.yaml](../ml/gates.yaml)).<br>**Time-zone-aware pre-scaling** (CronJobs in Asia/Kolkata).<br>**Invariant-based post-deploy verification with automatic rollback** ([verify_release.py](../tools/ops/src/tatkal_ops/verify_release.py), [rollback.yml](../deploy/ansible/playbooks/rollback.yml)).<br>**Detector-accuracy panel** from simulation labels. | 3, 8, 10, 11, 12 | Verified: gate 100 created / 4,900 sold out / 0 5xx in 24 s (build #2); pre-scale to 6 pods in 13 s; verification passed in build #2; a broken release caught at 9.1 % 5xx and rolled back on kind; through Jenkins (build #11, `break_release.sh` push): verification measured 8.7 % 5xx and every service rolled back automatically to the previous release, build FAILED, `rollback_triggered` logged |
| R17 | Domain-specific: MLOps and DevSecOps | **MLOps**: retrain on every build, quality gate, champion/challenger promotion with Docker Hub as the model registry ([promote-model.sh](../scripts/ci/promote-model.sh)), model version recorded per release and restored on rollback.<br>**DevSecOps**: Vault, gitleaks, Trivy, non-root containers with read-only root filesystems, bot defence. | 3, 4, 8, 9 | Verified: build #2 promoted model dbfd3b3 to `:champion` on Docker Hub (`model_promoted`); gitleaks and Trivy gates pass; UNSTABLE path verified in Jenkins (build #10, `ML_LABEL_NOISE=0.35`): gate failed, app deployed with the unchanged champion, build UNSTABLE, `model_rejected` logged; web now also runs with a read-only root filesystem |

## What is still pending

| Item | Needs | Rows |
|---|---|---|
| Kibana screenshots in `docs/screenshots/` | a person with a browser | R11 |
| Rehearsal on the Apple Silicon Mac | the Mac | all |
