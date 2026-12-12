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
| M1 | Shared libraries | pending |
| M2 | Booking domain (pure) | pending |
| M3 | Booking persistence (PostgreSQL) | pending |
| M4 | Payment mock service | pending |
| M5 | ML pipeline and quality gate | pending |
| M6 | Bot-detector service | pending |
| M7 | Booking API HTTP layer | pending |
| M8 | Queue service | pending |
| M9 | Web UI, images, compose stack, E2E and concurrency gate | pending |
| M10 | Locust simulator | pending |
| M11 | Logging pipeline and Kibana dashboards (compose) | pending |
| M12 | Vault and Jenkins CI | pending |
| M13 | Kubernetes deployment with Ansible | pending |
| M14 | Autoscaling and scheduled pre-scaling | pending |
| M15 | ELK on Kubernetes | pending |
| M16 | Post-deploy verification and automatic rollback | pending |
| M17 | Hardening, documentation and demo rehearsal | pending |
