"""
StarShield AI — Event Burst Safety Checker
============================================

Reduces false positives during real-world organic events (e.g., breaking
news, sports events, cultural moments) that naturally produce clusters
of semantically similar posts from many unrelated users.

An organic event is identified when:
  1. Many distinct users participate (≥ ``min_users``).
  2. Activity is spread over a wide time window (≥ ``min_time_spread``).
  3. No single node dominates the graph (max degree ≤ ``max_centrality``).

When an event is detected, the caller applies a 60% risk score reduction
to all flagged users.

All thresholds are configurable via ``backend.config.settings``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import networkx as nx

if TYPE_CHECKING:
    import pandas as pd

logger = logging.getLogger(__name__)


class EventBurstSafetyChecker:
    """
    False-positive reducer for organic real-world events.

    Parameters
    ----------
    min_users : int
        Minimum distinct users to consider an event burst.
    max_centrality : float
        Max degree centrality — above this, the pattern is bot-like.
    min_time_spread_minutes : int
        Minimum temporal spread (minutes) for a legitimate event.
    """

    def __init__(
        self,
        min_users: int = 15,
        max_centrality: float = 0.15,
        min_time_spread_minutes: int = 90,
    ) -> None:
        self.min_users = min_users
        self.max_centrality = max_centrality
        self.min_time_spread_minutes = min_time_spread_minutes

    def is_real_event(self, posts_df: pd.DataFrame, graph: nx.Graph) -> bool:
        """
        Determine whether the detected activity is a real-world event.

        Returns ``True`` if the pattern matches organic event characteristics
        (i.e., scores should be downgraded).

        Parameters
        ----------
        posts_df : pd.DataFrame
            Must contain ``user_id`` and ``timestamp`` columns.
        graph : nx.Graph
            The semantic similarity graph.

        Returns
        -------
        bool
            ``True`` if this looks like an organic event (reduce scores).
        """
        # Check 1: Enough distinct users?
        n_users = posts_df["user_id"].nunique()
        if n_users < self.min_users:
            logger.debug(
                "Event check FAIL: distinct users %d < %d",
                n_users, self.min_users,
            )
            return False

        # Check 2: Temporal spread wide enough?
        timestamps = posts_df["timestamp"].sort_values()
        time_spread_minutes = (
            (timestamps.iloc[-1] - timestamps.iloc[0]).total_seconds() / 60.0
        )

        if time_spread_minutes < self.min_time_spread_minutes:
            logger.debug(
                "Event check FAIL: time spread %.1f min < %d min",
                time_spread_minutes, self.min_time_spread_minutes,
            )
            return False

        # Check 3: Graph is decentralized?
        if graph.number_of_nodes() == 0:
            logger.debug("Event check PASS: empty graph → assume organic")
            return True

        degree_centrality = nx.degree_centrality(graph)
        max_degree = max(degree_centrality.values())

        if max_degree > self.max_centrality:
            logger.debug(
                "Event check FAIL: max degree centrality %.3f > %.3f (too centralized)",
                max_degree, self.max_centrality,
            )
            return False

        logger.info(
            "Event burst detected: %d users, %.1f min spread, max_degree=%.3f "
            "→ applying safety downgrade",
            n_users, time_spread_minutes, max_degree,
        )
        return True