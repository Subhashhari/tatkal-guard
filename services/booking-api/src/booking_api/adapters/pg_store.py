"""PostgreSQL implementation of BookingStore. SQL follows plan §5.2 verbatim where specified."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from tatkal_contracts.booking import BookingStatus, TrainInvariant

from booking_api.domain.errors import BookingNotFound, TrainAlreadyExists
from booking_api.domain.models import (
    Booking,
    CreateTrain,
    ReserveCommand,
    SeatCounts,
    SeatHold,
    Train,
    TrainWithAvailability,
)

RESERVE_SQL = text(
    """
WITH picked AS (
  SELECT train_id, seat_no FROM seats
  WHERE train_id = :train_id AND status = 'AVAILABLE'
  ORDER BY seat_no
  LIMIT 1
  FOR UPDATE SKIP LOCKED
), held AS (
  UPDATE seats s
     SET status = 'HELD', booking_id = :booking_id, held_until = :hold_until, updated_at = now()
    FROM picked p
   WHERE s.train_id = p.train_id AND s.seat_no = p.seat_no
  RETURNING s.train_id, s.seat_no
)
INSERT INTO bookings (id, train_id, seat_no, user_id, passenger_name, passenger_age, status,
                      idempotency_key)
SELECT :booking_id, held.train_id, held.seat_no, :user_id, :name, :age, 'PENDING_PAYMENT',
       :idem_key
  FROM held
RETURNING id, seat_no
"""
)

CONFIRM_BOOKING_SQL = text(
    """
UPDATE bookings SET status='CONFIRMED', payment_id=:pid, updated_at=now()
 WHERE id=:id AND status IN ('PENDING_PAYMENT','CONFIRMED') RETURNING *
"""
)
CONFIRM_SEAT_SQL = text(
    """
UPDATE seats SET status='BOOKED', held_until=NULL, updated_at=now()
 WHERE train_id=:t AND seat_no=:s AND booking_id=:id
"""
)
FAIL_BOOKING_SQL = text(
    """
UPDATE bookings SET status=:status, failure_reason=:reason, updated_at=now()
 WHERE id=:id AND status='PENDING_PAYMENT' RETURNING id
"""
)
RELEASE_SEAT_SQL = text(
    """
UPDATE seats SET status='AVAILABLE', booking_id=NULL, held_until=NULL, updated_at=now()
 WHERE booking_id=:id AND status='HELD'
"""
)
COUNTS_SQL = text(
    """
SELECT count(*) FILTER (WHERE status = 'AVAILABLE') AS available,
       count(*) FILTER (WHERE status = 'HELD')      AS held,
       count(*) FILTER (WHERE status = 'BOOKED')    AS booked
  FROM seats WHERE train_id = :train_id
"""
)
EXPIRED_HOLDS_SQL = text(
    """
SELECT b.* FROM seats s JOIN bookings b ON b.id = s.booking_id
 WHERE s.status = 'HELD' AND s.held_until < :now AND b.status = 'PENDING_PAYMENT'
 ORDER BY s.held_until
 LIMIT :limit
"""
)
INVARIANTS_SQL = text(
    """
