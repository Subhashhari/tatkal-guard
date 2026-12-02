"""Statistical behaviour profiles used by the ML data generator and the Locust simulator.

Distributions (medians; lognormal sigma in brackets):

HUMAN
  form_fill_ms     lognormal, median 25 s [0.6]
  page_dwell_ms    lognormal, median 40 s [0.6]
  mouse_moves      Poisson(120)
  key_presses      Poisson(40)
  paste_used       10 %
  user agent       desktop/mobile browser
  admission_age_ms lognormal, median 30 s [0.6]   (time from admission to submit)
  ip_req_60s       Poisson(4); ip_req_10s ~ Binomial(ip_req_60s, 1/4)
  distinct users per IP (60 s) 1-2;  user_req_60s Poisson(3)
  think time       uniform 1-3 s

NAIVE_BOT
  form_fill_ms     uniform 50-400 ms;  page_dwell_ms uniform 100-1500 ms
  mouse_moves      0;  key_presses 0-2
  paste_used       50 %
  user agent       headless/library 70 %, browser 15 %, missing 15 %
  admission_age_ms uniform 20-500 ms
  ip_req_60s       uniform 60-300; ip_req_10s ~ Binomial(ip_req_60s, 1/6)
  distinct users per IP 5-50; user_req_60s uniform 10-60
  think time       0.2 s

STEALTH_BOT (overlaps humans on purpose, so the quality gate is meaningful)
  form_fill_ms     lognormal, median 3 s [0.8]
  page_dwell_ms    lognormal, median 6 s [0.8]
  mouse_moves      Poisson(15);  key_presses Poisson(12)
  paste_used       60 %
  user agent       browser
  admission_age_ms lognormal, median 4 s [0.8]
  ip_req_60s       uniform 15-60; ip_req_10s ~ Binomial(ip_req_60s, 1/5)
  distinct users per IP 3-15; user_req_60s uniform 4-20
  think time       uniform 0.5-1.5 s
"""

from __future__ import annotations

import math
from enum import StrEnum

import numpy as np
from tatkal_botfeatures.schema import RateStats
from tatkal_contracts.bot import Telemetry


class Profile(StrEnum):
    HUMAN = "human"
    NAIVE_BOT = "naive_bot"
    STEALTH_BOT = "stealth_bot"


BROWSER_UAS: tuple[str, ...] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/141.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/18.1 Safari/605.1.15",
    "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/141.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
)
BOT_UAS: tuple[str, ...] = (
    "python-requests/2.32.3",
    "curl/8.11.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "HeadlessChrome/141.0.0.0 Safari/537.36",
    "python-httpx/0.28.1",
    "aiohttp/3.11.10",
    "Go-http-client/1.1",
)


def _lognormal_ms(rng: np.random.Generator, median_ms: float, sigma: float) -> int:
    return round(float(rng.lognormal(math.log(median_ms), sigma)))


def sample_telemetry(profile: Profile, rng: np.random.Generator) -> Telemetry:
    if profile is Profile.HUMAN:
        return Telemetry(
            form_fill_ms=_lognormal_ms(rng, 25_000, 0.6),
            page_dwell_ms=_lognormal_ms(rng, 40_000, 0.6),
            mouse_moves=int(rng.poisson(120)),
            key_presses=int(rng.poisson(40)),
            paste_used=bool(rng.random() < 0.10),
            js_enabled=True,
        )
    if profile is Profile.NAIVE_BOT:
        return Telemetry(
            form_fill_ms=int(rng.integers(50, 401)),
            page_dwell_ms=int(rng.integers(100, 1501)),
            mouse_moves=0,
            key_presses=int(rng.integers(0, 3)),
            paste_used=bool(rng.random() < 0.5),
            js_enabled=bool(rng.random() < 0.3),
        )
    return Telemetry(
        form_fill_ms=_lognormal_ms(rng, 3_000, 0.8),
        page_dwell_ms=_lognormal_ms(rng, 6_000, 0.8),
        mouse_moves=int(rng.poisson(15)),
        key_presses=int(rng.poisson(12)),
        paste_used=bool(rng.random() < 0.6),
        js_enabled=True,
    )


def sample_user_agent(profile: Profile, rng: np.random.Generator) -> str | None:
    if profile is Profile.NAIVE_BOT:
        roll = rng.random()
        if roll < 0.70:
            return BOT_UAS[int(rng.integers(len(BOT_UAS)))]
        if roll < 0.85:
            return BROWSER_UAS[int(rng.integers(len(BROWSER_UAS)))]
        return None
    return BROWSER_UAS[int(rng.integers(len(BROWSER_UAS)))]


def sample_admission_age_ms(profile: Profile, rng: np.random.Generator) -> int:
    if profile is Profile.HUMAN:
        return _lognormal_ms(rng, 30_000, 0.6)
    if profile is Profile.NAIVE_BOT:
        return int(rng.integers(20, 501))
    return _lognormal_ms(rng, 4_000, 0.8)


def sample_rates(profile: Profile, rng: np.random.Generator) -> RateStats:
    if profile is Profile.HUMAN:
        ip60 = int(rng.poisson(4))
        return RateStats(
            ip_req_10s=int(rng.binomial(ip60, 0.25)),
            ip_req_60s=ip60,
            ip_distinct_users_60s=int(rng.integers(1, 3)),
            user_req_60s=int(rng.poisson(3)),
        )
    if profile is Profile.NAIVE_BOT:
        ip60 = int(rng.integers(60, 301))
        return RateStats(
            ip_req_10s=int(rng.binomial(ip60, 1 / 6)),
            ip_req_60s=ip60,
            ip_distinct_users_60s=int(rng.integers(5, 51)),
            user_req_60s=int(rng.integers(10, 61)),
        )
    ip60 = int(rng.integers(15, 61))
    return RateStats(
        ip_req_10s=int(rng.binomial(ip60, 0.2)),
        ip_req_60s=ip60,
        ip_distinct_users_60s=int(rng.integers(3, 16)),
        user_req_60s=int(rng.integers(4, 21)),
    )


def sample_think_time_s(profile: Profile, rng: np.random.Generator) -> float:
    if profile is Profile.HUMAN:
        return float(rng.uniform(1.0, 3.0))
    if profile is Profile.NAIVE_BOT:
        return 0.2
    return float(rng.uniform(0.5, 1.5))
