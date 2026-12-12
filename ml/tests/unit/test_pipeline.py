"""ML pipeline tests (plan §6.2 ml cases)."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

import joblib
import numpy as np
import pytest
from tatkal_botfeatures import FEATURE_NAMES
from tatkal_contracts.bot import ModelMetadata
from tatkal_ml.datagen import LABEL, PROFILE, generate
from tatkal_ml.evaluate import Metrics, evaluate
from tatkal_ml.gate import Gates, check
from tatkal_ml.pipeline import EXIT_ERROR, EXIT_GATE_FAILED, EXIT_PASS, main, run
from tatkal_ml.train import features, select_threshold, split, train

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
GATES_FILE = ROOT / "ml" / "gates.yaml"


@pytest.fixture(scope="module")
def gates() -> Gates:
    return Gates.load(GATES_FILE)


@pytest.fixture(scope="module")
def small_gates(gates: Gates) -> Gates:
    return replace(gates, n_humans=5000, n_bots=1500)


def test_gates_file_matches_plan(gates: Gates) -> None:
    assert (gates.max_human_fpr, gates.min_bot_recall) == (0.02, 0.90)
    assert (gates.min_roc_auc, gates.min_stealth_recall) == (0.95, 0.75)
    assert (gates.n_humans, gates.n_bots, gates.seed) == (20000, 6000, 42)


def test_datagen_is_deterministic_and_shaped() -> None:
    a = generate(300, 100, seed=3)
    b = generate(300, 100, seed=3)
    assert a.equals(b)
    assert not a.equals(generate(300, 100, seed=4))
    assert list(a.columns) == [*FEATURE_NAMES, PROFILE, LABEL]
    assert int(a[LABEL].sum()) == 100
    assert set(a[PROFILE]) == {"human", "naive_bot", "stealth_bot"}
    assert (a[PROFILE] == "stealth_bot").sum() == 40


def test_label_noise_flips_requested_fraction() -> None:
    clean = generate(2000, 2000, seed=5).sort_values(list(FEATURE_NAMES)).reset_index(drop=True)
    noisy = generate(2000, 2000, seed=5, label_noise=0.35)
    noisy = noisy.sort_values(list(FEATURE_NAMES)).reset_index(drop=True)
    flipped = float((clean[LABEL] != noisy[LABEL]).mean())
    assert 0.32 <= flipped <= 0.38
    with pytest.raises(ValueError):
        generate(1, 1, seed=1, label_noise=1.5)


def test_no_feature_name_drift() -> None:
    df = generate(50, 50, seed=1)
    assert tuple(df.columns[: len(FEATURE_NAMES)]) == FEATURE_NAMES
    model = train(generate(600, 300, seed=2), seed=2, max_fpr=0.05)
    assert model.feature_names == FEATURE_NAMES
    assert model.pipeline.n_features_in_ == len(FEATURE_NAMES)


@pytest.mark.parametrize("max_fpr", [0.0, 0.01, 0.02, 0.1])
def test_select_threshold_respects_max_fpr(max_fpr: float) -> None:
    rng = np.random.default_rng(0)
    humans = rng.random(1000)
    t = select_threshold(humans, max_fpr)
    assert float(np.mean(humans >= t)) <= max_fpr
    # smallest such threshold: lowering to the next human score breaks the bound
    flagged_scores = np.sort(humans[humans < t])
    if flagged_scores.size and max_fpr < 1:
        assert float(np.mean(humans >= flagged_scores[-1])) > max_fpr


def test_select_threshold_edge_cases() -> None:
    assert select_threshold(np.array([]), 0.02) == 0.5
    assert select_threshold(np.array([0.3, 0.4]), 1.0) == 0.0


def test_threshold_respects_fpr_on_validation(small_gates: Gates) -> None:
    df = generate(small_gates.n_humans, small_gates.n_bots, small_gates.seed)
    rest, _ = split(df, small_gates.seed, 0.2)
    model = train(rest, small_gates.seed, small_gates.threshold_target_fpr)
    assert model.val_fpr <= small_gates.threshold_target_fpr
    assert 0.0 < model.threshold < 1.0
    proba = model.predict_proba(features(rest.head(10)))
    assert proba.shape == (10,)


def test_clean_data_passes_gate(small_gates: Gates) -> None:
    df = generate(small_gates.n_humans, small_gates.n_bots, small_gates.seed)
    rest, test = split(df, small_gates.seed, 0.2)
    metrics = evaluate(train(rest, small_gates.seed, small_gates.threshold_target_fpr), test)
    result = check(metrics, small_gates)
    assert result.passed, result.failures


def test_gate_fails_with_label_noise(small_gates: Gates) -> None:
    df = generate(small_gates.n_humans, small_gates.n_bots, small_gates.seed, label_noise=0.35)
    rest, test = split(df, small_gates.seed, 0.2)
    metrics = evaluate(train(rest, small_gates.seed, small_gates.threshold_target_fpr), test)
    result = check(metrics, small_gates)
    assert not result.passed
    assert any("bot_recall" in f for f in result.failures)


def _metrics(**kw: float) -> Metrics:
    base = {
        "human_fpr": 0.01,
        "bot_recall": 0.95,
        "roc_auc": 0.99,
        "stealth_recall": 0.9,
        "naive_recall": 1.0,
        "precision": 0.97,
        "n_test": 100,
    }
    base.update(kw)
    return Metrics(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"human_fpr": 0.03}, "human_fpr"),
        ({"bot_recall": 0.5}, "bot_recall"),
        ({"roc_auc": 0.9}, "roc_auc"),
        ({"stealth_recall": 0.5}, "stealth_recall"),
    ],
)
def test_gate_check_each_criterion(gates: Gates, override: dict[str, float], fragment: str) -> None:
    assert check(_metrics(), gates).passed
    result = check(_metrics(**override), gates)
    assert not result.passed
    assert len(result.failures) == 1
    assert fragment in result.failures[0]


def test_evaluate_handles_single_class() -> None:
    df = generate(200, 100, seed=9)
    model = train(df, seed=9, max_fpr=0.05)
    humans_only = df[df[LABEL] == 0]
    metrics = evaluate(model, humans_only)
    assert metrics.roc_auc == 0.0
    assert metrics.bot_recall == 0.0


def test_pipeline_cli_writes_artifacts_and_passes(tmp_path: Path) -> None:
    started = time.perf_counter()
    rc = main(["--gates", str(GATES_FILE), "--out", str(tmp_path), "--git-sha", "abc1234"])
    assert time.perf_counter() - started < 60
    assert rc == EXIT_PASS
    for name in ("model.joblib", "metadata.json", "metrics.json", "gate.json"):
        assert (tmp_path / name).is_file()
    meta = ModelMetadata.model_validate_json((tmp_path / "metadata.json").read_text())
    assert meta.model_version == "abc1234"
    assert meta.feature_names == list(FEATURE_NAMES)
    gate = json.loads((tmp_path / "gate.json").read_text())
    assert gate["passed"] is True
    pipeline = joblib.load(tmp_path / "model.joblib")
    assert pipeline.n_features_in_ == len(FEATURE_NAMES)


def test_pipeline_cli_exit_2_on_gate_failure(tmp_path: Path, small_gates: Gates) -> None:
    small_file = tmp_path / "gates.yaml"
    from dataclasses import asdict

    import yaml

    small_file.write_text(yaml.safe_dump(asdict(small_gates)))
    rc = main(
        [
            "--gates", str(small_file), "--out", str(tmp_path / "out"),
            "--git-sha", "bad0001", "--label-noise", "0.35",
        ]
    )  # fmt: skip
    assert rc == EXIT_GATE_FAILED
    gate = json.loads((tmp_path / "out" / "gate.json").read_text())
    assert gate["passed"] is False
    assert gate["failures"]


def test_pipeline_cli_exit_1_on_error(tmp_path: Path) -> None:
    rc = main(["--gates", str(tmp_path / "missing.yaml"), "--out", str(tmp_path), "--git-sha", "x"])
    assert rc == EXIT_ERROR


def test_run_returns_metrics(tmp_path: Path, small_gates: Gates) -> None:
    metrics, result = run(small_gates, tmp_path, "sha", 0.0)
    assert result.passed
    assert metrics.n_test == (small_gates.n_humans + small_gates.n_bots) // 5
