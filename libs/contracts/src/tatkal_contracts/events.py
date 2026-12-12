"""Every log event name (plan §5.6). Kibana dashboards and ES queries depend on these strings."""

from __future__ import annotations

from enum import StrEnum


class LogEvent(StrEnum):
    HTTP_REQUEST = "http_request"
    HEARTBEAT = "heartbeat"
    QUEUE_JOINED = "queue_joined"
    QUEUE_ADMITTED = "queue_admitted"
    QUEUE_RATE_LIMITED = "queue_rate_limited"
    QUEUE_SNAPSHOT = "queue_snapshot"
    BOOKING_HELD = "booking_held"
    BOOKING_CONFIRMED = "booking_confirmed"
    BOOKING_SOLD_OUT = "booking_sold_out"
    BOOKING_FAILED = "booking_failed"
    BOOKING_REJECTED = "booking_rejected"
    IDEMPOTENT_REPLAY = "idempotent_replay"
    HOLD_EXPIRED = "hold_expired"
    PAYMENT_RECONCILED = "payment_reconciled"
    PAYMENT_PROCESSED = "payment_processed"
    BOT_SCORED = "bot_scored"
    BOT_BLOCKED = "bot_blocked"
    BOT_CHECK_UNAVAILABLE = "bot_check_unavailable"
    MODEL_LOADED = "model_loaded"
    INVENTORY_SNAPSHOT = "inventory_snapshot"
    PRESCALE_APPLIED = "prescale_applied"
    RELEASE_DEPLOYED = "release_deployed"
    RELEASE_VERIFIED = "release_verified"
    RELEASE_VERIFICATION_FAILED = "release_verification_failed"
    ROLLBACK_TRIGGERED = "rollback_triggered"
    MODEL_PROMOTED = "model_promoted"
    MODEL_REJECTED = "model_rejected"
