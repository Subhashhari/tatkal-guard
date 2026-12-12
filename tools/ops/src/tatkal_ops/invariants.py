"""Booking invariants for every train via the admin API (plan M16 step e)."""

from __future__ import annotations

import httpx
from tatkal_contracts.booking import InvariantReport


async def fetch(client: httpx.AsyncClient, web_url: str, admin_key: str) -> InvariantReport:
    resp = await client.get(
        f"{web_url.rstrip('/')}/api/booking/v1/admin/invariants",
        headers={"X-Admin-Key": admin_key},
    )
    resp.raise_for_status()
    return InvariantReport.model_validate(resp.json())


def problems(report: InvariantReport) -> list[str]:
    """One human-readable line per broken train (empty when report.ok)."""
    out = []
    for t in report.trains:
        if t.is_ok():
            continue
        issues = []
        if t.oversold:
            issues.append(f"oversold ({t.booked} booked of {t.total_seats})")
        if t.duplicate_seat_assignments:
            issues.append(f"{t.duplicate_seat_assignments} duplicate seats")
        if t.orphan_holds:
            issues.append(f"{t.orphan_holds} orphan holds")
        if t.confirmed_without_booked_seat:
            issues.append(f"{t.confirmed_without_booked_seat} confirmed without a booked seat")
        out.append(f"invariants broken on {t.train_id}: {', '.join(issues) or 'see report'}")
    if not report.ok and not out:
        out.append("invariants report not ok")
    return out
