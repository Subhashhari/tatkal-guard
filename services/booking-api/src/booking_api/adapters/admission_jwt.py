"""Verify queue-service admission tokens (plan D5, §5.5). Expiry is checked against the injected
clock (not wall time) so tests are deterministic."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import jwt
from pydantic import ValidationError
from tatkal_contracts.queue import ADMISSION_ALGORITHM, ADMISSION_ISSUER, AdmissionClaims

from booking_api.domain.errors import AdmissionInvalid

LEEWAY_S = 5


class JwtAdmissionVerifier:
    def __init__(self, signing_key: str) -> None:
        if not signing_key:
            raise ValueError("ADMISSION_SIGNING_KEY must be set")
        self._key = signing_key

    def verify(self, token: str, train_id: str, user_id: str, now: datetime) -> AdmissionClaims:
        try:
            raw: dict[str, Any] = jwt.decode(
                token,
                self._key,
                algorithms=[ADMISSION_ALGORITHM],
                issuer=ADMISSION_ISSUER,
                options={"verify_exp": False, "verify_iat": False, "require": ["exp", "iat"]},
            )
            claims = AdmissionClaims.model_validate(raw)
        except (jwt.PyJWTError, ValidationError) as exc:
            raise AdmissionInvalid("admission token is invalid") from exc
        if claims.exp + LEEWAY_S < now.timestamp():
            raise AdmissionInvalid("admission token has expired")
        if claims.sub != user_id:
            raise AdmissionInvalid("admission token belongs to another user")
        if claims.train_id != train_id:
            raise AdmissionInvalid("admission token is for another train")
        return claims
