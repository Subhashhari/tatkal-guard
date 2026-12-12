"""Shared fixtures helpers for bot-detector tests: a real (small) trained model and fakes."""

from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from bot_detector.container import Container, assemble
from bot_detector.settings import BotSettings
from tatkal_botfeatures import RateStats
from tatkal_common.clock import FixedClock
from tatkal_ml.gate import Gates
from tatkal_ml.pipeline import run

ROOT = Path(__file__).resolve().parents[4]


def train_small_model(out: Path, sha: str = "fixture1") -> Path:
    gates = replace(Gates.load(ROOT / "ml" / "gates.yaml"), n_humans=3000, n_bots=1000)
    run(gates, out, sha, 0.0)
    return out


def copy_model(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("model.joblib", "metadata.json"):
        shutil.copy(src / name, dst / name)


class FakeRateCounter:
    def __init__(self, stats: RateStats | None = None) -> None:
        self.stats = stats or RateStats(ip_req_10s=1, ip_req_60s=3, ip_distinct_users_60s=1)
        self.calls: list[tuple[str, str, datetime]] = []

    async def record_and_get(self, client_ip: str, user_id: str, now: datetime) -> RateStats:
        self.calls.append((client_ip, user_id, now))
        return self.stats


def make_container(model_dir: Path, rates: FakeRateCounter | None = None) -> Container:
    async def redis_ready() -> bool:
        return True

    settings = BotSettings(MODEL_DIR=str(model_dir), VERSION="svc1", RUN_BACKGROUND=False)
    return assemble(settings, rates or FakeRateCounter(), FixedClock(), redis_ready)
