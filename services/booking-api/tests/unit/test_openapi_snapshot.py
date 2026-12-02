"""The generated OpenAPI schema must match the committed openapi.json (plan M7).

Regenerate deliberately with:  UPDATE_OPENAPI=1 uv run pytest -m unit services/booking-api
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from app_helpers import make_container
from booking_api.main import create_app
from fakes import InMemoryBookingStore
from tatkal_common.clock import FixedClock

pytestmark = pytest.mark.unit

SNAPSHOT = Path(__file__).resolve().parents[2] / "openapi.json"


def test_openapi_matches_snapshot() -> None:
    clock = FixedClock()
    app = create_app(make_container(InMemoryBookingStore(clock), clock, VERSION="snapshot"))
    schema = app.openapi()
    rendered = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_OPENAPI") == "1":
        SNAPSHOT.write_text(rendered, encoding="utf-8", newline="\n")
    assert SNAPSHOT.exists(), "run with UPDATE_OPENAPI=1 to create openapi.json"
    assert json.loads(SNAPSHOT.read_text(encoding="utf-8")) == json.loads(rendered)
    paths = set(schema["paths"])
    assert {
        "/v1/trains", "/v1/trains/{train_id}", "/v1/bookings", "/v1/bookings/{booking_id}",
        "/v1/admin/trains", "/v1/admin/invariants", "/v1/admin/trains/{train_id}/reset",
        "/health/live", "/health/ready", "/version",
    } <= paths  # fmt: skip
