"""Quality gate: a model is released only if it meets every threshold in ml/gates.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tatkal_ml.evaluate import Metrics


@dataclass(frozen=True)
class Gates:
    max_human_fpr: float
    min_bot_recall: float
    min_roc_auc: float
    min_stealth_recall: float
    threshold_target_fpr: float
    n_humans: int
    n_bots: int
    seed: int
    stealth_share: float = 0.4

    @classmethod
    def load(cls, path: Path) -> Gates:
        data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(**data)


@dataclass(frozen=True)
class GateResult:
    passed: bool
    failures: list[str] = field(default_factory=list)


def check(metrics: Metrics, gates: Gates) -> GateResult:
    failures = []
    if metrics.human_fpr > gates.max_human_fpr:
        failures.append(f"human_fpr {metrics.human_fpr:.4f} > max {gates.max_human_fpr}")
    if metrics.bot_recall < gates.min_bot_recall:
        failures.append(f"bot_recall {metrics.bot_recall:.4f} < min {gates.min_bot_recall}")
    if metrics.roc_auc < gates.min_roc_auc:
        failures.append(f"roc_auc {metrics.roc_auc:.4f} < min {gates.min_roc_auc}")
    if metrics.stealth_recall < gates.min_stealth_recall:
        failures.append(
            f"stealth_recall {metrics.stealth_recall:.4f} < min {gates.min_stealth_recall}"
        )
    return GateResult(passed=not failures, failures=failures)
