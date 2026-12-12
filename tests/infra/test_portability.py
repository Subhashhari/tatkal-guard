"""Portability rules from plan §0.1 (bash 3.2 / BSD userland, make 3.81, LF, multi-arch)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from _repo import ROOT, git_ls_files, shell_scripts, tracked_text_files

pytestmark = pytest.mark.infra

BANNED_SHELL = {
    r"\bdeclare\s+-A\b": "declare -A (bash 4 only)",
    r"\bmapfile\b": "mapfile (bash 4 only)",
    r"\breadarray\b": "readarray (bash 4 only)",
    r"\$\{[A-Za-z_][A-Za-z0-9_]*(,,|\^\^)\}": "case-conversion expansion (bash 4 only)",
    r"\bsed\s+-i\b": "sed -i (differs between GNU and BSD)",
    r"\breadlink\s+-f\b": "readlink -f (GNU only)",
    r"\bgrep\s+(-[A-Za-z]*P|--perl-regexp)\b": "grep -P (GNU only)",
    r"\bdate\s+(-[A-Za-z]*d\b|--date)": "date -d (GNU only)",
    r"\bstat\s+-c\b": "stat -c (GNU only)",
    r"\brealpath\s+--relative-to\b": "realpath --relative-to (GNU only)",
}

BANNED_MAKE = {
    r"^\s*\.ONESHELL\s*:": ".ONESHELL",
    r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*!=": "!= assignment",
    r"\$\(file\s": "$(file ...)",
    r"^\s*undefine\b": "undefine",
    r"\.RECIPEPREFIX": ".RECIPEPREFIX",
}


def _code_lines(path: Path) -> list[tuple[int, str]]:
    result = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip().startswith(("#", "//")):
            continue
        result.append((n, line))
    return result


def test_no_crlf_in_tracked_text_files() -> None:
    bad = [str(p.relative_to(ROOT)) for p in tracked_text_files() if b"\r\n" in p.read_bytes()]
    assert not bad, f"CRLF line endings found: {bad}"


def test_gitattributes_enforces_lf() -> None:
    lines = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "* text=auto eol=lf" in lines


def test_shell_scripts_are_bash32_and_bsd_compatible() -> None:
    """Rule 2 covers host-run scripts (scripts/**); in-container scripts (e.g. the Jenkins
    entrypoint) run on GNU/Linux."""
    bad = []
    for script in (s for s in shell_scripts() if s.relative_to(ROOT).parts[0] == "scripts"):
        for n, line in _code_lines(script):
            for pattern, why in BANNED_SHELL.items():
                if re.search(pattern, line):
                    bad.append(f"{script.relative_to(ROOT)}:{n}: {why}")
    assert not bad, "\n".join(bad)


def test_makefile_is_make381_compatible() -> None:
    bad = []
    for n, line in _code_lines(ROOT / "Makefile"):
        for pattern, why in BANNED_MAKE.items():
            if re.search(pattern, line):
                bad.append(f"Makefile:{n}: {why}")
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("name", ["Makefile", "Jenkinsfile"])
def test_scripts_invoked_with_bash(name: str) -> None:
    path = ROOT / name
    if not path.exists():
        pytest.skip(f"{name} does not exist yet")
    bad = []
    for n, line in _code_lines(path):
        for m in re.finditer(r"scripts/[\w./-]+\.sh", line):
            before = line[: m.start()].rstrip()
            if not before.endswith("bash"):
                bad.append(f"{name}:{n}: {line.strip()}")
    assert not bad, "invoke scripts as `bash scripts/...`:\n" + "\n".join(bad)


DOWNLOAD = re.compile(r"\b(curl|wget)\b|^\s*ADD\s+https?://", re.MULTILINE)


def test_dockerfile_downloads_use_targetarch() -> None:
    bad = []
    for rel in git_ls_files("*Dockerfile*"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        # HEALTHCHECK/CMD probes (e.g. wget to localhost) are not downloads.
        build_text = "\n".join(
            ln for ln in text.splitlines() if not ln.lstrip().startswith(("HEALTHCHECK", "CMD"))
        )
        if DOWNLOAD.search(build_text) and "TARGETARCH" not in text:
            bad.append(f"{rel}: downloads binaries without TARGETARCH")
        if re.search(r"linux[-_]amd64|x86_64", text) and "TARGETARCH" not in text:
            bad.append(f"{rel}: hard-codes amd64")
    assert not bad, "\n".join(bad)


def _bind_mounts(service: dict[str, Any]) -> list[str]:
    found = []
    for vol in service.get("volumes", []) or []:
        if isinstance(vol, str):
            source = vol.split(":", 1)[0]
            if source.startswith((".", "/", "~", "$")):
                found.append(source)
        elif isinstance(vol, dict) and vol.get("type") == "bind":
            found.append(str(vol.get("source")))
    return found


def test_ci_compose_files_have_no_bind_mounts() -> None:
    bad = []
    for rel in git_ls_files("deploy/compose/*.yml", "deploy/compose/*.yaml"):
        if Path(rel).name == "docker-compose.elk.yml":
            continue
        doc = yaml.safe_load((ROOT / rel).read_text(encoding="utf-8")) or {}
        for name, svc in (doc.get("services") or {}).items():
            for src in _bind_mounts(svc or {}):
                if src != "/var/run/docker.sock":
                    bad.append(f"{rel}: service {name} bind-mounts {src}")
    assert not bad, "\n".join(bad)
