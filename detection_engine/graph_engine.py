"""
StarShield AI — Graph Topology Intelligence Engine
====================================================

Builds a NetworkX graph from semantic edges and computes centrality
metrics, community structure (Louvain), and a custom star-topology
score to identify hub-and-spoke bot network patterns.

Memory Safety
-------------
A ``max_nodes`` guard prevents OOM on unexpectedly large datasets.
For graphs exceeding this limit, the engine logs a warning and
truncates to the highest-degree nodes.

Parameters are injected from ``backend.config.settings`` via the
detection service.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import community as community_louvain
import networkx as nx

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# Safety ceiling — NetworkX is in-memory and single-threaded.
_DEFAULT_MAX_NODES = 50_000


class GraphEngine:
    """
    NetworkX + Louvain graph analysis engine.

    Parameters
    ----------
    max_nodes : int
        Maximum number of nodes before the engine refuses to process
        (prevents OOM). Default: 50,000.
    """

    def __init__(self, max_nodes: int = _DEFAULT_MAX_NODES) -> None:
        self.max_nodes = max_nodes

    def build_graph(
        self,
        semantic_edges: list[tuple[str, str, float]],
    ) -> nx.Graph:
        """
        Construct an undirected weighted graph from semantic edge triples.

        Parameters
        ----------
        semantic_edges : list[tuple[str, str, float]]
            ``(user_a, user_b, similarity_score)`` triples from the
            semantic engine.

        Returns
        -------
        nx.Graph
            Undirected graph with ``weight`` edge attributes.

        Raises
        ------
        ValueError
            If the resulting graph exceeds ``max_nodes``.
        """
        G = nx.Graph()

        for u1, u2, weight in semantic_edges:
            if u1 != u2:
                G.add_edge(u1, u2, weight=weight)

        if G.number_of_nodes() > self.max_nodes:
            logger.error(
                "Graph exceeds max_nodes limit: %d > %d. Truncating.",
                G.number_of_nodes(), self.max_nodes,
            )
            # Keep only the top-degree nodes to preserve the most
            # structurally important part of the graph.
            degrees = sorted(G.degree, key=lambda x: x[1], reverse=True)
            keep_nodes = {n for n, _ in degrees[: self.max_nodes]}
            remove_nodes = set(G.nodes) - keep_nodes
            G.remove_nodes_from(remove_nodes)
            logger.warning("Graph truncated to %d nodes", G.number_of_nodes())

        logger.info(
            "Graph built: %d nodes, %d edges",
            G.number_of_nodes(), G.number_of_edges(),
        )
        return G

    def compute_metrics(
        self, G: nx.Graph,
    ) -> tuple[
        dict[str, float],
        dict[str, float],
        dict[str, float],
        dict[str, int],
    ]:
        """
        Compute centrality metrics and community structure.

        Returns
        -------
        tuple
            ``(degree_centrality, betweenness_centrality,
            clustering_coefficient, community_partition)``
        """
        if G.number_of_nodes() == 0:
            logger.warning("Empty graph — returning empty metrics")
            return {}, {}, {}, {}

        degree = nx.degree_centrality(G)

        # Betweenness is O(V*E) — expensive on large graphs.
        # Use approximate betweenness for graphs > 5000 nodes.
        if G.number_of_nodes() > 5000:
            logger.info(
                "Large graph (%d nodes) — using approximate betweenness (k=500)",
                G.number_of_nodes(),
            )
            betweenness = nx.betweenness_centrality(G, k=500)
        else:
            betweenness = nx.betweenness_centrality(G)

        clustering = nx.clustering(G)
        partition: dict[str, int] = community_louvain.best_partition(G)

        n_communities = len(set(partition.values()))
        logger.info(
            "Metrics computed: %d communities detected (Louvain)",
            n_communities,
        )

        return degree, betweenness, clustering, partition

    def detect_star_nodes(
        self,
        G: nx.Graph,
        degree: dict[str, float],
        clustering: dict[str, float],
    ) -> dict[str, float]:
        """
        Score each node for star-topology hub characteristics.

        The star score identifies nodes that are:
          - High degree centrality (connected to many nodes).
          - Low clustering coefficient (neighbors don't know each other).
          - Neighbors have low degree (spoke pattern).

        Formula::

            score = 0.5 × degree + 0.3 × (1 - clustering) +
                    0.2 × (1 / (avg_neighbor_degree + 1))

        Returns
        -------
        dict[str, float]
            ``user_id`` → star score in [0, 1].
        """
        star_scores: dict[str, float] = {}

        for node in G.nodes():
            deg = degree.get(node, 0.0)
            cluster_coeff = clustering.get(node, 0.0)
            neighbors = list(G.neighbors(node))

            if len(neighbors) == 0:
                star_scores[node] = 0.0
                continue

            avg_neighbor_degree = (
                sum(dict(G.degree(neighbors)).values()) / len(neighbors)
            )

            score = (
                deg * 0.5
                + (1.0 - cluster_coeff) * 0.3
                + (1.0 / (avg_neighbor_degree + 1.0)) * 0.2
            )

            star_scores[node] = min(score, 1.0)

        logger.info(
            "Star scores computed for %d nodes (max=%.3f)",
            len(star_scores),
            max(star_scores.values()) if star_scores else 0.0,
        )

        return star_scores