"""
StarShield AI — Standalone CLI Pipeline Runner
================================================

Runs the full detection pipeline from the command line without
starting the FastAPI server. Useful for development, debugging,
and batch processing.

Usage::

    python -m detection_engine.run_pipeline
    python -m detection_engine.run_pipeline --users data/users.csv --posts data/posts.csv
    python -m detection_engine.run_pipeline --threshold 0.90 --top 20
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

import pandas as pd

from detection_engine.behavioral_engine import BehavioralEngine
from detection_engine.event_safety import EventBurstSafetyChecker
from detection_engine.fusion import fuse_risk
from detection_engine.graph_engine import GraphEngine
from detection_engine.semantic_engine import SemanticEngine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="StarShield AI — Micro-Swarm Detection Pipeline",
    )
    parser.add_argument(
        "--users", default="dataset_generator/users.csv",
        help="Path to users CSV (default: dataset_generator/users.csv)",
    )
    parser.add_argument(
        "--posts", default="dataset_generator/posts.csv",
        help="Path to posts CSV (default: dataset_generator/posts.csv)",
    )
    parser.add_argument(
        "--model", default="all-MiniLM-L6-v2",
        help="Sentence-BERT model name (default: all-MiniLM-L6-v2)",
    )
    parser.add_argument(
        "--threshold", type=float, default=0.85,
        help="Semantic similarity threshold (default: 0.85)",
    )
    parser.add_argument(
        "--contamination", type=float, default=0.08,
        help="Isolation Forest contamination (default: 0.08)",
    )
    parser.add_argument(
        "--top", type=int, default=10,
        help="Number of top suspicious users to display (default: 10)",
    )
    return parser.parse_args()


def main() -> None:
    """Run the full detection pipeline from CLI."""
    args = parse_args()
    start = time.perf_counter()

    # 1. Load data
    logger.info("Loading data: users=%s, posts=%s", args.users, args.posts)
    users_df = pd.read_csv(args.users)
    posts_df = pd.read_csv(args.posts)
    posts_df["timestamp"] = pd.to_datetime(posts_df["timestamp"])
    logger.info("Data loaded: %d users, %d posts", len(users_df), len(posts_df))

    # 2. Semantic Engine
    semantic = SemanticEngine(
        model_name=args.model,
        similarity_threshold=args.threshold,
    )
    embeddings = semantic.build_embeddings(posts_df)
    index = semantic.build_faiss_index(embeddings)
    semantic_edges = semantic.find_similar_pairs(embeddings, index, posts_df)

    # 3. Behavioral Engine
    behavior = BehavioralEngine(contamination=args.contamination)
    features = behavior.extract_features(posts_df)
    behavior_scores = behavior.compute_anomaly_scores(features)

    # 4. Graph Engine
    graph_engine = GraphEngine()
    G = graph_engine.build_graph(semantic_edges)
    degree, _, clustering, _ = graph_engine.compute_metrics(G)
    graph_scores = graph_engine.detect_star_nodes(G, degree, clustering)

    # 5. Fusion
    final_scores = fuse_risk(graph_scores, behavior_scores)

    # 6. Event Safety
    event_checker = EventBurstSafetyChecker()
    is_real_event = event_checker.is_real_event(posts_df, G)
    if is_real_event:
        logger.warning("Real-world event detected — applying 60%% safety downgrade")
        for user in final_scores:
            final_scores[user] *= 0.4

    # 7. Results
    elapsed = (time.perf_counter() - start) * 1000
    top_suspicious = sorted(
        final_scores.items(), key=lambda x: x[1], reverse=True,
    )[: args.top]

    print(f"\n{'='*60}")
    print(f" 🔥 TOP {args.top} SUSPICIOUS USERS")
    print(f" Pipeline completed in {elapsed:.0f}ms")
    print(f"{'='*60}")
    for rank, (user, score) in enumerate(top_suspicious, 1):
        bar = "█" * int(score * 40)
        print(f"  #{rank:>2}  {user[:20]:<20}  {score:.4f}  {bar}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()