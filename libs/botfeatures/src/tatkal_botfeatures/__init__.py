"""Bot-detection features: one implementation for training and serving (plan D8)."""

from tatkal_botfeatures.extract import extract, is_headless_ua
from tatkal_botfeatures.schema import FEATURE_NAMES, RateStats

__all__ = ["FEATURE_NAMES", "RateStats", "extract", "is_headless_ua"]
