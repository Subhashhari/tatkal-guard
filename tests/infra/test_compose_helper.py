"""scripts/ci/lib/compose.sh in host and container mode, with a stub docker on PATH (plan §6.7)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from _repo import ROOT

pytestmark = pytest.mark.infra

BASH = shutil.which("bash")
STUB = """#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
"""


def _run(tmp_path: Path, script: str, **env: str) -> tuple[str, list[str]]:
    if BASH is None:
        pytest.skip("bash not available")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "docker"
    stub.write_text(STUB, encoding="utf-8", newline="\n")
    stub.chmod(0o755)
    log = tmp_path / "docker.log"
    full_env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(log),
        **env,
    }
    out = subprocess.run(
        [BASH, "-c", f". scripts/ci/lib/compose.sh\n{script}"],
        cwd=ROOT,
        env=full_env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    calls = log.read_text().splitlines() if log.exists() else []
    return out, calls


def test_host_mode_exports_localhost_endpoints(tmp_path: Path) -> None:
    out, calls = _run(
        tmp_path,
        'tg_compose_up proj a.yml b.yml\necho "$DATABASE_URL|$BOOKING_URL|$WEB_URL"',
        TG_IN_CONTAINER="0",
    )
    assert out.strip() == (
        "postgresql+asyncpg://tatkal:tatkal@localhost:55432/tatkal|"
        "http://localhost:18000|http://localhost:8080"
    )
    assert len(calls) == 1
    assert calls[0].startswith("docker compose -p proj --env-file ")
    assert calls[0].endswith("-f a.yml -f b.yml up -d --wait")


def test_container_mode_connects_network_and_uses_service_names(tmp_path: Path) -> None:
    out, calls = _run(
        tmp_path,
        'tg_compose_up proj a.yml\necho "$DATABASE_URL|$BOOKING_URL|$REDIS_URL"\n'
        "tg_compose_down proj",
        TG_IN_CONTAINER="1",
        TG_SELF_CONTAINER="tg-jenkins",
    )
    assert out.strip() == (
        "postgresql+asyncpg://tatkal:tatkal@postgres:5432/tatkal|"
        "http://booking-api:8000|redis://redis:6379/0"
    )
    assert calls[1] == "docker network connect proj_default tg-jenkins"
    assert calls[2] == "docker network disconnect proj_default tg-jenkins"
    assert calls[3] == "docker compose -p proj down -v --remove-orphans"


def test_host_mode_down_does_not_touch_networks(tmp_path: Path) -> None:
    _, calls = _run(tmp_path, "tg_compose_down proj", TG_IN_CONTAINER="0")
    assert calls == ["docker compose -p proj down -v --remove-orphans"]
