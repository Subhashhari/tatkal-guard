"""The README and docs only reference things that exist (plan M17: no undocumented steps)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from _repo import ROOT

pytestmark = pytest.mark.infra

DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
REQUIRED = ["runbook.md", "demo-script.md", "rubric-traceability.md", "open-questions.md"]

SCRIPT_RE = re.compile(r"(?<![\w/.-])((?:scripts|infra)/[\w./-]+\.sh)\b")
# `make` at the start of a command (so `apt install -y make git` is not a make call).
MAKE_RE = re.compile(r"(?:^|&&|;)[ \t]*make ([a-z][\w-]*(?: [a-z][\w-]*)*)", flags=re.MULTILINE)
LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", flags=re.DOTALL)
INLINE_RE = re.compile(r"`([^`\n]+)`")


def _ids(paths: list[Path]) -> list[str]:
    return [str(p.relative_to(ROOT)) for p in paths]


def _make_targets() -> set[str]:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    return set(re.findall(r"^([a-z][\w-]*):", text, flags=re.MULTILINE))


def _code(text: str) -> str:
    """Fenced code blocks and inline code spans: the places where commands appear."""
    blocks = FENCE_RE.findall(text)
    prose = FENCE_RE.sub("", text)
    return "\n".join(blocks + INLINE_RE.findall(prose))


def test_required_docs_exist() -> None:
    missing = [name for name in REQUIRED if not (ROOT / "docs" / name).is_file()]
    assert not missing


@pytest.mark.parametrize("doc", DOCS, ids=_ids(DOCS))
def test_referenced_scripts_exist(doc: Path) -> None:
    refs = set(SCRIPT_RE.findall(doc.read_text(encoding="utf-8")))
    missing = sorted(r for r in refs if not (ROOT / r).is_file())
    assert not missing, f"{doc.name} references missing scripts: {missing}"


@pytest.mark.parametrize("doc", DOCS, ids=_ids(DOCS))
def test_referenced_make_targets_exist(doc: Path) -> None:
    code = _code(doc.read_text(encoding="utf-8"))
    used = {word for m in MAKE_RE.finditer(code) for word in m.group(1).split()}
    unknown = sorted(used - _make_targets())
    assert not unknown, f"{doc.name} uses unknown make targets: {unknown}"


@pytest.mark.parametrize("doc", DOCS, ids=_ids(DOCS))
def test_relative_links_resolve(doc: Path) -> None:
    broken = []
    for target in LINK_RE.findall(doc.read_text(encoding="utf-8")):
        if "://" in target or target.startswith("mailto:"):
            continue
        if not (doc.parent / target).resolve().exists():
            broken.append(target)
    assert not broken, f"{doc.name} has broken links: {broken}"
