from __future__ import annotations

import numpy as np
import pytest
from tatkal_behavior import (
    Profile,
    sample_admission_age_ms,
    sample_rates,
    sample_telemetry,
    sample_think_time_s,
    sample_user_agent,
)
from tatkal_botfeatures import is_headless_ua

pytestmark = pytest.mark.unit

N = 10_000


def _median(values: list[float]) -> float:
    return float(np.median(np.asarray(values, dtype=float)))


def _within(value: float, target: float, tol: float = 0.15) -> bool:
    return abs(value - target) <= tol * target


@pytest.mark.parametrize("profile", list(Profile))
def test_samplers_are_deterministic_per_seed(profile: Profile) -> None:
    def draw(seed: int) -> list[object]:
        rng = np.random.default_rng(seed)
        return [
            sample_telemetry(profile, rng),
            sample_user_agent(profile, rng),
            sample_admission_age_ms(profile, rng),
            sample_rates(profile, rng),
            sample_think_time_s(profile, rng),
        ]

    assert draw(7) == draw(7)
    assert draw(7) != draw(8)


def test_human_medians_match_spec() -> None:
    rng = np.random.default_rng(1)
    samples = [sample_telemetry(Profile.HUMAN, rng) for _ in range(N)]
    assert _within(_median([s.form_fill_ms or 0 for s in samples]), 25_000)
    assert _within(_median([s.page_dwell_ms or 0 for s in samples]), 40_000)
    assert _within(_median([s.mouse_moves or 0 for s in samples]), 120)
    assert _within(_median([s.key_presses or 0 for s in samples]), 40)
    paste = sum(1 for s in samples if s.paste_used) / N
    assert 0.08 <= paste <= 0.12
    rates = [sample_rates(Profile.HUMAN, rng) for _ in range(N)]
    assert _within(_median([r.ip_req_60s for r in rates]), 4)
    assert {r.ip_distinct_users_60s for r in rates} <= {1, 2}


def test_naive_bot_ranges_match_spec() -> None:
    rng = np.random.default_rng(2)
    samples = [sample_telemetry(Profile.NAIVE_BOT, rng) for _ in range(N)]
    assert all(50 <= (s.form_fill_ms or 0) <= 400 for s in samples)
    assert all(s.mouse_moves == 0 for s in samples)
    assert all((s.key_presses or 0) <= 2 for s in samples)
    rates = [sample_rates(Profile.NAIVE_BOT, rng) for _ in range(N)]
    assert all(60 <= r.ip_req_60s <= 300 for r in rates)
    assert all(5 <= r.ip_distinct_users_60s <= 50 for r in rates)
    uas = [sample_user_agent(Profile.NAIVE_BOT, rng) for _ in range(N)]
    headless_share = sum(1 for ua in uas if is_headless_ua(ua)) / N
    assert _within(headless_share, 0.70)
    assert sum(1 for ua in uas if ua is None) > 0
    assert all(20 <= sample_admission_age_ms(Profile.NAIVE_BOT, rng) <= 500 for _ in range(100))


def test_stealth_bot_medians_match_spec() -> None:
    rng = np.random.default_rng(3)
    samples = [sample_telemetry(Profile.STEALTH_BOT, rng) for _ in range(N)]
    assert _within(_median([s.form_fill_ms or 0 for s in samples]), 3_000)
    assert _within(_median([s.mouse_moves or 0 for s in samples]), 15)
    rates = [sample_rates(Profile.STEALTH_BOT, rng) for _ in range(N)]
    assert all(15 <= r.ip_req_60s <= 60 for r in rates)
    assert all(3 <= r.ip_distinct_users_60s <= 15 for r in rates)
    assert all(not is_headless_ua(sample_user_agent(Profile.STEALTH_BOT, rng)) for _ in range(200))


def test_think_times() -> None:
    rng = np.random.default_rng(4)
    assert sample_think_time_s(Profile.NAIVE_BOT, rng) == 0.2
    assert all(1.0 <= sample_think_time_s(Profile.HUMAN, rng) <= 3.0 for _ in range(100))
    assert all(0.5 <= sample_think_time_s(Profile.STEALTH_BOT, rng) <= 1.5 for _ in range(100))


def test_admission_age_medians() -> None:
    rng = np.random.default_rng(5)
    human = [sample_admission_age_ms(Profile.HUMAN, rng) for _ in range(N)]
    stealth = [sample_admission_age_ms(Profile.STEALTH_BOT, rng) for _ in range(N)]
    assert _within(_median([float(v) for v in human]), 30_000)
    assert _within(_median([float(v) for v in stealth]), 4_000)
