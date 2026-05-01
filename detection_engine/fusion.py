"""
StarShield AI — Multi-Engine Fusion
=====================================

Combines graph topology scores and behavioral anomaly scores into a
single fused risk score per user.

The fusion formula::

    risk = graph_weight × graph_score + behavioral_weight × behavioral_score

Weights are configurable via ``backend.config.settings`` and validated
at startup to sum to 1.0.

Future Work
-----------
* Add semantic similarity as a third signal channel.
* Implement confidence scoring based on signal agreement.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def fuse_risk(
    graph_scores: dict[str, float],
    behavior_scores: dict[str, float],
    graph_weight: float = 0.6,
    behavioral_weight: float = 0.4,
) -> dict[str, float]:
    """
    Fuse graph and behavioral scores into a unified risk score.

    Parameters
    ----------
    graph_scores : dict[str, float]
        Star-topology scores from the graph engine (0–1).
    behavior_scores : dict[str, float]
        Anomaly scores from the behavioral engine (0–1).
    graph_weight : float
        Weight for graph scores (default: 0.6).
    behavioral_weight : float
        Weight for behavioral scores (default: 0.4).

    Returns
    -------
    dict[str, float]
        Mapping of ``user_id`` → fused risk score in [0, 1].
    """
    # Merge all user IDs from both signal channels.
    all_users = set(graph_scores.keys()) | set(behavior_scores.keys())

    final_scores: dict[str, float] = {}
    for user in all_users:
        g = graph_scores.get(user, 0.0)
        b = behavior_scores.get(user, 0.0)

        # Clamp inputs to [0, 1] to prevent out-of-range fusion results.
        g = max(0.0, min(1.0, g))
        b = max(0.0, min(1.0, b))

        fused = graph_weight * g + behavioral_weight * b
        final_scores[user] = round(min(fused, 1.0), 6)

    logger.info(
        "Fusion complete: %d users scored (weights: graph=%.2f, behavioral=%.2f)",
        len(final_scores), graph_weight, behavioral_weight,
    )

    return final_scores