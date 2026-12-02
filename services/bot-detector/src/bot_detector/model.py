"""Model loading and explainable prediction.

The trained sklearn Pipeline (StandardScaler + LogisticRegression) is unpacked into plain numpy
parameters at load time, so a prediction is one dot product (microseconds) and the per-feature
contributions ``coef * z`` give human-readable reasons.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import numpy.typing as npt
from tatkal_botfeatures import FEATURE_NAMES
from tatkal_contracts.bot import ModelMetadata

MODEL_FILE = "model.joblib"
METADATA_FILE = "metadata.json"
MAX_REASONS = 3


class ModelInvalid(Exception):
    """The model directory is missing files or was trained on different features."""


@dataclass(frozen=True)
class LoadedModel:
    metadata: ModelMetadata
    mean: npt.NDArray[np.float64]
    scale: npt.NDArray[np.float64]
    coef: npt.NDArray[np.float64]
    intercept: float

    @property
    def threshold(self) -> float:
        return self.metadata.threshold

    @property
    def version(self) -> str:
        return self.metadata.model_version

    @classmethod
    def load(cls, model_dir: Path) -> LoadedModel:
        model_path, meta_path = model_dir / MODEL_FILE, model_dir / METADATA_FILE
        if not model_path.is_file() or not meta_path.is_file():
            raise ModelInvalid(f"model files missing in {model_dir}")
        metadata = ModelMetadata.model_validate_json(meta_path.read_text(encoding="utf-8"))
        if tuple(metadata.feature_names) != FEATURE_NAMES:
            raise ModelInvalid("model feature_names do not match FEATURE_NAMES")
        pipeline: Any = joblib.load(model_path)
        try:
            scaler, clf = pipeline.named_steps["scale"], pipeline.named_steps["clf"]
            coef = np.asarray(clf.coef_, dtype=np.float64).reshape(-1)
            scale = np.asarray(scaler.scale_, dtype=np.float64)
            mean = np.asarray(scaler.mean_, dtype=np.float64)
            intercept = float(np.asarray(clf.intercept_).reshape(-1)[0])
        except (AttributeError, KeyError, IndexError, TypeError) as exc:
            raise ModelInvalid(f"unexpected model structure: {exc}") from exc
        if not (coef.shape == mean.shape == scale.shape == (len(FEATURE_NAMES),)):
            raise ModelInvalid("model parameter shapes do not match FEATURE_NAMES")
        return cls(metadata, mean, np.where(scale == 0, 1.0, scale), coef, intercept)

    def predict(self, features: npt.NDArray[np.float64]) -> tuple[float, list[str]]:
        """Bot probability and up to three features pushing the score towards 'bot'."""
        contributions = self.coef * ((features - self.mean) / self.scale)
        logit = float(contributions.sum() + self.intercept)
        probability = 1.0 / (1.0 + math.exp(-logit)) if logit > -700 else 0.0
        order = np.argsort(contributions)[::-1][:MAX_REASONS]
        reasons = [FEATURE_NAMES[i] for i in order if contributions[i] > 0]
        return probability, reasons


class ModelHolder:
    """Holds the currently loaded model; ``try_load`` is retried until it succeeds."""

    def __init__(self, model_dir: Path) -> None:
        self.model_dir = model_dir
        self.model: LoadedModel | None = None
        self.last_error: str | None = None

    @property
    def loaded(self) -> bool:
        return self.model is not None

    def try_load(self) -> bool:
        try:
            self.model = LoadedModel.load(self.model_dir)
        except (ModelInvalid, OSError, ValueError) as exc:
            self.last_error = str(exc)
            return False
        self.last_error = None
        return True
