"""The Jenkinsfile only calls scripts/ci/*.sh, and every script it calls exists (plan M12, D15)."""

from __future__ import annotations

import re

import pytest
from _repo import ROOT

pytestmark = pytest.mark.infra

JENKINSFILE = ROOT / "Jenkinsfile"
SH_STEP = re.compile(r"""\bsh\s*\(?\s*(?:script:\s*)?(["'])(?P<cmd>.*?)\1""")


def _commands() -> list[str]:
    return [m.group("cmd") for m in SH_STEP.finditer(JENKINSFILE.read_text(encoding="utf-8"))]


def test_every_sh_step_calls_a_ci_script() -> None:
    commands = _commands()
    assert commands, "no sh steps found"
    bad = []
    for cmd in commands:
        if cmd.startswith("git rev-parse"):
            continue  # reading the commit SHA is not a pipeline stage
        if not re.search(r"(^|\s)bash scripts/ci/[\w.-]+\.sh$", cmd):
            bad.append(cmd)
    assert not bad, f"sh steps must be `bash scripts/ci/<stage>.sh`: {bad}"


def test_referenced_scripts_exist() -> None:
    scripts = {m.group(1) for c in _commands() for m in re.finditer(r"(scripts/ci/[\w.-]+\.sh)", c)}
    assert scripts
    missing = [s for s in sorted(scripts) if not (ROOT / s).is_file()]
    assert not missing, missing


def test_ml_stage_implements_champion_fallback() -> None:
    text = JENKINSFILE.read_text(encoding="utf-8")
    assert "returnStatus: true" in text
    assert "unstable('Model gate failed: keeping champion model')" in text
    assert "scripts/ci/model-resolve.sh" in text
    assert "MODEL_STATUS = 'rejected'" in text
    assert "timeout(time: 60, unit: 'MINUTES')" in text
