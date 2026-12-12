"""Helpers shared by the infra test suite (repo paths and tracked-file listing)."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".joblib", ".ico", ".gz", ".zip"}


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def git_ls_files(*patterns: str) -> list[str]:
    out = _git("ls-files", "-z", "--", *patterns)
    return [p for p in out.decode().split("\0") if p and (ROOT / p).exists()]


def git_modes(*patterns: str) -> dict[str, str]:
    """Map tracked path -> git file mode (e.g. '100755')."""
    out = _git("ls-files", "-s", "-z", "--", *patterns)
    modes: dict[str, str] = {}
    for entry in out.decode().split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        modes[path] = meta.split()[0]
    return modes


def tracked_text_files() -> list[Path]:
    files = []
    for rel in git_ls_files():
        path = ROOT / rel
        if path.suffix.lower() in BINARY_SUFFIXES or not path.is_file():
            continue
        if b"\0" in path.read_bytes()[:8192]:
            continue
        files.append(path)
    return files


def shell_scripts() -> list[Path]:
    return [ROOT / p for p in git_ls_files("*.sh")]
