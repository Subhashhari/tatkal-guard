# TatkalGuard

A surge-proof, bot-resistant Tatkal-style train ticket booking system with a fully automated DevOps
pipeline (CSE 816 Software Production Engineering final project).

The full design and the build order are in [plan.md](plan.md).

## Quickstart

Windows users: run every command from a **WSL2 Ubuntu** shell, with the repo cloned inside the WSL
filesystem (for example `~/projects/tatkal-guard`). macOS users: use Terminal.

```bash
make doctor   # check prerequisites (plan §0.1)
make setup    # uv sync + pre-commit hooks
make check    # lint + typecheck + unit + infra tests
```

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
| M12 | Vault and Jenkins CI | done locally (GitHub webhook + Docker Hub push pending your accounts) |
| M13 | Kubernetes deployment with Ansible | done (live on kind: bootstrap, deploy, zero-downtime redeploy with 0 failed probes) |
| M14 | Autoscaling and scheduled pre-scaling | done live: prescale 6 pods in 13 s; 1,000-user surge (786 req/s, 0.002 % failures) scaled queue-service and web to max; booking-api capped by admission rate (OQ11) |
| M15 | ELK on Kubernetes | roles + static checks done; live run needs more memory (OQ9) |
| M16 | Post-deploy verification and automatic rollback | verify + rollback done live on kind (chaos release caught at 9.1 % 5xx, image + config restored); Jenkins-driven run pending (GitHub webhook) |
| M17 | Hardening, documentation and demo rehearsal | pending |
