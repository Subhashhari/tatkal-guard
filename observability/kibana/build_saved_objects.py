"""Generate observability/kibana/saved_objects.ndjson deterministically (plan §5.6, M11).

    python observability/kibana/build_saved_objects.py [--check]

Contents: data view ``tatkalguard-logs-*``, the 9 panels of the dashboard
"TatkalGuard — Surge Control" (8 aggregation-based visualizations + 1 saved search) and the
dashboard itself. ``PANELS`` is also used by check_dashboard_data.py, so every panel's data
check runs exactly the query the panel shows.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

OUT = Path(__file__).with_name("saved_objects.ndjson")
DATA_VIEW_ID = "tatkalguard-logs"
DASHBOARD_ID = "tatkalguard-surge-control"
DASHBOARD_TITLE = "TatkalGuard — Surge Control"
KIBANA_VERSION = "8.19.0"


@dataclass(frozen=True)
class Panel:
    id: str
    title: str
    kql: str
    vis_type: str  # line | metric | histogram | table | search
    aggs: list[dict[str, Any]] = field(default_factory=list)
    required_field: str | None = None  # field that must be present for the panel to show data
    columns: tuple[str, ...] = ()
    width: int = 24
    height: int = 12


def _count() -> dict[str, Any]:
    return {"id": "1", "enabled": True, "type": "count", "schema": "metric", "params": {}}


def _metric(agg: str, field_: str, **params: Any) -> dict[str, Any]:
    return {"id": "1", "enabled": True, "type": agg, "schema": "metric",
            "params": {"field": field_, **params}}  # fmt: skip


def _histogram(interval: str) -> dict[str, Any]:
    return {
        "id": "2",
        "enabled": True,
        "type": "date_histogram",
        "schema": "segment",
        "params": {"field": "@timestamp", "interval": interval, "min_doc_count": 1,
                   "extended_bounds": {}},
    }  # fmt: skip


def _split(field_: str, size: int = 10, schema: str = "group", agg_id: str = "3") -> dict[str, Any]:
    return {
        "id": agg_id,
        "enabled": True,
        "type": "terms",
        "schema": schema,
        "params": {"field": field_, "size": size, "order": "desc", "orderBy": "1",
                   "otherBucket": False, "missingBucket": False},
    }  # fmt: skip


def _filters(filters: list[tuple[str, str]], schema: str = "group", agg_id: str = "3") -> dict:  # type: ignore[type-arg]
    return {
        "id": agg_id,
        "enabled": True,
        "type": "filters",
        "schema": schema,
        "params": {"filters": [{"input": {"query": q, "language": "kuery"}, "label": label}
                               for label, q in filters]},
    }  # fmt: skip


PANELS: tuple[Panel, ...] = (
    Panel("tg-bookings-per-sec", "Bookings per second", "event:booking_confirmed", "line",
          [_count(), _histogram("1s")]),
    Panel("tg-seats-left", "Seats left", "event:inventory_snapshot", "line",
          [_metric("max", "seats_available"), _histogram("5s"), _split("train_id")],
          required_field="seats_available"),
    Panel("tg-queue-length", "Queue length", "event:queue_snapshot", "line",
          [_metric("max", "queue_length"), _histogram("5s"), _split("train_id")],
          required_field="queue_length"),
    Panel("tg-bots-blocked", "Bots blocked (by reason)", "event:bot_blocked", "histogram",
          [_count(), _split("reasons", size=12, schema="segment", agg_id="2")],
          required_field="reasons"),
    Panel("tg-detector-accuracy", "Detector accuracy (simulation)",
          "event:bot_scored and sim_actor:*", "table",
          [_count(), _split("sim_actor", schema="bucket", agg_id="2"),
           _filters([("flagged as bot", "is_bot:true"), ("passed", "is_bot:false")],
                    schema="bucket", agg_id="3")],
          required_field="sim_actor"),
    Panel("tg-pod-scaling", "Pod scaling (pods per service)", "event:heartbeat", "line",
          [_metric("cardinality", "pod"), _histogram("30s"), _split("service")],
          required_field="pod"),
    Panel("tg-error-rate", "Error rate (5xx vs all requests)", "event:http_request", "line",
          [_count(), _histogram("10s"),
           _filters([("5xx", "status_code >= 500"), ("all", "*")])],
          required_field="status_code"),
    Panel("tg-p95-latency", "p95 latency (ms)", "event:http_request", "line",
          [_metric("percentiles", "latency_ms", percents=[95]), _histogram("10s"),
           _split("service")],
          required_field="latency_ms"),
    Panel("tg-releases", "Releases, rollbacks & models",
          "event:(release_deployed or rollback_triggered or prescale_applied or "
          "model_promoted or model_rejected or model_loaded)", "search",
          columns=("service", "event", "to_version", "model_version", "reasons"), width=48),
)  # fmt: skip


def _line_params(title: str) -> dict[str, Any]:
    return {
        "type": "line",
        "grid": {"categoryLines": False},
        "categoryAxes": [{"id": "CategoryAxis-1", "type": "category", "position": "bottom",
                          "show": True, "scale": {"type": "linear"},
                          "labels": {"show": True, "filter": True, "truncate": 100}, "title": {}}],
        "valueAxes": [{"id": "ValueAxis-1", "name": "LeftAxis-1", "type": "value",
                       "position": "left", "show": True,
                       "scale": {"type": "linear", "mode": "normal"},
                       "labels": {"show": True, "rotate": 0, "filter": False, "truncate": 100},
                       "title": {"text": title}}],
        "seriesParams": [{"show": True, "type": "line", "mode": "normal",
                          "data": {"label": title, "id": "1"}, "valueAxis": "ValueAxis-1",
                          "drawLinesBetweenPoints": True, "lineWidth": 2,
                          "interpolate": "linear", "showCircles": True}],
        "addTooltip": True, "addLegend": True, "legendPosition": "right", "times": [],
        "addTimeMarker": False, "labels": {},
        "thresholdLine": {"show": False, "value": 10, "width": 1, "style": "full",
                          "color": "#E7664C"},
    }  # fmt: skip


def _vis_params(panel: Panel) -> dict[str, Any]:
    if panel.vis_type == "line":
        return _line_params(panel.title)
    if panel.vis_type == "histogram":
        params = _line_params(panel.title)
        params["type"] = "histogram"
        params["seriesParams"][0].update({"type": "histogram", "mode": "stacked"})
        return params
    if panel.vis_type == "table":
        return {"perPage": 10, "showPartialRows": False, "showMetricsAtAllLevels": False,
                "showTotal": True, "totalFunc": "sum", "percentageCol": ""}  # fmt: skip
    raise ValueError(panel.vis_type)


def _search_source(kql: str) -> str:
    return json.dumps(
        {
            "query": {"query": kql, "language": "kuery"},
            "filter": [],
            "indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index",
        },
        sort_keys=True,
    )


def _index_ref() -> list[dict[str, str]]:
    return [
        {
            "name": "kibanaSavedObjectMeta.searchSourceJSON.index",
            "type": "index-pattern",
            "id": DATA_VIEW_ID,
        }
    ]


def _panel_object(panel: Panel) -> dict[str, Any]:
    if panel.vis_type == "search":
        return {
            "type": "search",
            "id": panel.id,
            "attributes": {
                "title": panel.title,
                "description": "",
                "columns": list(panel.columns),
                "sort": [["@timestamp", "desc"]],
                "kibanaSavedObjectMeta": {"searchSourceJSON": _search_source(panel.kql)},
            },
            "references": _index_ref(),
        }
    vis_state = {
        "title": panel.title,
        "type": panel.vis_type,
        "aggs": panel.aggs,
        "params": _vis_params(panel),
    }
    return {
        "type": "visualization",
        "id": panel.id,
        "attributes": {
            "title": panel.title,
            "description": "",
            "visState": json.dumps(vis_state, sort_keys=True),
            "uiStateJSON": "{}",
            "version": 1,
            "kibanaSavedObjectMeta": {"searchSourceJSON": _search_source(panel.kql)},
        },
        "references": _index_ref(),
    }


def _dashboard() -> dict[str, Any]:
    panels, refs, x, y, row_h = [], [], 0, 0, 0
    for i, panel in enumerate(PANELS):
        if x + panel.width > 48:
            x, y = 0, y + row_h
            row_h = 0
        panels.append(
            {
                "version": KIBANA_VERSION,
                "type": "search" if panel.vis_type == "search" else "visualization",
                "gridData": {
                    "x": x,
                    "y": y,
                    "w": panel.width,
                    "h": panel.height,
                    "i": str(i + 1),
                },
                "panelIndex": str(i + 1),
                "embeddableConfig": {},
                "panelRefName": f"panel_{i}",
            }
        )
        refs.append(
            {
                "name": f"panel_{i}",
                "type": "search" if panel.vis_type == "search" else "visualization",
                "id": panel.id,
            }
        )
        x += panel.width
        row_h = max(row_h, panel.height)
    return {
        "type": "dashboard",
        "id": DASHBOARD_ID,
        "attributes": {
            "title": DASHBOARD_TITLE,
            "description": "Bookings/sec, seats left, queue length, bots blocked, pod scaling, "
            "errors, latency and releases (plan §5.6).",
            "panelsJSON": json.dumps(panels, sort_keys=True),
            "optionsJSON": json.dumps({"useMargins": True, "hidePanelTitles": False}),
            "timeRestore": True,
            "timeFrom": "now-30m",
            "timeTo": "now",
            "refreshInterval": {"pause": False, "value": 10000},
            "version": 1,
            "kibanaSavedObjectMeta": {
                "searchSourceJSON": json.dumps(
                    {"query": {"query": "", "language": "kuery"}, "filter": []}, sort_keys=True
                )
            },
        },
        "references": refs,
    }


def build() -> list[dict[str, Any]]:
    data_view = {
        "type": "index-pattern",
        "id": DATA_VIEW_ID,
        "attributes": {"title": "tatkalguard-logs-*", "timeFieldName": "@timestamp"},
        "references": [],
    }
    return [data_view, *(_panel_object(p) for p in PANELS), _dashboard()]


def render() -> str:
    return "".join(json.dumps(obj, sort_keys=True, ensure_ascii=False) + "\n" for obj in build())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if the committed file is stale")
    args = parser.parse_args(argv)
    content = render()
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != content:
            print(f"{OUT} is stale; run build_saved_objects.py", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {OUT} ({len(PANELS)} panels)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
