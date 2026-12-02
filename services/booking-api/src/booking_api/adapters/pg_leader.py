"""Leader election with Postgres session-level advisory locks (plan D6, booking-api loops).

The lock lives as long as the dedicated connection holding it, so a crashed pod releases it
automatically. ``ttl_ms`` is accepted for interface compatibility and ignored.
"""

from __future__ import annotations

import contextlib

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


class PgAdvisoryLeaderLock:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._held: dict[str, AsyncConnection] = {}

    async def acquire(self, name: str, ttl_ms: int) -> bool:
        del ttl_ms
        conn = self._held.get(name)
        if conn is not None:
            try:
                await conn.execute(text("SELECT 1"))
                return True
            except Exception:
                await self._drop(name)
        conn = await self._engine.connect()
        try:
            got = (
                await conn.execute(
                    text("SELECT pg_try_advisory_lock(hashtext(:name))"), {"name": name}
                )
            ).scalar_one()
            await conn.commit()
        except Exception:
            await conn.close()
            raise
        if got:
            self._held[name] = conn
            return True
        await conn.close()
        return False

    async def release(self, name: str) -> None:
        conn = self._held.pop(name, None)
        if conn is None:
            return
        try:
            await conn.execute(text("SELECT pg_advisory_unlock(hashtext(:name))"), {"name": name})
            await conn.commit()
        finally:
            await conn.close()

    async def _drop(self, name: str) -> None:
        conn = self._held.pop(name, None)
        if conn is not None:
            with contextlib.suppress(Exception):  # connection may already be broken
                await conn.close()
