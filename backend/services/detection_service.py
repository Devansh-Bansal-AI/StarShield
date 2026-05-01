"""
StarShield AI — Detection Orchestration Service
=================================================

This is the central orchestrator that wires together all four ML engines
(Semantic, Behavioral, Graph, Fusion) and the Event Safety checker into
a single pipeline execution.

Execution Model
---------------
This function runs **inside a child process** spawned by the
``ProcessPoolExecutor`` in ``main.py``. It must:

  1. Be importable as a module-level function (pickling constraint).
  2. Import all dependencies inside the function body so each worker
     process gets its own copies (no shared mutable state).
  3. Return a plain ``dict`` (JSON-serializable, picklable).

The ``run_detection()`` function reads its configuration from
``backend.config.settings`` at call time. Since each worker is a
separate process, the settings singleton is re-initialized per worker,
which correctly reads environment variables set by Docker Compose.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def run_detection() -> dict[str, Any]:
    """
    Execute the full micro-swarm detection pipeline.

    This function is the **single entry point** called by the
    ``ProcessPoolExecutor`` from ``main.py``. All imports are
    performed inside the function body to ensure clean per-process
    module initialization.

    Returns
    -------
    dict[str, Any]
        Detection results matching the shape expected by
        ``backend.schemas.DetectionResponse``. Keys:

        - ``top_suspicious_users`` — List of enriched user dicts.
        - ``stats`` — Aggregate scan statistics.
        - ``graph_data`` — Nodes + links for D3.js visualization.
        - ``insight`` — Human-readable summary string.
    """
    # ---- Lazy imports (per-process initialization) ----
    import networkx as nx
    import pandas as pd

    from backend.config import settings
    from detection_engine.behavioral_engine import BehavioralEngine
    from detection_engine.event_safety import EventBurstSafetyChecker
    from detection_engine.fusion import fuse_risk
    from detection_engine.graph_engine import GraphEngine
    from detection_engine.semantic_engine import SemanticEngine

    pipeline_start = time.perf_counter()

    # ================================================================
    # 1. DATA LOADING
    # ================================================================
    root_dir = Path(__file__).resolve().parent.parent.parent
    users_csv = root_dir / settings.users_csv_path
    posts_csv = root_dir / settings.posts_csv_path

    logger.info("Loading data: users=%s, posts=%s", users_csv, posts_csv)

    users_df = pd.read_csv(users_csv)
    posts_df = pd.read_csv(posts_csv)
    posts_df["timestamp"] = pd.to_datetime(posts_df["timestamp"])

    total_users = len(users_df)
    logger.info("Data loaded: %d users, %d posts", total_users, len(posts_df))

    # ================================================================
    # 2. SEMANTIC ENGINE
    # ================================================================
    semantic = SemanticEngine(
        model_name=settings.sbert_model_name,
        similarity_threshold=settings.similarity_threshold,
    )
    embeddings = semantic.build_embeddings(posts_df)
    index = semantic.build_faiss_index(embeddings)
    semantic_edges = semantic.find_similar_pairs(
        embeddings, index, posts_df,
        time_window_minutes=settings.time_window_minutes,
    )

    # ================================================================
    # 3. BEHAVIORAL ENGINE
    # ================================================================
    behavior = BehavioralEngine(
        contamination=settings.isolation_forest_contamination,
    )
    features = behavior.extract_features(posts_df)
    behavior_scores = behavior.compute_anomaly_scores(features)

    # ================================================================
    # 4. GRAPH ENGINE
    # ================================================================
    graph_engine = GraphEngine()
    G = graph_engine.build_graph(semantic_edges)
    degree, _, clustering, _ = graph_engine.compute_metrics(G)
    graph_scores = graph_engine.detect_star_nodes(G, degree, clustering)

    # ================================================================
    # 5. FUSION
    # ================================================================
    final_scores = fuse_risk(
        graph_scores,
        behavior_scores,
        graph_weight=settings.fusion_graph_weight,
        behavioral_weight=settings.fusion_behavioral_weight,
    )

    # ================================================================
    # 6. EVENT SAFETY
    # ================================================================
    event_checker = EventBurstSafetyChecker(
        min_users=settings.event_safety_min_users,
        max_centrality=settings.event_safety_max_centrality,
        min_time_spread_minutes=settings.event_safety_min_time_spread,
    )
    is_event = event_checker.is_real_event(posts_df, G)

    if is_event:
        logger.warning("Event burst detected — applying 60%% risk reduction")
        for u in final_scores:
            final_scores[u] *= 0.4

    # ================================================================
    # 7. BUILD RESPONSE
    # ================================================================
    centrality = nx.degree_centrality(G) if G.number_of_nodes() > 0 else {}

    # Top-K suspicious users
    top_users = sorted(
        final_scores.items(), key=lambda x: x[1], reverse=True,
    )[: settings.top_k_suspicious_users]

    enriched_users: list[dict[str, Any]] = []
    for user_id, risk_score in top_users:
        b_score = behavior_scores.get(user_id, 0.0)
        g_score = graph_scores.get(user_id, 0.0)

        enriched_users.append({
            "user_id": user_id,
            "risk_score": round(risk_score, 3),
            "reasons": {
                "semantic": (
                    "High" if risk_score > 0.4 else "Medium" if risk_score > 0.2 else "Low"
                ),
                "behavioral": (
                    "High" if b_score > 0.5 else "Medium" if b_score > 0.2 else "Low"
                ),
                "graph_centrality": (
                    "Very High" if g_score > 0.6
                    else "High" if g_score > 0.3
                    else "Medium"
                ),
                "event_safety": (
                    "Mitigated (Event Detected)" if is_event else "Passed"
                ),
            },
            "influence_score": round(centrality.get(user_id, 0.0) * 100, 2),
        })

    # Graph data for D3.js
    graph_data = {
        "nodes": [
            {
                "id": str(n),
                "group": 1 if n in final_scores and final_scores[n] > 0.4 else 2,
                "influence": round(centrality.get(n, 0.0) * 100, 2),
            }
            for n in G.nodes()
        ],
        "links": [
            {"source": str(u), "target": str(v)}
            for u, v in G.edges()
        ],
    }

    # Aggregate stats
    swarm_clusters = sum(
        1 for _, score in graph_scores.items() if score > 0.5
    )

    # Insight generation
    if len(enriched_users) > 0:
        top_user = enriched_users[0]
        insight = (
            f"Star topology detected — {top_user['user_id'][:16]}... flagged as "
            f"primary hub with risk score {top_user['risk_score']:.1%}. "
            f"{len(enriched_users)} suspects across {swarm_clusters} clusters."
        )
    else:
        insight = "No significant micro-swarm activity detected in this scan."

    elapsed_ms = (time.perf_counter() - pipeline_start) * 1000
    logger.info("Pipeline completed in %.0fms", elapsed_ms)

    return {
        "top_suspicious_users": enriched_users,
        "stats": {
            "total_users": total_users,
            "semantic_edges": len(semantic_edges),
            "suspicious_clusters": swarm_clusters,
        },
        "graph_data": graph_data,
        "insight": insight,
    }