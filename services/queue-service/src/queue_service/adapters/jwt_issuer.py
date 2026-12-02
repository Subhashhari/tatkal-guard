"""Sign admission tokens (plan D5): HS256, claims iss/sub/train_id/jti/iat/exp."""

from __future__ import annotations

import jwt
from tatkal_contracts.queue import ADMISSION_ALGORITHM, ADMISSION_ISSUER

from queue_service.domain.ports import Admission


class JwtTokenIssuer:
    def __init__(self, signing_key: str) -> None:
        if not signing_key:
            raise ValueError("ADMISSION_SIGNING_KEY must be set")
        self._key = signing_key

    def issue(self, admission: Admission) -> str:
        claims = {
            "iss": ADMISSION_ISSUER,
            "sub": admission.user_id,
            "train_id": admission.train_id,
            "jti": admission.jti,
            "iat": int(admission.issued_at.timestamp()),
            "exp": int(admission.expires_at.timestamp()),
        }
        return jwt.encode(claims, self._key, algorithm=ADMISSION_ALGORITHM)
