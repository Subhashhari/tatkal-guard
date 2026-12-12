"""The domain layer must not import frameworks, drivers or outer layers (plan §4.1)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

DOMAIN = Path(__file__).resolve().parents[2] / "src" / "queue_service" / "domain"
FORBIDDEN_PREFIXES = (
    "fastapi",
    "starlette",
    "sqlalchemy",
    "asyncpg",
    "alembic",
    "redis",
    "httpx",
    "jwt",
    "pydantic_settings",
    "uvicorn",
    "queue_service.api",
    "queue_service.adapters",
    "queue_service.workers",
    "queue_service.main",
    "queue_service.container",
)
ALLOWED_COMMON = ("tatkal_common.clock", "tatkal_common.logging")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def test_domain_imports_are_clean() -> None:
    files = sorted(DOMAIN.glob("*.py"))
    assert files
    bad = []
    for path in files:
        for name in _imports(path):
            if name.startswith(FORBIDDEN_PREFIXES):
                bad.append(f"{path.name}: {name}")
            if name.startswith("tatkal_common") and not name.startswith(ALLOWED_COMMON):
                bad.append(f"{path.name}: {name} (only clock/logging allowed)")
    assert not bad, bad
