"""tools/ops unit tests (plan M14): prescale logic with a mocked K8s API, seed, events."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
import structlog
from tatkal_ops import events, prescale, seed

pytestmark = pytest.mark.unit

TARGETS = [
    prescale.Target("booking-api", base_min=2, surge_min=6),
    prescale.Target("payment-mock", base_min=1, surge_min=2),
]


def apis(replicas: dict[str, int]) -> tuple[MagicMock, MagicMock]:
    autoscaling, apps = MagicMock(), MagicMock()
    apps.read_namespaced_deployment_scale.side_effect = lambda name, ns: SimpleNamespace(
        spec=SimpleNamespace(replicas=replicas[name])
    )
    return autoscaling, apps


def test_prescale_up_raises_min_and_scales_up() -> None:
    autoscaling, apps = apis({"booking-api": 2, "payment-mock": 3})
    with structlog.testing.capture_logs() as logs:
        changes = prescale.apply("up", "tatkalguard", TARGETS, autoscaling, apps)
    autoscaling.patch_namespaced_horizontal_pod_autoscaler.assert_any_call(
        "booking-api", "tatkalguard", {"spec": {"minReplicas": 6}}
    )
    apps.patch_namespaced_deployment_scale.assert_called_once_with(
        "booking-api", "tatkalguard", {"spec": {"replicas": 6}}
    )  # payment-mock already has 3 >= 2
    assert [c.scaled_to for c in changes] == [6, None]
    assert [e["min_replicas"] for e in logs if e["event"] == "prescale_applied"] == [6, 2]


def test_prescale_down_restores_base_and_never_scales() -> None:
    autoscaling, apps = apis({"booking-api": 6, "payment-mock": 2})
    changes = prescale.apply("down", "tatkalguard", TARGETS, autoscaling, apps)
    assert [c.min_replicas for c in changes] == [2, 1]
    apps.patch_namespaced_deployment_scale.assert_not_called()
    apps.read_namespaced_deployment_scale.assert_not_called()


def test_prescale_is_idempotent_and_never_below_base() -> None:
    odd = [prescale.Target("web", base_min=3, surge_min=2)]  # misconfigured surge < base
    autoscaling, apps = apis({"web": 3})
    first = prescale.apply("up", "ns", odd, autoscaling, apps)
    second = prescale.apply("up", "ns", odd, autoscaling, apps)
    assert first == second
    assert first[0].min_replicas == 3
    with pytest.raises(ValueError):
        prescale.apply("sideways", "ns", odd, autoscaling, apps)


def test_prescale_cli_reads_config(tmp_path: Path) -> None:
    cfg = tmp_path / "targets.yaml"
    cfg.write_text(
        "targets:\n  - {deployment: queue-service, base_min: 2, surge_min: 4}\n", encoding="utf-8"
    )
    assert prescale.load_targets(cfg) == [prescale.Target("queue-service", 2, 4)]
    autoscaling, apps = apis({"queue-service": 2})
    rc = prescale.main(["--mode", "up", "--config", str(cfg)], clients=lambda: (autoscaling, apps))
    assert rc == 0
    apps.patch_namespaced_deployment_scale.assert_called_once()


def _client(status: int, captured: list[httpx.Request]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(status, json={})

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(("status", "rc"), [(201, 0), (409, 0), (403, 1)])
def test_seed(status: int, rc: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_API_KEY", "k1")
    captured: list[httpx.Request] = []
    now = datetime(2026, 12, 10, 4, 25, tzinfo=UTC)
    code = seed.main(
        ["--admin-url", "http://booking-api:8000/", "--train-id", "DEMO-1", "--seats", "50",
         "--opens-in-s", "300"],
        client_factory=lambda: _client(status, captured),
        now=lambda: now,
    )  # fmt: skip
    assert code == rc
    req = captured[0]
    assert str(req.url) == "http://booking-api:8000/v1/admin/trains"
    assert req.headers["x-admin-key"] == "k1"
    body = json.loads(req.content)
    assert body["total_seats"] == 50
    assert body["tatkal_opens_at"] == "2026-12-10T04:30:00+00:00"


def test_events_cli(capsys: pytest.CaptureFixture[str]) -> None:
    rc = events.main(
        ["rollback_triggered", "--from", "bad1", "--to", "good0", "--reason", "error rate 30%"]
    )
    assert rc == 0
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["event"] == "rollback_triggered"
    assert (line["from_version"], line["to_version"]) == ("bad1", "good0")
    assert line["reasons"] == ["error rate 30%"]
    with pytest.raises(SystemExit):
        events.main(["not_an_event"])
