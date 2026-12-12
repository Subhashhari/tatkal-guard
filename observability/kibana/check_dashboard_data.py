"""Assert that every dashboard panel has data in Elasticsearch (plan M11 / M15).

    python observability/kibana/check_dashboard_data.py --es-url http://localhost:9200 \
        [--minutes 30] [--skip tg-releases]

For each panel the panel's KQL query is sent to Elasticsearch through its ``kql`` translation
below (the panels only use ``field:value``, ``field:*``, ``or`` and ``and``), and the panel's
required field must exist on at least one matching document.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_saved_objects import PANELS, Panel

INDEX = "tatkalguard-logs-*"


def kql_to_es(kql: str) -> dict[str, Any]:
    """Translate the small KQL subset used by the panels into an ES bool query."""
    must: list[dict[str, Any]] = []
    for clause in re.split(r"\s+and\s+", kql.strip()):
        field_, _, value = clause.partition(":")
        value = value.strip()
        if value == "*":
            must.append({"exists": {"field": field_}})
        elif value.startswith("(") and value.endswith(")"):
            options = [v.strip() for v in re.split(r"\s+or\s+", value[1:-1])]
            must.append({"terms": {field_: options}})
        else:
            must.append({"term": {field_: value}})
    return {"bool": {"filter": must}}


def panel_query(panel: Panel, minutes: int) -> dict[str, Any]:
    query = kql_to_es(panel.kql)
    query["bool"]["filter"].append({"range": {"@timestamp": {"gte": f"now-{minutes}m"}}})
    if panel.required_field:
        query["bool"]["filter"].append({"exists": {"field": panel.required_field}})
    return {"size": 0, "track_total_hits": True, "query": query}


def count(es_url: str, body: dict[str, Any]) -> int:
    req = urllib.request.Request(
        f"{es_url.rstrip('/')}/{INDEX}/_search",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        hits: int = json.load(resp)["hits"]["total"]["value"]
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--es-url", default="http://localhost:9200")
    parser.add_argument("--minutes", type=int, default=30)
    parser.add_argument("--skip", action="append", default=[], help="panel id to skip")
    args = parser.parse_args(argv)
    failed = []
    for panel in PANELS:
        if panel.id in args.skip:
            print(f"  [skip] {panel.title}")
            continue
        hits = count(args.es_url, panel_query(panel, args.minutes))
        status = "ok" if hits > 0 else "EMPTY"
        print(f"  [{status:>5}] {panel.title}: {hits} documents")
        if hits == 0:
            failed.append(panel.title)
    if failed:
        print("panels without data: " + ", ".join(failed), file=sys.stderr)
        return 1
    print("every dashboard panel has data")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
