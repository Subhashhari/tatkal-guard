"""Locust entry point (plan M10): HumanUser, NaiveBotUser, StealthBotUser.

    locust -f simulator/src/tatkal_sim/locustfile.py --host http://localhost:8080

Environment: TARGET_TRAIN_ID (else the first open train with seats), HUMAN_WEIGHT (8),
NAIVE_BOT_WEIGHT (1), STEALTH_BOT_WEIGHT (1), SIM_SEED, SIM_REPORT (path for a JSON summary of
outcomes per profile, written when Locust quits).
"""

from __future__ import annotations

import json
import os
import threading
from collections import Counter
from pathlib import Path
from typing import Any

import gevent
import numpy as np
from locust import HttpUser, events, task
from tatkal_behavior import Profile, sample_think_time_s

from tatkal_sim.flows import EXPECTED_STATUSES, BookingFlow
from tatkal_sim.identity import new_identity

_lock = threading.Lock()
OUTCOMES: Counter[str] = Counter()
_seed = os.environ.get("SIM_SEED")
_rng_seq = np.random.SeedSequence(int(_seed) if _seed else None)


def _new_rng() -> np.random.Generator:
    with _lock:
        return np.random.default_rng(_rng_seq.spawn(1)[0])


class LocustHttp:
    """Adapts Locust's HttpSession to the flow's Http port; expected statuses are successes."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def request(
        self, method: str, path: str, *, name: str, headers: dict[str, str], json: Any = None
    ) -> tuple[int, dict[str, Any]]:
        with self._client.request(
            method, path, name=name, headers=headers, json=json, catch_response=True
        ) as resp:
            try:
                body = resp.json()
            except Exception:
                body = {}
            if resp.status_code in EXPECTED_STATUSES:
                resp.success()
            else:
                resp.failure(f"unexpected status {resp.status_code}")
            return int(resp.status_code), body if isinstance(body, dict) else {}


def pick_train(client: Any) -> str | None:
    target = os.environ.get("TARGET_TRAIN_ID")
    if target:
        return target
    resp = client.get("/api/booking/v1/trains", name="booking:trains")
    if resp.status_code != 200:
        return None
    open_trains = [t for t in resp.json() if t["is_open"] and t["seats_left"] > 0]
    return open_trains[0]["id"] if open_trains else None


class _SimUser(HttpUser):
    abstract = True
    profile = Profile.HUMAN

    def on_start(self) -> None:
        self.rng = _new_rng()
        self.http = LocustHttp(self.client)
        self.flow: BookingFlow | None = None

    def wait_time(self) -> float:
        return 0.0  # pacing comes from the flow's own think times

    @task
    def run_flow(self) -> None:
        if self.flow is None:
            train = pick_train(self.client)
            if train is None:
                self._sleep(2.0)
                return
            self.flow = BookingFlow(new_identity(self.profile, self.rng), train, self.rng)
        wait = self.flow.step(self.http)
        if self.flow.done and self.flow.outcome is not None:
            with _lock:
                OUTCOMES[f"{self.profile.value}:{self.flow.outcome.value}"] += 1
            self.flow = None  # next task: a new identity tries again
            wait = sample_think_time_s(self.profile, self.rng) * 5
        self._sleep(wait)

    def _sleep(self, seconds: float) -> None:
        if seconds > 0:
            gevent.sleep(seconds)


class HumanUser(_SimUser):
    weight = int(os.environ.get("HUMAN_WEIGHT", "8"))
    profile = Profile.HUMAN


class NaiveBotUser(_SimUser):
    weight = int(os.environ.get("NAIVE_BOT_WEIGHT", "1"))
    profile = Profile.NAIVE_BOT


class StealthBotUser(_SimUser):
    weight = int(os.environ.get("STEALTH_BOT_WEIGHT", "1"))
    profile = Profile.STEALTH_BOT


@events.quitting.add_listener  # type: ignore[untyped-decorator]
def _write_report(environment: Any, **_: Any) -> None:
    path = os.environ.get("SIM_REPORT")
    if not path:
        return
    stats = environment.stats.total
    report = {
        "requests": stats.num_requests,
        "failures": stats.num_failures,
        "failure_ratio": (stats.num_failures / stats.num_requests) if stats.num_requests else 0,
        "outcomes": dict(sorted(OUTCOMES.items())),
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(report, indent=2) + "\n")
