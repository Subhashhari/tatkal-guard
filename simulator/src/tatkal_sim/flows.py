"""join -> poll -> book flow shared by every simulated user (plan M10).

The flow is a small state machine over an ``Http`` port, so it runs under Locust (gevent) and
under httpx + respx in unit tests. ``step()`` performs one request and returns how long to wait
before the next one; ``done`` is set when the attempt ends.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

import numpy as np
from tatkal_behavior import Profile, sample_telemetry, sample_think_time_s

from tatkal_sim.identity import Identity

QUEUE = "/api/queue/v1/queue"
BOOKING = "/api/booking/v1"
MAX_BOOK_ATTEMPTS = 3
MAX_POLLS = 600


class Http(Protocol):
    def request(
        self, method: str, path: str, *, name: str, headers: dict[str, str], json: Any = None
    ) -> tuple[int, dict[str, Any]]: ...


class Outcome(StrEnum):
    CONFIRMED = "confirmed"
    BOT_BLOCKED = "bot_blocked"
    SOLD_OUT = "sold_out"
    RATE_LIMITED = "rate_limited"
    NOT_OPEN = "not_open"
    PAYMENT_FAILED = "payment_failed"
    GAVE_UP = "gave_up"
    ERROR = "error"


class State(StrEnum):
    JOIN = "join"
    POLL = "poll"
    BOOK = "book"
    DONE = "done"


@dataclass
class BookingFlow:
    identity: Identity
    train_id: str
    rng: np.random.Generator
    state: State = State.JOIN
    token: str | None = None
    outcome: Outcome | None = None
    polls: int = 0
    attempts: int = 0
    idempotency_key: str = field(default_factory=lambda: uuid.uuid4().hex)
    # A retry must resend the identical body: booking-api answers 422 IDEMPOTENCY_KEY_REUSED
    # when the same key arrives with a different request (plan §5.4).
    book_body: dict[str, Any] | None = None

    @property
    def done(self) -> bool:
        return self.state is State.DONE

    def _finish(self, outcome: Outcome) -> float:
        self.outcome = outcome
        self.state = State.DONE
        return 0.0

    def _think(self) -> float:
        return sample_think_time_s(self.identity.profile, self.rng)

    def step(self, http: Http) -> float:
        if self.state is State.JOIN:
            return self._join(http)
        if self.state is State.POLL:
            return self._poll(http)
        if self.state is State.BOOK:
            return self._book(http)
        return 0.0

    def _queue_result(self, status: int, body: dict[str, Any]) -> float:
        if status == 200 and body.get("state") == "ADMITTED":
            self.token = str(body["admission_token"])
            self.state = State.BOOK
            return self._think()
        if status == 202 and body.get("state") == "WAITING":
            self.state = State.POLL
            return self._think()
        if body.get("state") == "NOT_IN_QUEUE":
            self.state = State.JOIN
            return self._think()
        if status == 429:
            return self._finish(Outcome.RATE_LIMITED)
        if status == 425:
            return self._finish(Outcome.NOT_OPEN)
        return self._finish(Outcome.ERROR)

    def _join(self, http: Http) -> float:
        status, body = http.request(
            "POST",
            f"{QUEUE}/{self.train_id}/join",
            name="queue:join",
            headers=self.identity.headers(),
        )
        return self._queue_result(status, body)

    def _poll(self, http: Http) -> float:
        self.polls += 1
        if self.polls > MAX_POLLS:
            return self._finish(Outcome.GAVE_UP)
        status, body = http.request(
            "GET",
            f"{QUEUE}/{self.train_id}/status",
            name="queue:status",
            headers=self.identity.headers(),
        )
        return self._queue_result(status, body)

    def _book(self, http: Http) -> float:
        self.attempts += 1
        if self.book_body is None:
            telemetry = sample_telemetry(self.identity.profile, self.rng)
            body: dict[str, Any] = {
                "train_id": self.train_id,
                "passenger": {"name": f"Sim {self.identity.user_id}", "age": 35},
                "telemetry": telemetry.model_dump(exclude_none=True),
            }
            if self.identity.profile is Profile.NAIVE_BOT:
                body.pop("telemetry")  # scripts rarely bother to fake behavioural signals
            self.book_body = body
        status, resp = http.request(
            "POST",
            f"{BOOKING}/bookings",
            name="booking:create",
            headers={
                **self.identity.headers(),
                "Authorization": f"Bearer {self.token}",
                "Idempotency-Key": self.idempotency_key,
            },
            json=self.book_body,
        )
        code = resp.get("error", {}).get("code") if isinstance(resp, dict) else None
        if status == 201:
            return self._finish(Outcome.CONFIRMED)
        if status == 403 and code == "BOT_SUSPECTED":
            return self._finish(Outcome.BOT_BLOCKED)
        if status == 409 and code == "SOLD_OUT":
            return self._finish(Outcome.SOLD_OUT)
        if status == 402:
            return self._finish(Outcome.PAYMENT_FAILED)
        retryable = (
            bool(resp.get("error", {}).get("retryable")) if isinstance(resp, dict) else False
        )
        if retryable and self.attempts < MAX_BOOK_ATTEMPTS:
            return 1.0  # same Idempotency-Key on retry
        if status == 409:
            return self._finish(Outcome.SOLD_OUT)
        return self._finish(Outcome.ERROR)


# Statuses that are a correct answer from the system, not a failure of the system.
EXPECTED_STATUSES = frozenset({200, 201, 202, 402, 403, 409, 425, 429, 503})
