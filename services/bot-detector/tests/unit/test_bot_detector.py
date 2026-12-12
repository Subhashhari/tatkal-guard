"""bot-detector unit tests: model loading, scoring, reasons, readiness, API (plan M6)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import joblib
import numpy as np
import pytest
import structlog
from bot_detector.container import ModelLoader
from bot_detector.main import create_app
from bot_detector.model import LoadedModel, ModelHolder, ModelInvalid
from helpers import FakeRateCounter, copy_model, make_container, train_small_model
from tatkal_behavior import Profile, sample_telemetry
from tatkal_botfeatures import FEATURE_NAMES, RateStats, extract
from tatkal_contracts.bot import BotScoreRequest, Telemetry

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def trained(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return train_small_model(tmp_path_factory.mktemp("model"))


def score_body(**kw: object) -> dict[str, object]:
    body: dict[str, object] = {
        "request_id": "r1",
        "user_id": "user_1",
        "client_ip": "10.0.0.1",
        "user_agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/141",
        "train_id": "T-1",
        "admission_age_ms": 30_000,
        "telemetry": {
            "form_fill_ms": 25_000,
            "page_dwell_ms": 40_000,
            "mouse_moves": 120,
            "key_presses": 40,
            "paste_used": False,
            "js_enabled": True,
        },
    }
    body.update(kw)
    return body


def client(container: object) -> httpx.AsyncClient:
    app = create_app(container)  # type: ignore[arg-type]
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bd")


# ------------------------------------------------------------------ model
def test_loaded_model_matches_sklearn_pipeline(trained: Path) -> None:
    model = LoadedModel.load(trained)
    pipeline = joblib.load(trained / "model.joblib")
    rng = np.random.default_rng(0)
    for profile in Profile:
        req = BotScoreRequest.model_validate(
            score_body(telemetry=sample_telemetry(profile, rng).model_dump())
        )
        x = extract(req, RateStats(1, 5, 2, 3))
        ours, _ = model.predict(x)
        theirs = float(pipeline.predict_proba(x.reshape(1, -1))[0, 1])
        assert ours == pytest.approx(theirs, abs=1e-9)
    assert model.version == "fixture1"
    assert 0 < model.threshold < 1


def test_load_rejects_mismatched_features(trained: Path, tmp_path: Path) -> None:
    copy_model(trained, tmp_path)
    meta = json.loads((tmp_path / "metadata.json").read_text())
    meta["feature_names"] = list(reversed(FEATURE_NAMES))
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    with pytest.raises(ModelInvalid, match="feature_names"):
        LoadedModel.load(tmp_path)


def test_load_rejects_missing_files_and_bad_structure(trained: Path, tmp_path: Path) -> None:
    with pytest.raises(ModelInvalid, match="missing"):
        LoadedModel.load(tmp_path)
    copy_model(trained, tmp_path)
    joblib.dump({"not": "a pipeline"}, tmp_path / "model.joblib")
    with pytest.raises(ModelInvalid, match="structure"):
        LoadedModel.load(tmp_path)


def test_reasons_point_at_bot_like_features(trained: Path) -> None:
    model = LoadedModel.load(trained)
    bot = BotScoreRequest.model_validate(
        score_body(user_agent="python-requests/2.32", telemetry={})
    )
    prob, reasons = model.predict(extract(bot, RateStats(40, 200, 30, 50)))
    assert prob > 0.99
    assert 1 <= len(reasons) <= 3
    assert set(reasons) <= set(FEATURE_NAMES)
    human = BotScoreRequest.model_validate(score_body())
    human_prob, _ = model.predict(extract(human, RateStats(0, 2, 1, 1)))
    assert human_prob < model.threshold


def test_holder_and_loader_retry_until_files_appear(trained: Path, tmp_path: Path) -> None:
    holder = ModelHolder(tmp_path / "model")
    loader = ModelLoader(holder)
    with structlog.testing.capture_logs() as logs:
        assert loader.tick() is False
        assert holder.last_error
        copy_model(trained, tmp_path / "model")
        assert loader.tick() is True
        assert loader.tick() is True  # already loaded: no reload
    events = [e["event"] for e in logs]
    assert events == ["model_not_loaded", "model_loaded"]
    assert next(e for e in logs if e["event"] == "model_loaded")["model_version"] == "fixture1"


async def test_loader_run_sleeps_between_attempts(trained: Path, tmp_path: Path) -> None:
    holder = ModelHolder(tmp_path / "m")
    loader = ModelLoader(holder)
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)
        if len(sleeps) == 2:
            copy_model(trained, tmp_path / "m")

    await loader.run(5.0, sleep=fake_sleep)
    assert sleeps == [5.0, 5.0]
    assert holder.loaded


# ------------------------------------------------------------------ API
async def test_score_human_and_bot(trained: Path) -> None:
    rates = FakeRateCounter()
    async with client(make_container(trained, rates)) as c:
        with structlog.testing.capture_logs() as logs:
            human = await c.post("/v1/score", json=score_body())
        assert human.status_code == 200
        body = human.json()
        assert body["is_bot"] is False
        assert body["model_version"] == "fixture1"
        assert body["bot_probability"] < body["threshold"]
        assert next(e for e in logs if e["event"] == "bot_scored")["is_bot"] is False
        assert rates.calls[0][:2] == ("10.0.0.1", "user_1")

        rates.stats = RateStats(ip_req_10s=40, ip_req_60s=250, ip_distinct_users_60s=30)
        naive = Telemetry(form_fill_ms=120, page_dwell_ms=300, mouse_moves=0, key_presses=1)
        bot = await c.post(
            "/v1/score",
            json=score_body(user_agent="curl/8.11", telemetry=naive.model_dump()),
        )
        assert bot.json()["is_bot"] is True
        assert bot.json()["reasons"]


async def test_missing_telemetry_scores_high_for_naive_bot(trained: Path) -> None:
    rates = FakeRateCounter(RateStats(ip_req_10s=20, ip_req_60s=120, ip_distinct_users_60s=10))
    async with client(make_container(trained, rates)) as c:
        r = await c.post(
            "/v1/score",
            json=score_body(user_agent=None, admission_age_ms=None, telemetry={}),
        )
    assert r.json()["bot_probability"] > 0.9
    assert r.json()["is_bot"] is True


async def test_not_ready_without_model_then_ready(trained: Path, tmp_path: Path) -> None:
    container = make_container(tmp_path / "empty")
    async with client(container) as c:
        ready = await c.get("/health/ready")
        assert ready.status_code == 503
        assert ready.json()["reason"] == "model_not_loaded"
        score = await c.post("/v1/score", json=score_body())
        assert score.status_code == 503
        assert score.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
        assert (await c.get("/v1/model")).status_code == 503
        assert (await c.get("/version")).json()["model_version"] == ""

        copy_model(trained, tmp_path / "empty")
        container.loader.tick()
        assert (await c.get("/health/ready")).status_code == 200
        model = await c.get("/v1/model")
        assert model.json()["model_version"] == "fixture1"
        version = (await c.get("/version")).json()
        assert version == {
            "service": "bot-detector",
            "version": "svc1",
            "git_sha": "svc1",
            "model_version": "fixture1",
        }


async def test_invalid_request_is_400(trained: Path) -> None:
    async with client(make_container(trained)) as c:
        r = await c.post("/v1/score", json={"request_id": "r"})
    assert r.status_code == 400


def test_background_jobs_and_lazy_app(trained: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    container = make_container(trained)
    assert len(container.background()) == 1  # model loader only (RUN_BACKGROUND false)
    import bot_detector.main as main

    monkeypatch.setenv("MODEL_DIR", str(trained))
    assert main.app.title == "bot-detector"
    with pytest.raises(AttributeError):
        _ = main.nope  # type: ignore[attr-defined]


async def test_rate_counter_with_fakeredis() -> None:
    from datetime import UTC, datetime, timedelta

    import fakeredis
    from bot_detector.rate_counter import RedisRateCounter

    counter = RedisRateCounter(fakeredis.FakeAsyncRedis())
    t0 = datetime(2026, 12, 10, 4, 30, tzinfo=UTC)
    for i in range(5):
        await counter.record_and_get("1.1.1.1", f"user_{i % 2}", t0 + timedelta(seconds=i))
    stats = await counter.record_and_get("1.1.1.1", "user_0", t0 + timedelta(seconds=15))
    assert stats.ip_req_60s == 6
    assert stats.ip_req_10s == 1  # only the request at t0+15 s is inside the 10 s window
    assert stats.ip_distinct_users_60s == 2
    assert stats.user_req_60s == 4
    later = await counter.record_and_get("1.1.1.1", "user_9", t0 + timedelta(seconds=80))
    assert later.ip_req_60s == 1
    assert later.ip_distinct_users_60s == 1
