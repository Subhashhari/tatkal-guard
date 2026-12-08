from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from tatkal_common.logging import configure_logging, get_logger, redact

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    yield
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)


def _lines(out: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def test_json_log_shape(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("booking-api", "abc1234", "pod-1")
    get_logger(train_id="T-1").info("booking_confirmed", seats_available=9)
    (line,) = _lines(capsys.readouterr().out)
    assert line["event"] == "booking_confirmed"
    assert line["service"] == "booking-api"
    assert line["version"] == "abc1234"
    assert line["pod"] == "pod-1"
    assert line["level"] == "info"
    assert line["train_id"] == "T-1"
    assert line["seats_available"] == 9
    assert str(line["@timestamp"]).endswith("Z")


def test_redaction_processor_removes_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("svc", "v", "p")
    get_logger().info(
        "evt",
        authorization="Bearer x",
        Authorization="Bearer y",
        admission_token="tok",
        password="pw",
        secret_key="s",
        secretValue="s2",
        idempotency_key="0123456789abcdef",
        keep="yes",
    )
    (line,) = _lines(capsys.readouterr().out)
    for key in ("authorization", "Authorization", "admission_token", "password", "secret_key"):
        assert key not in line
    assert "secretValue" not in line
    assert line["idempotency_key"] == "01234567"
    assert line["keep"] == "yes"


def test_redact_is_pure_function() -> None:
    out = redact(None, "info", {"token": "t", "idempotency_key": 5, "x": 1})
    assert out == {"idempotency_key": 5, "x": 1}


def test_stdlib_loggers_render_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("svc", "v", None, level="DEBUG")
    logging.getLogger("uvicorn.error").warning("server starting")
    (line,) = _lines(capsys.readouterr().out)
    assert line["event"] == "server starting"
    assert line["service"] == "svc"
    assert line["pod"]  # falls back to hostname


def test_level_filtering(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("svc", "v", "p", level="WARNING")
    get_logger().info("hidden")
    get_logger().warning("shown")
    assert [line["event"] for line in _lines(capsys.readouterr().out)] == ["shown"]


def test_log_file_receives_copy(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("svc", "v", "p", log_file=str(tmp_path / "logs" / "svc.log"))
    get_logger().info("heartbeat")
    for h in logging.getLogger().handlers:
        h.flush()
    target = tmp_path / "logs" / f"svc-{os.getpid()}.log"
    assert _lines(target.read_text())[0]["event"] == "heartbeat"
    assert _lines(capsys.readouterr().out)[0]["event"] == "heartbeat"


def test_exceptions_are_rendered(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("svc", "v", "p")
    try:
        raise ValueError("boom")
    except ValueError:
        get_logger().exception("failed")
    (line,) = _lines(capsys.readouterr().out)
    assert "ValueError: boom" in str(line["exception"])
