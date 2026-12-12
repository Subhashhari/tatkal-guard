"""Evaluate a trained model on held-out data."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.metrics import roc_auc_score

from tatkal_ml.datagen import LABEL, PROFILE
from tatkal_ml.train import TrainedModel, features


@dataclass(frozen=True)
class Metrics:
    human_fpr: float
    bot_recall: float
    roc_auc: float
    stealth_recall: float
    naive_recall: float
    precision: float
    n_test: int

    def as_dict(self) -> dict[str, float]:
        return {k: float(v) for k, v in asdict(self).items()}


def _rate(mask: npt.NDArray[np.bool_], flagged: npt.NDArray[np.bool_]) -> float:
    return float(flagged[mask].mean()) if mask.any() else 0.0


def evaluate(model: TrainedModel, df: pd.DataFrame) -> Metrics:
    proba = model.predict_proba(features(df))
    flagged = proba >= model.threshold
    labels = df[LABEL].to_numpy()
    profiles = df[PROFILE].to_numpy()
    bots, humans = labels == 1, labels == 0
    auc = float(roc_auc_score(labels, proba)) if len(set(labels.tolist())) == 2 else 0.0
    true_pos = int((flagged & bots).sum())
    return Metrics(
        human_fpr=_rate(humans, flagged),
        bot_recall=_rate(bots, flagged),
        roc_auc=auc,
        stealth_recall=_rate(bots & (profiles == "stealth_bot"), flagged),
        naive_recall=_rate(bots & (profiles == "naive_bot"), flagged),
        precision=float(true_pos / flagged.sum()) if flagged.any() else 0.0,
        n_test=len(df),
    )
