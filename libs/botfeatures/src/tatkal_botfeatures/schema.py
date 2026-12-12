"""Feature schema shared by training (ml/) and serving (bot-detector). Order is a contract:
the trained model stores these names and the detector refuses a model whose names differ."""

from __future__ import annotations

from dataclasses import dataclass

FEATURE_NAMES: tuple[str, ...] = (
    "log_form_fill_ms",
    "log_page_dwell_ms",
    "mouse_moves",
    "key_presses",
    "paste_used",
    "ua_headless",
    "ua_missing",
    "log_admission_age_ms",
    "ip_req_10s",
    "ip_req_60s",
    "ip_distinct_users_60s",
    "user_req_60s",
)


@dataclass(frozen=True)
class RateStats:
    """Request-rate signals from Redis sliding windows (bot-detector RateCounter)."""

    ip_req_10s: int = 0
    ip_req_60s: int = 0
    ip_distinct_users_60s: int = 0
    user_req_60s: int = 0
