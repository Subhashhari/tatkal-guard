"""HTTP PaymentClient: retries timeouts / 5xx with the SAME Idempotency-Key (plan D4b)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx
from tatkal_contracts.payment import ChargeRequest, PaymentStatus

from booking_api.domain.errors import PaymentUnavailable
from booking_api.domain.models import ChargeResult


class PaymentRejected(Exception):
    """payment-mock answered 4xx (e.g. 422 key reuse): a bug, never retried."""


class HttpPaymentClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        max_attempts: int = 3,
        backoff_s: float = 0.05,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._base = base_url.rstrip("/")
        self._attempts = max_attempts
        self._backoff = backoff_s
        self._sleep = sleep

    async def charge(
        self, req: ChargeRequest, idempotency_key: str, mock_outcome: str | None = None
    ) -> ChargeResult:
        headers = {"Idempotency-Key": idempotency_key}
        if mock_outcome:
            headers["X-Mock-Outcome"] = mock_outcome
        last_error = "no attempt made"
        for attempt in range(1, self._attempts + 1):
            try:
                resp = await self._client.post(
                    f"{self._base}/v1/payments", json=req.model_dump(mode="json"), headers=headers
                )
            except httpx.TransportError as exc:  # timeouts, connection errors
                last_error = f"{type(exc).__name__}"
            else:
                if resp.status_code < 300:
                    data = resp.json()
                    return ChargeResult(PaymentStatus(data["status"]), str(data["payment_id"]))
                if resp.status_code < 500:
                    raise PaymentRejected(f"payment-mock returned {resp.status_code}")
                last_error = f"HTTP {resp.status_code}"
            if attempt < self._attempts:
                await self._sleep(self._backoff * attempt)
        raise PaymentUnavailable(f"payment failed after {self._attempts} attempts: {last_error}")

    async def lookup(self, idempotency_key: str) -> ChargeResult | None:
        try:
            resp = await self._client.get(f"{self._base}/v1/payments/{idempotency_key}")
        except httpx.TransportError as exc:
            raise PaymentUnavailable(type(exc).__name__) from exc
        if resp.status_code == 404:
            return None
        if resp.status_code >= 300:
            raise PaymentUnavailable(f"HTTP {resp.status_code}")
        data = resp.json()
        return ChargeResult(PaymentStatus(data["status"]), str(data["payment_id"]))