WITH seat_counts AS (
  SELECT train_id,
         count(*) FILTER (WHERE status = 'AVAILABLE') AS available,
         count(*) FILTER (WHERE status = 'HELD')      AS held,
         count(*) FILTER (WHERE status = 'BOOKED')    AS booked
    FROM seats GROUP BY train_id
), confirmed AS (
  SELECT train_id, count(*) AS n FROM bookings WHERE status = 'CONFIRMED' GROUP BY train_id
), duplicates AS (
  SELECT train_id, count(*) AS n FROM (
    SELECT train_id, seat_no FROM bookings
     WHERE status IN ('PENDING_PAYMENT','CONFIRMED')
     GROUP BY train_id, seat_no HAVING count(*) > 1
  ) d GROUP BY train_id
), orphans AS (
  SELECT s.train_id, count(*) AS n
    FROM seats s
    LEFT JOIN bookings b ON b.id = s.booking_id AND b.status = 'PENDING_PAYMENT'
   WHERE s.status = 'HELD' AND b.id IS NULL
   GROUP BY s.train_id
), unbooked AS (
  SELECT b.train_id, count(*) AS n
    FROM bookings b
    LEFT JOIN seats s ON s.train_id = b.train_id AND s.seat_no = b.seat_no
                     AND s.booking_id = b.id AND s.status = 'BOOKED'
   WHERE b.status = 'CONFIRMED' AND s.seat_no IS NULL
   GROUP BY b.train_id
)
SELECT t.id AS train_id, t.total_seats,
       coalesce(sc.available, 0) AS available, coalesce(sc.held, 0) AS held,
       coalesce(sc.booked, 0) AS booked, coalesce(c.n, 0) AS confirmed_bookings,
       coalesce(d.n, 0) AS duplicate_seat_assignments, coalesce(o.n, 0) AS orphan_holds,
       coalesce(u.n, 0) AS confirmed_without_booked_seat
  FROM trains t
  LEFT JOIN seat_counts sc ON sc.train_id = t.id
  LEFT JOIN confirmed c    ON c.train_id = t.id
  LEFT JOIN duplicates d   ON d.train_id = t.id
  LEFT JOIN orphans o      ON o.train_id = t.id
  LEFT JOIN unbooked u     ON u.train_id = t.id
 ORDER BY t.id
"""
)
LIST_TRAINS_SQL = text(
    """
SELECT t.*, (SELECT count(*) FROM seats s WHERE s.train_id = t.id AND s.status = 'AVAILABLE')
            AS seats_left
  FROM trains t ORDER BY t.tatkal_opens_at, t.id
