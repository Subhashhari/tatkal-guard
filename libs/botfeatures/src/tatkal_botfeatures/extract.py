"""Pure feature extraction: (BotScoreRequest, RateStats) -> float64 vector in FEATURE_NAMES order.

Missing telemetry maps to the bot-like extreme (0 ms, 0 moves, 0 keys): a client that sends no
behavioural signal looks like a script.
"""

from __future__ import annotations

import math
import re

import numpy as np
import numpy.typing as npt
from tatkal_contracts.bot import BotScoreRequest

from tatkal_botfeatures.schema import FEATURE_NAMES, RateStats

HEADLESS_UA = re.compile(
    r"headless|phantomjs|python-requests|curl|httpx|aiohttp|go-http-client", re.IGNORECASE
)


def _log_ms(value: int | None) -> float:
    return math.log1p(max(value or 0, 0))


def is_headless_ua(user_agent: str | None) -> bool:
    return bool(user_agent) and HEADLESS_UA.search(user_agent or "") is not None


def extract(req: BotScoreRequest, rates: RateStats) -> npt.NDArray[np.float64]:
    t = req.telemetry
    ua = (req.user_agent or "").strip()
    values = (
        _log_ms(t.form_fill_ms),
        _log_ms(t.page_dwell_ms),
        float(t.mouse_moves or 0),
        float(t.key_presses or 0),
        1.0 if t.paste_used else 0.0,
        1.0 if is_headless_ua(ua) else 0.0,
        0.0 if ua else 1.0,
        _log_ms(req.admission_age_ms),
        float(rates.ip_req_10s),
        float(rates.ip_req_60s),
        float(rates.ip_distinct_users_60s),
        float(rates.user_req_60s),
    )
    vector = np.asarray(values, dtype=np.float64)
    if vector.shape != (len(FEATURE_NAMES),):  # pragma: no cover - guards future edits
        raise RuntimeError("feature vector does not match FEATURE_NAMES")
    return vector
