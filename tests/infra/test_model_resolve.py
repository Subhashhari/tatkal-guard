"""scripts/ci/model-resolve.sh with a stub docker on PATH (plan M5)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from _repo import ROOT

pytestmark = pytest.mark.infra

BASH = shutil.which("bash")


def _stub(tmp_path: Path, pull_rc: int, label: str) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "docker"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'echo "docker $*" >> "$STUB_LOG"\n'
        'case "$1" in\n'
        f"  pull) exit {pull_rc} ;;\n"
        f"  image) printf '%s\\n' '{label}' ;;\n"
        "esac\n",
        encoding="utf-8",
        newline="\n",
    )
    stub.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(tmp_path / "log"),
        "REGISTRY": "docker.io/example",
    }


def _run(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    if BASH is None:
        pytest.skip("bash not available")
    return subprocess.run(
        [BASH, "scripts/ci/model-resolve.sh"], cwd=ROOT, env=env, capture_output=True, text=True
    )


def test_prints_champion_version(tmp_path: Path) -> None:
    env = _stub(tmp_path, 0, "a1b2c3d")
    result = _run(env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "a1b2c3d"
    log = (tmp_path / "log").read_text().splitlines()
    assert log[0] == "docker pull -q docker.io/example/tatkalguard-bot-model:champion"


def test_exit_3_when_no_champion(tmp_path: Path) -> None:
    result = _run(_stub(tmp_path, 1, "unused"))
    assert result.returncode == 3
    assert "no champion" in result.stderr


def test_exit_3_when_label_missing(tmp_path: Path) -> None:
    result = _run(_stub(tmp_path, 0, "<no value>"))
    assert result.returncode == 3
