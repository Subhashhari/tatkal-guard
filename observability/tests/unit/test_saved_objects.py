"""build_saved_objects.py output is deterministic, valid and complete (plan M11)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kibana"))

import build_saved_objects as bso
import check_dashboard_data as cdd

pytestmark = pytest.mark.unit


def objects() -> list[dict[str, object]]:
    return [json.loads(line) for line in bso.render().splitlines()]


def test_render_is_deterministic_and_matches_committed_file() -> None:
    assert bso.render() == bso.render()
    assert bso.main(["--check"]) == 0, "saved_objects.ndjson is stale"


def test_every_line_is_json_and_kinds_are_complete() -> None:
    objs = objects()
    kinds = [o["type"] for o in objs]
    assert kinds.count("index-pattern") == 1
    assert kinds.count("dashboard") == 1
    assert kinds.count("visualization") + kinds.count("search") == 9


def test_panels_reference_the_data_view() -> None:
    for obj in objects():
        if obj["type"] in ("visualization", "search"):
            refs = obj["references"]
            assert refs == [
                {
                    "id": bso.DATA_VIEW_ID,
                    "name": "kibanaSavedObjectMeta.searchSourceJSON.index",
                    "type": "index-pattern",
                }
            ]
            attrs = obj["attributes"]
            source = json.loads(attrs["kibanaSavedObjectMeta"]["searchSourceJSON"])  # type: ignore[index]
            assert source["query"]["language"] == "kuery"
        if obj["type"] == "visualization":
            vis = json.loads(obj["attributes"]["visState"])  # type: ignore[index]
            assert vis["aggs"] and vis["params"]


def test_dashboard_references_all_nine_panels() -> None:
    dash = next(o for o in objects() if o["type"] == "dashboard")
    panel_ids = {p.id for p in bso.PANELS}
    assert {r["id"] for r in dash["references"]} == panel_ids  # type: ignore[union-attr]
    panels = json.loads(dash["attributes"]["panelsJSON"])  # type: ignore[index]
    assert len(panels) == 9
    assert all(
        p["gridData"]["x"] >= 0 and p["gridData"]["x"] + p["gridData"]["w"] <= 48 for p in panels
    )
    titles = {p.title for p in bso.PANELS}
    for needed in (
        "Bookings per second",
        "Seats left",
        "Queue length",
        "Pod scaling (pods per service)",
    ):
        assert needed in titles


def test_kql_translation() -> None:
    assert cdd.kql_to_es("event:booking_confirmed") == {
        "bool": {"filter": [{"term": {"event": "booking_confirmed"}}]}
    }
    q = cdd.kql_to_es("event:bot_scored and sim_actor:*")
    assert q["bool"]["filter"][1] == {"exists": {"field": "sim_actor"}}
    q = cdd.kql_to_es("event:(a or b or c)")
    assert q["bool"]["filter"] == [{"terms": {"event": ["a", "b", "c"]}}]
    panel = next(p for p in bso.PANELS if p.id == "tg-seats-left")
    body = cdd.panel_query(panel, 15)
    assert {"exists": {"field": "seats_available"}} in body["query"]["bool"]["filter"]
    assert body["size"] == 0
