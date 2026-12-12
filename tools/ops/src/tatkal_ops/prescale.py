"""Scheduled pre-scaling (plan M14): raise HPA minReplicas before a Tatkal window opens and lower
it back afterwards. Never lowers below each service's base minimum.

    python -m tatkal_ops.prescale --mode up|down --namespace tatkalguard \
        --config /config/targets.yaml

targets.yaml:
    targets:
      - {deployment: booking-api, base_min: 2, surge_min: 6}
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from tatkal_common.logging import configure_logging, get_logger
from tatkal_contracts.events import LogEvent


@dataclass(frozen=True)
class Target:
    deployment: str
    base_min: int
    surge_min: int

    def wanted_min(self, mode: str) -> int:
        return max(self.surge_min if mode == "up" else self.base_min, self.base_min)


@dataclass(frozen=True)
class Change:
    deployment: str
    min_replicas: int
    scaled_to: int | None


def load_targets(path: Path) -> list[Target]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [
        Target(str(t["deployment"]), int(t["base_min"]), int(t["surge_min"]))
        for t in data.get("targets", [])
    ]


def apply(
    mode: str, namespace: str, targets: list[Target], autoscaling: Any, apps: Any
) -> list[Change]:
    """Patch every HPA (idempotent). On 'up', also scale deployments that are below the new
    minimum straight away instead of waiting for the HPA's next sync."""
    if mode not in ("up", "down"):
        raise ValueError("mode must be 'up' or 'down'")
    log = get_logger(job="prescale", mode=mode)
    changes = []
    for t in targets:
        minimum = t.wanted_min(mode)
        autoscaling.patch_namespaced_horizontal_pod_autoscaler(
            t.deployment, namespace, {"spec": {"minReplicas": minimum}}
        )
        scaled_to = None
        if mode == "up":
            scale = apps.read_namespaced_deployment_scale(t.deployment, namespace)
            current = int(scale.spec.replicas or 0)
            if current < minimum:
                apps.patch_namespaced_deployment_scale(
                    t.deployment, namespace, {"spec": {"replicas": minimum}}
                )
                scaled_to = minimum
        log.info(
            LogEvent.PRESCALE_APPLIED.value,
            deployment=t.deployment,
            min_replicas=minimum,
            scaled_to=scaled_to,
        )
        changes.append(Change(t.deployment, minimum, scaled_to))
    return changes


def _kube_clients() -> tuple[Any, Any]:  # pragma: no cover - needs a cluster
    from kubernetes import client, config

    try:
        config.load_incluster_config()  # type: ignore[no-untyped-call]
    except config.ConfigException:
        config.load_kube_config()  # type: ignore[no-untyped-call]
    return client.AutoscalingV2Api(), client.AppsV1Api()


def main(
    argv: list[str] | None = None,
    clients: Callable[[], tuple[Any, Any]] = _kube_clients,
) -> int:
    parser = argparse.ArgumentParser(prog="tatkal_ops.prescale")
    parser.add_argument("--mode", choices=["up", "down"], required=True)
    parser.add_argument("--namespace", default="tatkalguard")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)
    configure_logging("ops-prescale", "ops", None)
    autoscaling, apps = clients()
    apply(args.mode, args.namespace, load_targets(args.config), autoscaling, apps)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
