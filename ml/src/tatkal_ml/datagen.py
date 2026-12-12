"""Synthetic labelled data from libs/behavior profiles, featurised with libs/botfeatures (A7, D8).

Every row goes through the same ``extract`` the detector uses at serving time, so there is no
training/serving skew.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from tatkal_behavior import (
    Profile,
    sample_admission_age_ms,
    sample_rates,
    sample_telemetry,
    sample_user_agent,
)
from tatkal_botfeatures import FEATURE_NAMES, extract
from tatkal_contracts.bot import BotScoreRequest

LABEL = "label"
PROFILE = "profile"


def _row(profile: Profile, rng: np.random.Generator, i: int) -> list[float]:
    req = BotScoreRequest(
        request_id=f"gen-{i}",
        user_id=f"user_{i:06d}",
        client_ip="10.0.0.1",
        user_agent=sample_user_agent(profile, rng),
        train_id="T-GEN",
        admission_age_ms=sample_admission_age_ms(profile, rng),
        telemetry=sample_telemetry(profile, rng),
    )
    values: list[float] = extract(req, sample_rates(profile, rng)).tolist()
    return values


def generate(
    n_humans: int,
    n_bots: int,
    seed: int,
    label_noise: float = 0.0,
    stealth_share: float = 0.4,
) -> pd.DataFrame:
    """Columns: FEATURE_NAMES..., ``label`` (1 = bot), ``profile``. ``label_noise`` flips that
    fraction of labels at random (used to demonstrate a failing gate)."""
    if not 0.0 <= label_noise <= 1.0:
        raise ValueError("label_noise must be within [0, 1]")
    rng = np.random.default_rng(seed)
    n_stealth = round(n_bots * stealth_share)
    profiles = (
        [Profile.HUMAN] * n_humans
        + [Profile.STEALTH_BOT] * n_stealth
        + [Profile.NAIVE_BOT] * (n_bots - n_stealth)
    )
    rows = [_row(p, rng, i) for i, p in enumerate(profiles)]
    df = pd.DataFrame(rows, columns=list(FEATURE_NAMES))
    df[PROFILE] = [p.value for p in profiles]
    labels = np.array([0 if p is Profile.HUMAN else 1 for p in profiles], dtype=np.int64)
    if label_noise > 0:
        flip = rng.random(len(labels)) < label_noise
        labels = np.where(flip, 1 - labels, labels)
    df[LABEL] = labels
    return df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
