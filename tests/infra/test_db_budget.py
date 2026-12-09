"""Postgres connection budget on Kubernetes (M17 hardening).

With every database client at its HPA maximum and every pool full, the cluster must stay below
Postgres' max_connections. The 200/s surge run broke this (8 booking-api pods x 2 workers x 30
connections > 300): Postgres refused clients, missed its 1 s probe and was restarted mid-surge.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from _repo import ROOT
from k8s_render import group_vars, render

pytestmark = pytest.mark.infra

# Room for the migration Job, verification/ops Jobs and a person with psql.
HEADROOM = 30
# Defaults in services/booking-api/src/booking_api/settings.py.
DEFAULT_POOL, DEFAULT_OVERFLOW = 20, 10


def _dockerfile_workers(service: str) -> int:
    text = (ROOT / "services" / service / "Dockerfile").read_text(encoding="utf-8")
    match = re.search(r"UVICORN_WORKERS=(\d+)", text)
    return int(match.group(1)) if match else 1


def _postgres_container() -> dict[str, Any]:
    docs = render("postgres", "postgres.yaml.j2")
    (statefulset,) = (d for d in docs if d["kind"] == "StatefulSet")
    container: dict[str, Any] = statefulset["spec"]["template"]["spec"]["containers"][0]
    return container


def _max_connections() -> int:
    args = " ".join(_postgres_container().get("args", []))
    match = re.search(r"max_connections=(\d+)", args)
    return int(match.group(1)) if match else 100  # Postgres default


def _worst_case_connections() -> dict[str, int]:
    usage = {}
    for name, svc in group_vars()["services"].items():
        env = svc.get("env", {})
        if "DATABASE_URL" not in env:
            continue
        workers = int(env.get("UVICORN_WORKERS", _dockerfile_workers(name)))
        per_worker = int(env.get("DB_POOL_SIZE", DEFAULT_POOL)) + int(
            env.get("DB_MAX_OVERFLOW", DEFAULT_OVERFLOW)
        )
        usage[name] = svc["hpa"]["max"] * workers * per_worker
    return usage


def test_database_clients_are_found() -> None:
    assert "booking-api" in _worst_case_connections()


def test_pools_fit_postgres_max_connections() -> None:
    usage = _worst_case_connections()
    limit = _max_connections() - HEADROOM
    assert sum(usage.values()) <= limit, f"worst case {usage} exceeds {limit} connections"


def test_postgres_probes_tolerate_load() -> None:
    liveness = _postgres_container()["livenessProbe"]
    assert liveness.get("timeoutSeconds", 1) >= 5
    assert liveness.get("timeoutSeconds", 1) * liveness.get("failureThreshold", 3) >= 30
