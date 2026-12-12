"""Initial schema (plan §5.1).

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-02
"""

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE trains (
      id               TEXT PRIMARY KEY,
      name             TEXT NOT NULL,
      journey_date     DATE NOT NULL,
      tatkal_opens_at  TIMESTAMPTZ NOT NULL,
      fare_paise       INTEGER NOT NULL CHECK (fare_paise > 0),
      total_seats      INTEGER NOT NULL CHECK (total_seats BETWEEN 1 AND 5000),
      created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE seats (
      train_id    TEXT NOT NULL REFERENCES trains(id) ON DELETE CASCADE,
      seat_no     INTEGER NOT NULL CHECK (seat_no >= 1),
      status      TEXT NOT NULL CHECK (status IN ('AVAILABLE','HELD','BOOKED')),
      booking_id  UUID NULL,
      held_until  TIMESTAMPTZ NULL,
      updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (train_id, seat_no),
      CHECK ((status = 'AVAILABLE') = (booking_id IS NULL)),
      CHECK ((status = 'HELD') = (held_until IS NOT NULL))
    )
    """,
    "CREATE INDEX seats_available_idx ON seats (train_id, seat_no) WHERE status = 'AVAILABLE'",
    """
    CREATE TABLE bookings (
      id               UUID PRIMARY KEY,
      train_id         TEXT NOT NULL,
      seat_no          INTEGER NOT NULL,
      user_id          TEXT NOT NULL,
      passenger_name   TEXT NOT NULL CHECK (length(passenger_name) BETWEEN 1 AND 100),
      passenger_age    SMALLINT NOT NULL CHECK (passenger_age BETWEEN 1 AND 125),
      status           TEXT NOT NULL
                       CHECK (status IN ('PENDING_PAYMENT','CONFIRMED','FAILED','EXPIRED')),
      idempotency_key  TEXT NOT NULL,
      payment_id       TEXT NULL,
      failure_reason   TEXT NULL,
      created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
      FOREIGN KEY (train_id, seat_no) REFERENCES seats(train_id, seat_no),
      UNIQUE (user_id, idempotency_key)
    )
    """,
    """
    CREATE UNIQUE INDEX bookings_one_active_per_seat
      ON bookings (train_id, seat_no) WHERE status IN ('PENDING_PAYMENT','CONFIRMED')
    """,
    """
    CREATE INDEX bookings_pending_idx
      ON bookings (status, updated_at) WHERE status = 'PENDING_PAYMENT'
    """,
    """
    CREATE TABLE idempotency_keys (
      user_id        TEXT NOT NULL,
      key            TEXT NOT NULL CHECK (length(key) BETWEEN 8 AND 128),
      request_hash   TEXT NOT NULL,
      state          TEXT NOT NULL CHECK (state IN ('IN_PROGRESS','COMPLETED')),
      response_code  INTEGER NULL,
      response_body  JSONB NULL,
      booking_id     UUID NULL,
      locked_until   TIMESTAMPTZ NOT NULL,
      created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (user_id, key)
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE IF EXISTS idempotency_keys",
    "DROP TABLE IF EXISTS bookings",
    "DROP TABLE IF EXISTS seats",
    "DROP TABLE IF EXISTS trains",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
