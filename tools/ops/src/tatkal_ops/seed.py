"""Create a demo / verification train through the booking-api admin API (plan §4.3).

    python -m tatkal_ops.seed --admin-url http://booking-api:8000 --train-id DEMO-1 \
        --seats 100 --opens-in-s 300 [--admin-key-env ADMIN_API_KEY]

Exit 0 when created or already present (409 TRAIN_EXISTS), 1 otherwise.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx


def train_body(train_id: str, seats: int, opens_in_s: int, now: datetime) -> dict[str, Any]:
    opens = now + timedelta(seconds=opens_in_s)
    return {
        "id": train_id,
        "name": f"Tatkal Express {train_id}",
        "journey_date": (opens + timedelta(days=1)).date().isoformat(),
        "tatkal_opens_at": opens.isoformat(),
        "fare_paise": 145_000,
        "total_seats": seats,
    }


def main(
    argv: list[str] | None = None,
    client_factory: Callable[[], httpx.Client] = lambda: httpx.Client(timeout=10),
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    parser = argparse.ArgumentParser(prog="tatkal_ops.seed")
    parser.add_argument("--admin-url", required=True)
    parser.add_argument("--train-id", required=True)
    parser.add_argument("--seats", type=int, default=100)
    parser.add_argument("--opens-in-s", type=int, default=0)
    parser.add_argument("--admin-key-env", default="ADMIN_API_KEY")
    args = parser.parse_args(argv)
    key = os.environ.get(args.admin_key_env, "")
    with client_factory() as client:
        resp = client.post(
            f"{args.admin_url.rstrip('/')}/v1/admin/trains",
            json=train_body(args.train_id, args.seats, args.opens_in_s, now()),
            headers={"X-Admin-Key": key},
        )
    if resp.status_code == 201:
        print(f"seed: created {args.train_id} ({args.seats} seats)")
        return 0
    if resp.status_code == 409:
        print(f"seed: {args.train_id} already exists")
        return 0
    print(f"seed: failed with {resp.status_code}: {resp.text[:300]}", file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
