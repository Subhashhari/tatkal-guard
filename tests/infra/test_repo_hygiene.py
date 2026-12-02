"""Repository hygiene rules (plan M0)."""

from __future__ import annotations

import re

import pytest
from _repo import ROOT, git_modes, shell_scripts

pytestmark = pytest.mark.infra


def _first_statement(lines: list[str]) -> str:
    body = lines[1:] if lines and lines[0].startswith("#!") else lines
    for line in body:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return stripped
    return ""


def test_scripts_exist() -> None:
    assert shell_scripts(), "expected tracked shell scripts"


def test_scripts_are_executable_in_git() -> None:
    modes = git_modes("*.sh")
    bad = [p for p, mode in modes.items() if mode != "100755"]
    assert not bad, f"add the executable bit with `git add --chmod=+x`: {bad}"


def test_scripts_start_with_strict_mode() -> None:
    bad = []
    for script in shell_scripts():
        lines = script.read_text(encoding="utf-8").splitlines()
        if not lines or not lines[0].startswith("#!"):
            bad.append(f"{script.relative_to(ROOT)}: missing shebang")
        elif _first_statement(lines) != "set -euo pipefail":
            bad.append(f"{script.relative_to(ROOT)}: first statement is not `set -euo pipefail`")
    assert not bad, "\n".join(bad)


def test_versions_env_is_pinned() -> None:
    text = (ROOT / "deploy" / "versions.env").read_text(encoding="utf-8")
    entries = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    assert entries
    for line in entries:
        assert re.fullmatch(r"[A-Z][A-Z0-9_]*=\S+", line), f"malformed line: {line!r}"
        name, value = line.split("=", 1)
        assert "latest" not in value.lower(), f"{name} must not use a 'latest' tag"
        if name.endswith("_IMAGE"):
            assert ":" in value, f"{name} must carry an explicit tag"
