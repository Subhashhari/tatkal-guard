"""Render the Ansible role templates outside Ansible (plan M13 infra tests).

Group vars and role defaults contain Jinja expressions; they are resolved with a native Jinja
environment so list/dict values stay structured. Only the filters the templates use are provided.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from _repo import ROOT
from jinja2 import Environment, StrictUndefined
from jinja2.nativetypes import NativeEnvironment

ANSIBLE = ROOT / "deploy" / "ansible"
ROLES = ANSIBLE / "roles"
GROUP_VARS = ANSIBLE / "inventory" / "group_vars" / "all"

BASE_VARS: dict[str, Any] = {
    "namespace": "tatkalguard",
    "obs_namespace": "observability",
    "registry": "docker.io/example",
    "image_tag": "abc1234",
    "model_tag": "def5678",
    "image_pull_policy": "Always",
    "postgres_image": "postgres:16.16-alpine",
    "redis_image": "redis:7.4.12-alpine",
    "k8s_context": "kind-tatkalguard",
    "rollout_timeout_s": 300,
    "simulator_flag": "true",
    "elastic_version": "8.19.26",
    "es_heap": "1g",
}


def _to_bool(value: Any) -> bool:
    return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes", "on")


def _filters(env: Environment) -> None:
    env.filters["to_json"] = lambda v: json.dumps(v)
    env.filters["bool"] = _to_bool
    env.filters["dict2items"] = lambda d: [{"key": k, "value": v} for k, v in d.items()]


def _resolve(value: Any, context: dict[str, Any]) -> Any:
    native = NativeEnvironment(undefined=StrictUndefined)
    _filters(native)
    for _ in range(5):
        if isinstance(value, str) and "{{" in value:
            value = native.from_string(value).render(**context)
        elif isinstance(value, dict):
            return {k: _resolve(v, context) for k, v in value.items()}
        elif isinstance(value, list):
            return [_resolve(v, context) for v in value]
        else:
            return value
    return value


def group_vars(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """services.yml + surge.yml resolved against BASE_VARS (plus overrides, e.g. simulator_flag)."""
    data = yaml.safe_load((GROUP_VARS / "services.yml").read_text())
    for extra_file in ("surge.yml", "observability.yml"):
        data.update(yaml.safe_load((GROUP_VARS / extra_file).read_text()))
    data = {k: v for k, v in data.items() if k not in BASE_VARS}  # BASE_VARS replace lookups
    context = {**BASE_VARS, **data, **(overrides or {})}
    return {**BASE_VARS, **{k: _resolve(v, context) for k, v in data.items()}}


def role_vars(role: str, extra: dict[str, Any]) -> dict[str, Any]:
    context = {**group_vars(extra), **extra}
    defaults_file = ROLES / role / "defaults" / "main.yml"
    if defaults_file.exists():
        defaults = yaml.safe_load(defaults_file.read_text()) or {}
        for key, value in defaults.items():  # defaults may reference earlier defaults
            if key not in extra:  # role defaults have the lowest precedence, as in Ansible
                context[key] = _resolve(value, context)
    return context


def render(role: str, template: str, extra: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    env = Environment(undefined=StrictUndefined, keep_trailing_newline=True)  # noqa: S701 - YAML
    _filters(env)
    text = (ROLES / role / "templates" / template).read_text()
    rendered = env.from_string(text).render(**role_vars(role, extra or {}))
    return [doc for doc in yaml.safe_load_all(rendered) if doc]


def all_rendered() -> Iterator[tuple[str, dict[str, Any]]]:
    """Every template of every role, app_service once per service."""
    services = group_vars()["services"]
    for role_dir in sorted(p for p in ROLES.iterdir() if (p / "templates").is_dir()):
        for template in sorted((role_dir / "templates").glob("*.j2")):
            if role_dir.name == "app_service":
                for name in services:
                    for doc in render(role_dir.name, template.name, {"app_name": name}):
                        yield f"{role_dir.name}/{template.name}[{name}]", doc
            else:
                for doc in render(role_dir.name, template.name):
                    yield f"{role_dir.name}/{template.name}", doc


def write_all(target: Path) -> list[Path]:
    paths = []
    for i, (label, doc) in enumerate(all_rendered()):
        path = target / f"{i:03d}-{label.replace('/', '_').replace('[', '_').rstrip(']')}.yaml"
        path.write_text(yaml.safe_dump(doc), encoding="utf-8")
        paths.append(path)
    return paths
