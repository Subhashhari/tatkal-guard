"""verify_release decision logic with mocked HTTP, ES and Kubernetes (plan M16 unit tests)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from tatkal_ops import es_queries, verify_release
from tatkal_ops.verify_release import SERVICES, Config

pytestmark = pytest.mark.unit

SHA = "abc1234"
SINCE = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def deployment(name: str, tag: str = SHA, replicas: int = 2, ready: int = 2, total: int = 2) -> Any:
    return SimpleNamespace(
        metadata=SimpleNamespace(generation=3),
        spec=SimpleNamespace(
            replicas=replicas,
            template=SimpleNamespace(
                spec=SimpleNamespace(containers=[SimpleNamespace(image=f"local/{name}:{tag}")])
            ),
        ),
        status=SimpleNamespace(
            observed_generation=3, updated_replicas=ready, ready_replicas=ready, replicas=total
        ),
    )


class FakeApps:
    def __init__(self, **overrides: Any) -> None:
        self.deps = {name: deployment(name) for name in SERVICES} | overrides

    def read_namespaced_deployment(self, name: str, namespace: str) -> Any:
        return self.deps[name]


@dataclass
class FakeCluster:
    """The web gateway, bot-detector and Elasticsearch behind one httpx.MockTransport."""

    seats: int = 50
    model_version: str = SHA
    oversold: bool = False
    es_total: int = 1000
    es_errors: int = 0
    es_down: bool = False
    block_first: int = 0
    fail_every: int = 0
    requests: list[str] = field(default_factory=list)
    bookings: int = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append(f"{request.method} {path}")
        if path == "/api/booking/v1/admin/trains":
            return httpx.Response(201, json={})
        if path.endswith("/join") or path.endswith("/status"):
            return httpx.Response(200, json={"state": "ADMITTED", "admission_token": "tok"})
        if path == "/api/booking/v1/bookings":
            self.bookings += 1
            if self.fail_every and self.bookings % self.fail_every == 0:
                return httpx.Response(500, json={"error": {"code": "INTERNAL"}})
            if self.block_first > 0:
                self.block_first -= 1
                return httpx.Response(403, json={"error": {"code": "BOT_SUSPECTED"}})
            if self.seats == 0:
                return httpx.Response(409, json={"error": {"code": "SOLD_OUT"}})
            self.seats -= 1
            return httpx.Response(201, json={"status": "CONFIRMED"})
        if path == "/api/booking/v1/admin/invariants":
            train = {
                "train_id": "VERIFY-x",
                "total_seats": 50,
                "available": 0,
                "held": 0,
                "booked": 51 if self.oversold else 50,
                "confirmed_bookings": 50,
                "oversold": self.oversold,
                "duplicate_seat_assignments": 0,
                "orphan_holds": 0,
                "confirmed_without_booked_seat": 0,
            }
            return httpx.Response(200, json={"ok": not self.oversold, "trains": [train]})
        if path == "/v1/model":
            return httpx.Response(200, json={"model_version": self.model_version})
        if path.endswith("/_search"):
            if self.es_down:
                return httpx.Response(503, json={})
            body = json.loads(request.content)
            assert {"term": {"version": SHA}} in body["query"]["bool"]["filter"]
            return httpx.Response(
                200,
                json={
                    "hits": {"total": {"value": self.es_total}},
                    "aggregations": {"server_errors": {"doc_count": self.es_errors}},
                },
            )
        return httpx.Response(404, json={})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


async def no_sleep(_: float) -> None:
    return None


def config(**kw: Any) -> Config:
    base: dict[str, Any] = {
        "image_tag": SHA,
        "model_tag": SHA,
        "since": SINCE,
        "admin_key": "k",
        "burst_attempts": 60,
        "rollout_timeout_s": 0,
    }
    return Config(**(base | kw))


async def run(cluster: FakeCluster, apps: FakeApps | None = None, **kw: Any) -> Any:
    async with cluster.client() as client:
        return await verify_release.verify(config(**kw), client, apps or FakeApps(), no_sleep)


async def test_healthy_release_passes() -> None:
    cluster = FakeCluster()
    report = await run(cluster)
    assert report.ok, report.reasons
    assert report.details["smoke"] == ["confirmed"]
    outcomes = report.details["burst"]["outcomes"]
    assert outcomes["confirmed"] == 49 and outcomes["sold_out"] == 11  # 50 seats, smoke took 1
    assert report.details["error_ratio"] == {"value": 0.0, "source": "elasticsearch"}


async def test_oversell_fails() -> None:
    report = await run(FakeCluster(oversold=True))
    assert any("oversold (51 booked of 50)" in r for r in report.reasons)


async def test_three_percent_errors_in_es_fail() -> None:
    report = await run(FakeCluster(es_total=1000, es_errors=30))
    assert report.reasons == ["5xx ratio 3.0% (elasticsearch) exceeds 2.0%"]


async def test_two_percent_errors_still_pass() -> None:
    report = await run(FakeCluster(es_total=1000, es_errors=20))
    assert report.ok, report.reasons


async def test_wrong_model_version_fails() -> None:
    report = await run(FakeCluster(model_version="old9999"))
    assert report.reasons == ["bot-detector serves model 'old9999', expected 'abc1234'"]


@pytest.mark.parametrize(
    ("dep", "reason"),
    [
        (deployment("booking-api", tag="old9999"), "booking-api runs local/booking-api:old9999"),
        (deployment("booking-api", ready=1), "booking-api has 1 updated / 1 ready of 2"),
        (deployment("booking-api", total=3), "booking-api still has 1 old pod(s)"),
    ],
)
async def test_incomplete_rollout_fails_without_traffic(dep: Any, reason: str) -> None:
    cluster = FakeCluster()
    report = await run(cluster, FakeApps(**{"booking-api": dep}))
    assert len(report.reasons) == 1 and report.reasons[0].startswith(reason)
    assert cluster.requests == []  # nothing is seeded or booked on a half-rolled-out release


async def test_few_es_requests_fall_back_to_the_burst_ratio() -> None:
    # 150 requests in ES (< 200): the burst's own measured ratio decides; every 10th booking 500s
    report = await run(FakeCluster(es_total=150, es_errors=0, fail_every=10))
    assert report.details["error_ratio"]["source"] == "burst"
    assert any("exceeds 2.0%" in r for r in report.reasons)


async def test_es_unavailable_falls_back_to_the_burst_ratio() -> None:
    report = await run(FakeCluster(es_down=True))
    assert report.ok, report.reasons
    assert report.details["es"] == "unavailable: HTTPStatusError"
    assert report.details["error_ratio"]["source"] == "burst"


async def test_one_human_false_positive_does_not_fail_the_smoke() -> None:
    report = await run(FakeCluster(block_first=1))
    assert report.details["smoke"] == ["blocked", "confirmed"]
    assert report.ok, report.reasons


async def test_smoke_fails_when_nobody_can_book() -> None:
    report = await run(FakeCluster(block_first=10_000))
    assert report.reasons[0] == "smoke booking did not confirm: ['blocked', 'blocked', 'blocked']"


def test_es_query_excludes_health_probes() -> None:
    query = es_queries.http_counts_query(SINCE, SHA)
    assert {"prefix": {"path": "/health"}} in query["query"]["bool"]["must_not"]
    assert es_queries.RequestCounts(0, 0).error_ratio == 0.0


@pytest.mark.parametrize(("cluster", "rc", "event"), [
    (FakeCluster(), 0, "release_verified"),
    (FakeCluster(model_version="old"), 1, "release_verification_failed"),
])  # fmt: skip
def test_main_exit_code_and_event(
    cluster: FakeCluster, rc: int, event: str, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--image-tag", SHA, "--model-tag", SHA, "--since", "2026-12-09T10:00:00",
            "--burst-attempts", "20", "--ingest-wait-s", "0"]  # fmt: skip
    assert verify_release.main(argv, FakeApps, cluster.client, no_sleep) == rc
    lines = [json.loads(x) for x in capsys.readouterr().out.strip().splitlines()]
    assert [x["event"] for x in lines] == [event]  # one line: per-request httpx logs are muted
    assert lines[0]["to_version"] == SHA