"""
)


def _train(row: RowMapping) -> Train:
    return Train(
        id=row["id"],
        name=row["name"],
        journey_date=row["journey_date"],
        tatkal_opens_at=row["tatkal_opens_at"],
        fare_paise=row["fare_paise"],
        total_seats=row["total_seats"],
    )


def _booking(row: RowMapping) -> Booking:
    return Booking(
        id=row["id"],
        train_id=row["train_id"],
        seat_no=row["seat_no"],
        user_id=row["user_id"],
        passenger_name=row["passenger_name"],
        passenger_age=row["passenger_age"],
        status=BookingStatus(row["status"]),
        idempotency_key=row["idempotency_key"],
        payment_id=row["payment_id"],
        failure_reason=row["failure_reason"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class PgBookingStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get_train(self, train_id: str) -> Train | None:
        async with self._engine.connect() as conn:
            row = (
                (await conn.execute(text("SELECT * FROM trains WHERE id = :id"), {"id": train_id}))
                .mappings()
                .first()
            )
        return _train(row) if row else None

    async def list_trains(self) -> list[TrainWithAvailability]:
        async with self._engine.connect() as conn:
            rows = (await conn.execute(LIST_TRAINS_SQL)).mappings().all()
        return [TrainWithAvailability(_train(r), int(r["seats_left"])) for r in rows]

    async def create_train(self, cmd: CreateTrain) -> Train:
        params = cmd.model_dump()
        try:
            async with self._engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO trains (id, name, journey_date, tatkal_opens_at, fare_paise,"
                        " total_seats) VALUES (:id, :name, :journey_date, :tatkal_opens_at,"
                        " :fare_paise, :total_seats)"
                    ),
                    params,
                )
                await conn.execute(
                    text(
                        "INSERT INTO seats (train_id, seat_no, status)"
                        " SELECT :id, n, 'AVAILABLE' FROM generate_series(1, :total_seats) AS n"
                    ),
                    {"id": cmd.id, "total_seats": cmd.total_seats},
                )
        except IntegrityError as exc:
            raise TrainAlreadyExists(cmd.id) from exc
        return Train(
            id=cmd.id,
            name=cmd.name,
            journey_date=cmd.journey_date,
            tatkal_opens_at=cmd.tatkal_opens_at,
            fare_paise=cmd.fare_paise,
            total_seats=cmd.total_seats,
        )

    async def reserve_seat(self, cmd: ReserveCommand) -> SeatHold | None:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    RESERVE_SQL,
                    {
                        "train_id": cmd.train_id,
                        "booking_id": cmd.booking_id,
                        "hold_until": cmd.hold_until,
                        "user_id": cmd.user_id,
                        "name": cmd.passenger_name,
                        "age": cmd.passenger_age,
                        "idem_key": cmd.idempotency_key,
                    },
                )
            ).first()
        if row is None:
            return None
        return SeatHold(booking_id=row[0], train_id=cmd.train_id, seat_no=int(row[1]))

    async def count_by_status(self, train_id: str) -> SeatCounts:
        async with self._engine.connect() as conn:
            row = (await conn.execute(COUNTS_SQL, {"train_id": train_id})).one()
        return SeatCounts(available=int(row[0]), held=int(row[1]), booked=int(row[2]))

    async def confirm(self, booking_id: UUID, payment_id: str) -> Booking:
        async with self._engine.begin() as conn:
            row = (
                (await conn.execute(CONFIRM_BOOKING_SQL, {"id": booking_id, "pid": payment_id}))
                .mappings()
                .first()
            )
            if row is not None:
                await conn.execute(
                    CONFIRM_SEAT_SQL,
                    {"t": row["train_id"], "s": row["seat_no"], "id": booking_id},
                )
                return _booking(row)
        return await self._require_booking(booking_id)

    async def fail_and_release(self, booking_id: UUID, reason: str) -> Booking:
        status = BookingStatus.EXPIRED if reason == "hold_expired" else BookingStatus.FAILED
        async with self._engine.begin() as conn:
            changed = (
                await conn.execute(
                    FAIL_BOOKING_SQL, {"id": booking_id, "status": status.value, "reason": reason}
                )
            ).first()
            if changed is not None:
                await conn.execute(RELEASE_SEAT_SQL, {"id": booking_id})
        return await self._require_booking(booking_id)

    async def get_booking(self, booking_id: UUID) -> Booking | None:
        async with self._engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text("SELECT * FROM bookings WHERE id = :id"), {"id": booking_id}
                    )
                )
                .mappings()
                .first()
            )
        return _booking(row) if row else None

    async def expired_holds(self, now: datetime, limit: int) -> list[Booking]:
        async with self._engine.connect() as conn:
            rows = (
                (await conn.execute(EXPIRED_HOLDS_SQL, {"now": now, "limit": limit}))
                .mappings()
                .all()
            )
        return [_booking(r) for r in rows]

    async def invariants(self) -> list[TrainInvariant]:
        async with self._engine.connect() as conn:
            rows = (await conn.execute(INVARIANTS_SQL)).mappings().all()
        result = []
        for r in rows:
            booked, held, total = int(r["booked"]), int(r["held"]), int(r["total_seats"])
            confirmed = int(r["confirmed_bookings"])
            result.append(
                TrainInvariant(
                    train_id=r["train_id"],
                    total_seats=total,
                    available=int(r["available"]),
                    held=held,
                    booked=booked,
                    confirmed_bookings=confirmed,
                    oversold=(booked + held > total) or (confirmed > total),
                    duplicate_seat_assignments=int(r["duplicate_seat_assignments"]),
                    orphan_holds=int(r["orphan_holds"]),
                    confirmed_without_booked_seat=int(r["confirmed_without_booked_seat"]),
                )
            )
        return result

    async def reset_train(self, train_id: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(text("DELETE FROM bookings WHERE train_id = :t"), {"t": train_id})
            await conn.execute(
                text(
                    "UPDATE seats SET status='AVAILABLE', booking_id=NULL, held_until=NULL,"
                    " updated_at=now() WHERE train_id = :t"
                ),
                {"t": train_id},
            )

    async def _require_booking(self, booking_id: UUID) -> Booking:
        booking = await self.get_booking(booking_id)
        if booking is None:
            raise BookingNotFound(booking_id)
        return booking
