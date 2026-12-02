from __future__ import annotations

import math

import numpy as np
import pytest
from tatkal_botfeatures import FEATURE_NAMES, RateStats, extract, is_headless_ua
from tatkal_contracts.bot import BotScoreRequest, Telemetry

pytestmark = pytest.mark.unit


def _req(**kw: object) -> BotScoreRequest:
    base: dict[str, object] = {
        "request_id": "r1",
        "user_id": "user_1",
        "client_ip": "10.0.0.1",
        "train_id": "T-1",
    }
    base.update(kw)
    return BotScoreRequest.model_validate(base)


def test_feature_names_are_unique_and_ordered() -> None:
    assert len(FEATURE_NAMES) == 12
    assert len(set(FEATURE_NAMES)) == 12
    assert FEATURE_NAMES[0] == "log_form_fill_ms"
    assert FEATURE_NAMES[-1] == "user_req_60s"


def test_extract_matches_hand_computed_vector() -> None:
    req = _req(
        user_agent="Mozilla/5.0 (Windows NT 10.0) Chrome/141",
        admission_age_ms=999,
        telemetry=Telemetry(
            form_fill_ms=24_999,
            page_dwell_ms=0,
            mouse_moves=120,
            key_presses=40,
            paste_used=True,
            js_enabled=True,
        ),
    )
    rates = RateStats(ip_req_10s=1, ip_req_60s=4, ip_distinct_users_60s=2, user_req_60s=3)
    expected = np.array(
        [math.log(25_000), 0.0, 120.0, 40.0, 1.0, 0.0, 0.0, math.log(1000), 1.0, 4.0, 2.0, 3.0]
    )
    got = extract(req, rates)
    assert got.dtype == np.float64
    assert got.shape == (len(FEATURE_NAMES),)
    np.testing.assert_allclose(got, expected)


def test_missing_telemetry_maps_to_bot_like_extremes() -> None:
    got = extract(_req(), RateStats())
    by_name = dict(zip(FEATURE_NAMES, got.tolist(), strict=True))
    assert by_name["log_form_fill_ms"] == 0.0
    assert by_name["mouse_moves"] == 0.0
    assert by_name["key_presses"] == 0.0
    assert by_name["ua_missing"] == 1.0
    assert by_name["ua_headless"] == 0.0
    assert by_name["log_admission_age_ms"] == 0.0


@pytest.mark.parametrize(
    ("ua", "headless"),
    [
        ("python-requests/2.32", True),
        ("curl/8.0", True),
        ("Mozilla/5.0 HeadlessChrome/141", True),
        ("PhantomJS/2.1", True),
        ("python-httpx/0.28", True),
        ("aiohttp/3.11", True),
        ("Go-http-client/1.1", True),
        ("Mozilla/5.0 (Macintosh) Safari/605", False),
        ("", False),
        (None, False),
    ],
)
def test_headless_user_agent_detection(ua: str | None, headless: bool) -> None:
    assert is_headless_ua(ua) is headless
    vec = extract(_req(user_agent=ua), RateStats())
    assert vec[FEATURE_NAMES.index("ua_headless")] == (1.0 if headless else 0.0)


def test_extract_is_pure() -> None:
    req = _req(user_agent="curl/8", telemetry=Telemetry(mouse_moves=3))
    np.testing.assert_array_equal(
        extract(req, RateStats(1, 2, 3, 4)), extract(req, RateStats(1, 2, 3, 4))
    )
