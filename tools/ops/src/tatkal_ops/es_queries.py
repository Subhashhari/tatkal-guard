"""Elasticsearch queries used by release verification (plan M16 step f)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

INDEX = "tatkalguard-logs-*"


@dataclass(frozen=True)
class RequestCounts:
    total: int
    server_errors: int

    @property
    def error_ratio(self) -> float:
        return self.server_errors / self.total if self.total else 0.0


def http_counts_query(since: datetime, version: str) -> dict[str, Any]:
    """http_request events of one release since `since`, excluding health probes."""
    return {
        "size": 0,
        "track_total_hits": True,
        "query": {
            "bool": {
                "filter": [
                    {"term": {"event": "http_request"}},
                    {"term": {"version": version}},
                    {"range": {"@timestamp": {"gte": since.isoformat()}}},
                ],
                "must_not": [
                    {"prefix": {"path": "/health"}},
                    {"term": {"path": "/healthz"}},
                ],
            }
        },
        "aggs": {"server_errors": {"filter": {"range": {"status_code": {"gte": 500}}}}},
    }


async def http_counts(
    client: httpx.AsyncClient, es_url: str, since: datetime, version: str
) -> RequestCounts:
    resp = await client.post(
        f"{es_url.rstrip('/')}/{INDEX}/_search", json=http_counts_query(since, version)
    )
    resp.raise_for_status()
    body = resp.json()
    return RequestCounts(
        total=int(body["hits"]["total"]["value"]),
        server_errors=int(body["aggregations"]["server_errors"]["doc_count"]),
    )
