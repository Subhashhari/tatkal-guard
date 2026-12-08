"""Post-deploy release verification (plan M16). Runs in the cluster as a Job (ops image).

    python -m tatkal_ops.verify_release --image-tag <sha> --model-tag <sha> \
        --since <ISO time the deploy started> [--web-url http://web:8080] ...

Steps: (a) every app Deployment fully rolled out on the new image; (b) seed VERIFY-<sha>-<time>
with 50 seats, open now; (c) smoke: join -> admitted -> book confirms; (d) burst of 300
human-profile booking attempts at concurrency 50; (e) invariants ok for all trains, and
bot-detector serves MODEL_TAG; (f) after log ingestion, the 5xx ratio of the release's
http_request events in ES (or the burst's own ratio below 200 requests) <= MAX_ERROR_RATE;
(g) log release_verified / release_verification_failed. Exit 0 / 1.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import numpy as np
from tatkal_behavior import Profile, sample_admission_age_ms, sample_telemetry, sample_user_agent
from tatkal_common.logging import configure_logging, get_logger
from tatkal_contracts.events import LogEvent

from tatkal_ops import es_queries, invariants

SERVICES = ("payment-mock", "bot-detector", "booking-api", "queue-service", "web")
Sleep = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class Config:
    image_tag: str
    model_tag: str
    since: datetime
    admin_key: str
    web_url: str = "http://web:8080"
    bot_detector_url: str = "http://bot-detector:8002"
    es_url: str = "http://elasticsearch.observability:9200"
    namespace: str = "tatkalguard"
    max_error_rate: float = 0.02
    min_requests: int = 200
    burst_attempts: int = 300
    burst_concurrency: int = 50
    verify_seats: int = 50
    ingest_wait_s: float = 30
    rollout_timeout_s: float = 300
    admission_timeout_s: float = 90
    admission_wait_cap_s: float = 40
    smoke_attempts: int = 3
    seed: int = 7


@dataclass
class Report:
    reasons: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.reasons


# --- (a) rollout -----------------------------------------------------------------------------


def rollout_problems(apps: Any, namespace: str, image_tag: str) -> list[str]:
    problems = []
    for name in SERVICES:
        dep = apps.read_namespaced_deployment(name, namespace)
        image = dep.spec.template.spec.containers[0].image
        want = int(dep.spec.replicas or 0)
        st = dep.status
        if not image.endswith(f":{image_tag}"):
            problems.append(f"{name} runs {image}, not :{image_tag}")
        elif (st.observed_generation or 0) < (dep.metadata.generation or 0):
            problems.append(f"{name} rollout not observed yet")
        elif (st.updated_replicas or 0) != want or (st.ready_replicas or 0) != want:
            problems.append(
                f"{name} has {st.updated_replicas or 0} updated / {st.ready_replicas or 0} ready"
                f" of {want}"
            )
        elif (st.replicas or 0) != want:
            problems.append(f"{name} still has {(st.replicas or 0) - want} old pod(s)")
    return problems


async def wait_for_rollout(apps: Any, cfg: Config, sleep: Sleep) -> list[str]:
    deadline = time.monotonic() + cfg.rollout_timeout_s
    while True:
        problems = rollout_problems(apps, cfg.namespace, cfg.image_tag)
        if not problems or time.monotonic() >= deadline:
            return problems
        await sleep(5)


# --- (b)-(d) traffic ---------------------------------------------------------------------------


@dataclass
class Traffic:
    statuses: Counter[int] = field(default_factory=Counter)
    outcomes: Counter[str] = field(default_factory=Counter)

    @property
    def total(self) -> int:
        return sum(self.statuses.values())

    @property
    def server_errors(self) -> int:
        return sum(n for code, n in self.statuses.items() if code >= 500)


async def seed_train(client: httpx.AsyncClient, cfg: Config, train_id: str) -> str | None:
    now = datetime.now(UTC)
    resp = await client.post(
        f"{cfg.web_url}/api/booking/v1/admin/trains",
        json={
            "id": train_id,
            "name": f"Verify {cfg.image_tag}",
            "journey_date": (now + timedelta(days=1)).date().isoformat(),
            "tatkal_opens_at": (now - timedelta(seconds=5)).isoformat(),
            "fare_paise": 100_000,
            "total_seats": cfg.verify_seats,
        },
        headers={"X-Admin-Key": cfg.admin_key},
    )
    if resp.status_code in (201, 409):
        return None
    return f"could not seed {train_id}: {resp.status_code} {resp.text[:200]}"


async def attempt_booking(
    client: httpx.AsyncClient,
    cfg: Config,
    train_id: str,
    rng: np.random.Generator,
    traffic: Traffic,
    sleep: Sleep,
) -> str:
    """One human-profile user: join, wait for admission, take human time, book. Returns the
    outcome: confirmed, sold_out, blocked, rejected:<code>, not_admitted or error:<code>."""
    user = f"verify_{uuid.uuid4().hex[:12]}"
    n = int(rng.integers(1, 2**24))
    headers = {
        "X-User-Id": user,
        "X-Sim-Client-Ip": f"10.{200 + n % 50}.{(n >> 8) % 250}.{(n >> 16) % 250 + 1}",
        "X-Sim-Actor": "verify_human",
        "User-Agent": sample_user_agent(Profile.HUMAN, rng) or "Mozilla/5.0",
    }
    queue = f"{cfg.web_url}/api/queue/v1/queue/{train_id}"

    async def call(method: str, url: str, **kw: Any) -> httpx.Response:
        resp = await client.request(method, url, headers={**headers, **kw.pop("headers", {})}, **kw)
        traffic.statuses[resp.status_code] += 1
        return resp

    deadline = time.monotonic() + cfg.admission_timeout_s
    resp = await call("POST", f"{queue}/join")
    token = None
    while time.monotonic() < deadline:
        if resp.status_code >= 500:
            return f"error:{resp.status_code}"
        body = (
            resp.json()
            if resp.headers.get("content-type", "").startswith("application/json")
            else {}
        )
        if body.get("state") == "ADMITTED":
            token = body.get("admission_token")
            break
        await sleep(1.0)
        if resp.status_code in (404, 425, 429):
            resp = await call("POST", f"{queue}/join")
        else:
            resp = await call("GET", f"{queue}/status")
    if not token:
        return "not_admitted"
    await sleep(min(sample_admission_age_ms(Profile.HUMAN, rng) / 1000, cfg.admission_wait_cap_s))
    resp = await call(
        "POST",
        f"{cfg.web_url}/api/booking/v1/bookings",
        json={
            "train_id": train_id,
            "passenger": {"name": "Verify Passenger", "age": int(rng.integers(18, 80))},
            "telemetry": sample_telemetry(Profile.HUMAN, rng).model_dump(exclude_none=True),
        },
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": uuid.uuid4().hex},
    )
    if resp.status_code == 201:
        return "confirmed"
    if resp.status_code >= 500:
        return f"error:{resp.status_code}"
    code = ""
    if resp.headers.get("content-type", "").startswith("application/json"):
        code = str(resp.json().get("error", {}).get("code", ""))
    if code in ("SOLD_OUT", "SEATS_EXHAUSTED"):
        return "sold_out"
    if resp.status_code == 403:
        return "blocked"
    return f"rejected:{resp.status_code}"


async def burst(
    client: httpx.AsyncClient, cfg: Config, train_id: str, traffic: Traffic, sleep: Sleep
) -> None:
    gate = asyncio.Semaphore(cfg.burst_concurrency)
    seeds = np.random.SeedSequence(cfg.seed).spawn(cfg.burst_attempts)

    async def one(seq: np.random.SeedSequence) -> None:
        async with gate:
            try:
                outcome = await attempt_booking(
                    client, cfg, train_id, np.random.default_rng(seq), traffic, sleep
                )
            except httpx.HTTPError as exc:
                outcome = f"transport:{type(exc).__name__}"
            traffic.outcomes[outcome] += 1

    await asyncio.gather(*(one(s) for s in seeds))


# --- verification ------------------------------------------------------------------------------


async def verify(cfg: Config, client: httpx.AsyncClient, apps: Any, sleep: Sleep) -> Report:
    report = Report()
    report.reasons += await wait_for_rollout(apps, cfg, sleep)
    if report.reasons:
        return report  # nothing else is meaningful on a half-rolled-out release

    train_id = f"VERIFY-{cfg.image_tag}-{datetime.now(UTC):%H%M%S}"[:64]
    report.details["train_id"] = train_id
    if problem := await seed_train(client, cfg, train_id):
        report.reasons.append(problem)
        return report

    smoke = Traffic()
    rng = np.random.default_rng(cfg.seed)
    smoke_outcomes = []
    for _ in range(cfg.smoke_attempts):  # a human false positive must not fail a release
        smoke_outcomes.append(await attempt_booking(client, cfg, train_id, rng, smoke, sleep))
        if smoke_outcomes[-1] == "confirmed":
            break
    report.details["smoke"] = smoke_outcomes
    if smoke_outcomes[-1] != "confirmed":
        report.reasons.append(f"smoke booking did not confirm: {smoke_outcomes}")

    traffic = Traffic()
    await burst(client, cfg, train_id, traffic, sleep)
    burst_ratio = traffic.server_errors / traffic.total if traffic.total else 0.0
    report.details["burst"] = {
        "requests": traffic.total,
        "server_errors": traffic.server_errors,
        "outcomes": dict(traffic.outcomes),
    }

    inv = await invariants.fetch(client, cfg.web_url, cfg.admin_key)
    report.reasons += invariants.problems(inv)

    model = await client.get(f"{cfg.bot_detector_url}/v1/model")
    served = model.json().get("model_version") if model.status_code == 200 else None
    report.details["model_version"] = served
    if served != cfg.model_tag:
        report.reasons.append(f"bot-detector serves model {served!r}, expected {cfg.model_tag!r}")

    await sleep(cfg.ingest_wait_s)
    ratio, source = burst_ratio, "burst"
    try:
        counts = await es_queries.http_counts(client, cfg.es_url, cfg.since, cfg.image_tag)
        report.details["es"] = {"requests": counts.total, "server_errors": counts.server_errors}
        if counts.total >= cfg.min_requests:
            ratio, source = counts.error_ratio, "elasticsearch"
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        report.details["es"] = f"unavailable: {type(exc).__name__}"
    report.details["error_ratio"] = {"value": round(ratio, 4), "source": source}
    if ratio > cfg.max_error_rate:
        report.reasons.append(f"5xx ratio {ratio:.1%} ({source}) exceeds {cfg.max_error_rate:.1%}")
    return report


def _kube_apps() -> Any:  # pragma: no cover - needs a cluster
    from kubernetes import client, config

    try:
        config.load_incluster_config()  # type: ignore[no-untyped-call]
    except config.ConfigException:
        config.load_kube_config()  # type: ignore[no-untyped-call]
    return client.AppsV1Api()


def main(
    argv: list[str] | None = None,
    apps_factory: Callable[[], Any] = _kube_apps,
    client_factory: Callable[[], httpx.AsyncClient] = lambda: httpx.AsyncClient(timeout=30),
    sleep: Sleep = asyncio.sleep,
) -> int:
    parser = argparse.ArgumentParser(prog="tatkal_ops.verify_release")
    parser.add_argument("--image-tag", required=True)
    parser.add_argument("--model-tag", required=True)
    parser.add_argument("--since", help="ISO-8601 time the deploy started (default: 15 min ago)")
    parser.add_argument("--web-url", default=Config.web_url)
    parser.add_argument("--bot-detector-url", default=Config.bot_detector_url)
    parser.add_argument("--es-url", default=Config.es_url)
    parser.add_argument("--namespace", default=Config.namespace)
    parser.add_argument("--burst-attempts", type=int, default=Config.burst_attempts)
    parser.add_argument("--ingest-wait-s", type=float, default=Config.ingest_wait_s)
    args = parser.parse_args(argv)
    since = (
        datetime.fromisoformat(args.since)
        if args.since
        else datetime.now(UTC) - timedelta(minutes=15)
    )
    cfg = Config(
        image_tag=args.image_tag,
        model_tag=args.model_tag,
        since=since if since.tzinfo else since.replace(tzinfo=UTC),
        admin_key=os.environ.get("ADMIN_API_KEY", ""),
        web_url=args.web_url.rstrip("/"),
        bot_detector_url=args.bot_detector_url.rstrip("/"),
        es_url=args.es_url.rstrip("/"),
        namespace=args.namespace,
        max_error_rate=float(os.environ.get("MAX_ERROR_RATE", "0.02")),
        burst_attempts=args.burst_attempts,
        ingest_wait_s=args.ingest_wait_s,
    )
    configure_logging("ops-verify", cfg.image_tag, None)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # ~1,200 request lines otherwise
    log = get_logger(deployment="tatkalguard")

    async def run() -> Report:
        async with client_factory() as client:
            return await verify(cfg, client, apps_factory(), sleep)

    report = asyncio.run(run())
    event = LogEvent.RELEASE_VERIFIED if report.ok else LogEvent.RELEASE_VERIFICATION_FAILED
    log.info(
        event.value,
        to_version=cfg.image_tag,
        model_version=cfg.model_tag,
        reasons=report.reasons,
        details=report.details,
    )
    return 0 if report.ok else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
