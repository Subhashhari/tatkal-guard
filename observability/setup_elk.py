"""Load the index template into Elasticsearch and import the Kibana saved objects.

    python observability/setup_elk.py --es-url http://localhost:9200 --kibana-url http://localhost:5601

Waits for both to be available (up to --timeout seconds). Idempotent: the template is PUT and the
saved objects are imported with overwrite=true.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "elasticsearch" / "index_template.json"
SAVED_OBJECTS = ROOT / "kibana" / "saved_objects.ndjson"


def _wait(url: str, ok: str, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    last = ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                body = resp.read().decode()
                if ok in body:
                    return
                last = body[:200]
        except (urllib.error.URLError, OSError) as exc:
            last = str(exc)
        time.sleep(3)
    raise SystemExit(f"timed out waiting for {url}: {last}")


def put_template(es_url: str) -> None:
    req = urllib.request.Request(
        f"{es_url}/_index_template/tatkalguard-logs",
        data=TEMPLATE.read_bytes(),
        headers={"Content-Type": "application/json"},
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        print("index template:", json.load(resp))


def import_saved_objects(kibana_url: str) -> None:
    boundary = uuid.uuid4().hex
    body = (
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="saved_objects.ndjson"\r\n'
            "Content-Type: application/ndjson\r\n\r\n"
        ).encode()
        + SAVED_OBJECTS.read_bytes()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    req = urllib.request.Request(
        f"{kibana_url}/api/saved_objects/_import?overwrite=true",
        data=body,
        headers={"kbn-xsrf": "true", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.load(resp)
    if not result.get("success"):
        raise SystemExit(f"saved objects import failed: {json.dumps(result)[:2000]}")
    print(f"kibana: imported {result.get('successCount')} saved objects")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--es-url", default="http://localhost:9200")
    parser.add_argument("--kibana-url", default="http://localhost:5601")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--skip-kibana", action="store_true")
    args = parser.parse_args(argv)
    es, kibana = args.es_url.rstrip("/"), args.kibana_url.rstrip("/")
    _wait(f"{es}/_cluster/health", '"status"', args.timeout)
    put_template(es)
    if not args.skip_kibana:
        _wait(f"{kibana}/api/status", '"available"', args.timeout)
        import_saved_objects(kibana)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
