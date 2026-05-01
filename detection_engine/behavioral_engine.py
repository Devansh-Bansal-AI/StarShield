"""
StarShield AI — Behavioral Anomaly Detection Engine
=====================================================

Extracts per-user temporal posting features and fits an Isolation Forest
to identify users with anomalous behavioral patterns (e.g., machine-like
posting intervals, unusual active hours).

Feature Vector (per user)
-------------------------
1. **Mean posting interval** — average seconds between consecutive posts.
2. **Variance of posting intervals** — regularity of posting cadence.
3. **Mean active hour** — average hour-of-day of posts (0–23).
4. **Post count** — total number of posts (bots tend to cluster).
5. **Content length variance** — bots often have uniform message lengths.

Parameters are injected from ``backend.config.settings`` via the
detection service — no hardcoded thresholds.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np
from sklearn.ensemble import IsolationForest

if TYPE_CHECKING:
    import pandas as pd

logger = logging.getLogger(__name__)


class BehavioralEngine:
    """
    Isolation Forest anomaly detector on user posting behavior.

    Parameters
    ----------
    contamination : float
        Expected proportion of anomalous users (default: 0.08 = 8%).
    """

    def __init__(self, contamination: float = 0.08) -> None:
        self.contamination = contamination

    def extract_features(
        self, posts_df: pd.DataFrame,
    ) -> dict[str, list[float]]:
        """
        Build a 5-dimensional feature vector for each user.

        Parameters
        ----------
        posts_df : pd.DataFrame
            Must contain ``user_id``, ``timestamp``, and ``content`` columns.

        Returns
        -------
        dict[str, list[float]]
            Mapping of ``user_id`` → ``[mean_interval, var_interval,
            mean_hour, post_count, content_len_var]``.
        """
        features: dict[str, list[float]] = {}
        grouped = posts_df.groupby("user_id")

        for user_id, group in grouped:
            timestamps = sorted(group["timestamp"])
            intervals = np.diff([t.timestamp() for t in timestamps])

            avg_interval = float(np.mean(intervals)) if len(intervals) > 0 else 0.0
            var_interval = float(np.var(intervals)) if len(intervals) > 0 else 0.0
            active_hour = float(np.mean([t.hour for t in timestamps]))
            post_count = float(len(timestamps))

            # Content length variance — bots produce uniform-length messages.
            if "content" in group.columns:
                content_lengths = group["content"].fillna("").str.len()
                content_var = float(content_lengths.var()) if len(content_lengths) > 1 else 0.0
            else:
                content_var = 0.0

            features[str(user_id)] = [
                avg_interval,
                var_interval,
                active_hour,
                post_count,
                content_var,
            ]

        logger.info("Behavioral features extracted for %d users", len(features))
        return features

    def compute_anomaly_scores(
        self, feature_dict: dict[str, list[float]],
    ) -> dict[str, float]:
        """
        Fit an Isolation Forest and return normalized anomaly scores.

        Returns
        -------
        dict[str, float]
            Mapping of ``user_id`` → anomaly score in [0, 1].
            **Higher = more suspicious** (inverted from sklearn convention).
        """
        if not feature_dict:
            logger.warning("Empty feature dict — returning no scores")
            return {}

        user_ids = list(feature_dict.keys())
        X = np.array(list(feature_dict.values()))

        if len(X) < 2:
            logger.warning("Need ≥2 users for Isolation Forest — returning zeros")
            return {uid: 0.0 for uid in user_ids}

        model = IsolationForest(
            contamination=self.contamination,
            random_state=42,
            n_jobs=-1,
        )
        model.fit(X)

        # sklearn's decision_function: higher = more normal.
        # We invert so higher = more suspicious.
        raw_scores = model.decision_function(X)
        score_range = raw_scores.max() - raw_scores.min()

        if score_range == 0:
            normalized = np.zeros_like(raw_scores)
        else:
            normalized = (raw_scores - raw_scores.min()) / score_range

        # Invert: 1 - normalized → higher = more anomalous.
        anomaly_scores = 1.0 - normalized

        logger.info(
            "Anomaly scores computed: min=%.3f, max=%.3f, mean=%.3f",
            anomaly_scores.min(), anomaly_scores.max(), anomaly_scores.mean(),
        )

        return dict(zip(user_ids, anomaly_scores.tolist()))