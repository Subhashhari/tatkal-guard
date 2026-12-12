"""Constrained field types shared by several contract modules."""

from __future__ import annotations

from typing import Annotated

from pydantic import StringConstraints

USER_ID_PATTERN = r"^[A-Za-z0-9_-]{3,64}$"
TRAIN_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
IDEMPOTENCY_KEY_MIN = 8
IDEMPOTENCY_KEY_MAX = 128

UserId = Annotated[str, StringConstraints(pattern=USER_ID_PATTERN)]
TrainId = Annotated[str, StringConstraints(pattern=TRAIN_ID_PATTERN)]
IdempotencyKey = Annotated[
    str, StringConstraints(min_length=IDEMPOTENCY_KEY_MIN, max_length=IDEMPOTENCY_KEY_MAX)
]
