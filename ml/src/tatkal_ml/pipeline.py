"""CLI: generate -> train -> evaluate -> gate -> write artifacts.

    python -m tatkal_ml.pipeline --gates ml/gates.yaml --out ml/artifacts --git-sha SHA
                                 [--label-noise F]

Writes model.joblib, metadata.json, metrics.json and gate.json.
Exit codes: 0 gate passed, 2 gate failed, 1 pipeline error.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import joblib
from tatkal_contracts.bot import ModelMetadata

from tatkal_ml.datagen import generate
from tatkal_ml.evaluate import Metrics, evaluate
from tatkal_ml.gate import GateResult, Gates, check
from tatkal_ml.train import TrainedModel, split, train

EXIT_PASS, EXIT_ERROR, EXIT_GATE_FAILED = 0, 1, 2


def run(gates: Gates, out: Path, git_sha: str, label_noise: float) -> tuple[Metrics, GateResult]:
    df = generate(gates.n_humans, gates.n_bots, gates.seed, label_noise, gates.stealth_share)
    rest, test = split(df, gates.seed, test_size=0.2)
    model: TrainedModel = train(rest, gates.seed, gates.threshold_target_fpr)
    metrics = evaluate(model, test)
    result = check(metrics, gates)

    out.mkdir(parents=True, exist_ok=True)
    joblib.dump(model.pipeline, out / "model.joblib")
    metadata = ModelMetadata(
        model_version=git_sha,
        git_sha=git_sha,
        trained_at=datetime.now(UTC),
        feature_names=list(model.feature_names),
        threshold=model.threshold,
        seed=gates.seed,
        metrics=metrics.as_dict(),
    )
    (out / "metadata.json").write_text(metadata.model_dump_json(indent=2) + "\n")
    (out / "metrics.json").write_text(json.dumps(metrics.as_dict(), indent=2) + "\n")
    gate_doc = {
        "passed": result.passed,
        "failures": result.failures,
        "metrics": metrics.as_dict(),
        "gates": asdict(gates),
        "label_noise": label_noise,
        "git_sha": git_sha,
    }
    (out / "gate.json").write_text(json.dumps(gate_doc, indent=2) + "\n")
    return metrics, result


def _table(metrics: Metrics, gates: Gates, result: GateResult) -> str:
    rows = [
        ("human_fpr", metrics.human_fpr, f"<= {gates.max_human_fpr}"),
        ("bot_recall", metrics.bot_recall, f">= {gates.min_bot_recall}"),
        ("roc_auc", metrics.roc_auc, f">= {gates.min_roc_auc}"),
        ("stealth_recall", metrics.stealth_recall, f">= {gates.min_stealth_recall}"),
        ("naive_recall", metrics.naive_recall, "(info)"),
        ("precision", metrics.precision, "(info)"),
    ]
    lines = [f"{'metric':<16}{'value':>10}  gate", "-" * 40]
    lines += [f"{name:<16}{value:>10.4f}  {gate}" for name, value, gate in rows]
    lines.append("-" * 40)
    lines.append("GATE PASSED" if result.passed else "GATE FAILED: " + "; ".join(result.failures))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tatkal_ml.pipeline")
    parser.add_argument("--gates", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--git-sha", required=True)
    parser.add_argument("--label-noise", type=float, default=0.0)
    args = parser.parse_args(argv)
    started = time.perf_counter()
    try:
        gates = Gates.load(args.gates)
        metrics, result = run(gates, args.out, args.git_sha, args.label_noise)
    except Exception as exc:
        print(f"ml pipeline error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(_table(metrics, gates, result))
    print(f"artifacts: {args.out}  ({time.perf_counter() - started:.1f}s)")
    return EXIT_PASS if result.passed else EXIT_GATE_FAILED


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
