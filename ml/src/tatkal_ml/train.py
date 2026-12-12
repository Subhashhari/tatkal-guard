"""Train StandardScaler + LogisticRegression and pick the decision threshold on validation data."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from tatkal_botfeatures import FEATURE_NAMES

from tatkal_ml.datagen import LABEL


@dataclass
class TrainedModel:
    pipeline: Pipeline
    threshold: float
    feature_names: tuple[str, ...]
    val_fpr: float

    def predict_proba(self, x: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        proba: npt.NDArray[np.float64] = self.pipeline.predict_proba(x)[:, 1]
        return proba


def split(df: pd.DataFrame, seed: int, test_size: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    a, b = train_test_split(df, test_size=test_size, random_state=seed, stratify=df[LABEL])
    return a.reset_index(drop=True), b.reset_index(drop=True)


def select_threshold(human_proba: npt.NDArray[np.float64], max_fpr: float) -> float:
    """Smallest t such that the share of humans with probability >= t is <= max_fpr."""
    if human_proba.size == 0:
        return 0.5
    ordered = np.sort(human_proba)[::-1]
    allowed = int(np.floor(max_fpr * ordered.size))
    if allowed >= ordered.size:
        return 0.0
    return float(np.nextafter(ordered[allowed], 1.0))


def features(df: pd.DataFrame) -> npt.NDArray[np.float64]:
    matrix: npt.NDArray[np.float64] = df[list(FEATURE_NAMES)].to_numpy(dtype=np.float64)
    return matrix


def train(df: pd.DataFrame, seed: int, max_fpr: float) -> TrainedModel:
    """``df`` holds the train+validation share (80 % of the data); it is split 75/25 here so the
    overall split is 60/20/20 with the caller's held-out test set."""
    fit_df, val_df = split(df, seed, test_size=0.25)
    pipeline = Pipeline(
        [
            ("scale", StandardScaler()),
            ("clf", LogisticRegression(max_iter=2000, random_state=seed)),
        ]
    )
    pipeline.fit(features(fit_df), fit_df[LABEL].to_numpy())
    model = TrainedModel(pipeline, 0.5, FEATURE_NAMES, 0.0)
    val_proba = model.predict_proba(features(val_df))
    humans = val_proba[val_df[LABEL].to_numpy() == 0]
    model.threshold = select_threshold(humans, max_fpr)
    model.val_fpr = float(np.mean(humans >= model.threshold)) if humans.size else 0.0
    return model
