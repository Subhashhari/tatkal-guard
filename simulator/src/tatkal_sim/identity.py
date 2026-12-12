"""Simulated identities: user ids, client IPs and the headers each request carries.

Humans get a fresh IP per identity (home connections). Bots share a small IP pool per bot
"farm", which is what makes their per-IP rate signals stand out (plan M10).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from tatkal_behavior import Profile, sample_user_agent

NAIVE_BOT_IP_POOL = 5
STEALTH_BOT_IP_POOL = 12


@dataclass(frozen=True)
class Identity:
    profile: Profile
    user_id: str
    client_ip: str
    user_agent: str | None

    def headers(self) -> dict[str, str]:
        headers = {
            "X-User-Id": self.user_id,
            "X-Sim-Client-Ip": self.client_ip,
            "X-Sim-Actor": self.profile.value,
        }
        if self.user_agent:
            headers["User-Agent"] = self.user_agent
        return headers


def _ip(prefix: int, n: int) -> str:
    return f"{prefix}.{(n >> 16) % 250}.{(n >> 8) % 250}.{n % 250 + 1}"


def new_identity(profile: Profile, rng: np.random.Generator) -> Identity:
    token = int(rng.integers(0, 2**31 - 1))
    user_id = f"{profile.value[:5]}_{token:010d}"
    if profile is Profile.HUMAN:
        ip = _ip(100, token)
    elif profile is Profile.NAIVE_BOT:
        ip = _ip(203, int(rng.integers(0, NAIVE_BOT_IP_POOL)))
    else:
        ip = _ip(198, int(rng.integers(0, STEALTH_BOT_IP_POOL)))
    return Identity(profile, user_id, ip, sample_user_agent(profile, rng))
