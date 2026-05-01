"""
StarShield AI — Semantic Similarity Engine
============================================

Encodes post content into dense vector embeddings using Sentence-BERT,
builds a FAISS inner-product index for fast approximate nearest-neighbor
search, and extracts temporally co-occurring similar pairs as edges.

Architecture Notes
------------------
* This engine runs inside a ``ProcessPoolExecutor`` child process.
  Each worker loads its own copy of the SBERT model (~90 MB).
* The FAISS index is ephemeral — rebuilt per scan from the current
  dataset. For production with streaming data, migrate to a dedicated
  vector database (Milvus, Pinecone).

Parameters are injected from ``backend.config.settings`` via the
detection service — no hardcoded thresholds.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.preprocessing import normalize

if TYPE_CHECKING:
    import pandas as pd

logger = logging.getLogger(__name__)


class SemanticEngine:
    """
    Sentence-BERT + FAISS similarity detection engine.

    Parameters
    ----------
    model_name : str
        HuggingFace model identifier (default: ``all-MiniLM-L6-v2``).
    similarity_threshold : float
        Minimum cosine similarity to create an edge (default: 0.85).
    """

    def __init__(
        self,
        model_name: str = "all-MiniLM-L6-v2",
        similarity_threshold: float = 0.85,
    ) -> None:
        self.similarity_threshold = similarity_threshold
        logger.info("Loading SBERT model: %s", model_name)
        try:
            self.model = SentenceTransformer(model_name)
            self._embedding_dim: int = self.model.get_sentence_embedding_dimension()
            logger.info(
                "SBERT model loaded: %dd embeddings", self._embedding_dim,
            )
        except Exception:
            logger.exception("Failed to load SBERT model: %s", model_name)
            raise

    def build_embeddings(
        self,
        posts_df: pd.DataFrame,
        batch_size: int = 128,
    ) -> np.ndarray:
        """
        Encode all post content into L2-normalized dense vectors.

        Parameters
        ----------
        posts_df : pd.DataFrame
            Must contain a ``content`` column.
        batch_size : int
            Encoding batch size — tune for GPU/CPU memory.

        Returns
        -------
        np.ndarray
            Shape ``(n_posts, embedding_dim)``, L2-normalized.
        """
        texts: list[str] = posts_df["content"].fillna("").tolist()
        logger.info("Encoding %d posts (batch_size=%d)", len(texts), batch_size)

        embeddings: np.ndarray = self.model.encode(
            texts,
            batch_size=batch_size,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        embeddings = normalize(embeddings).astype(np.float32)
        logger.info("Embeddings shape: %s", embeddings.shape)
        return embeddings

    def build_faiss_index(self, embeddings: np.ndarray) -> faiss.IndexFlatIP:
        """
        Build a FAISS inner-product (cosine) index from normalized embeddings.

        Returns
        -------
        faiss.IndexFlatIP
            Flat (exact) inner-product index. For datasets > 100k posts,
            switch to ``IndexIVFFlat`` for approximate search.
        """
        dimension: int = embeddings.shape[1]
        index = faiss.IndexFlatIP(dimension)
        index.add(embeddings)
        logger.info("FAISS index built: %d vectors, %dd", index.ntotal, dimension)
        return index

    def find_similar_pairs(
        self,
        embeddings: np.ndarray,
        index: faiss.IndexFlatIP,
        posts_df: pd.DataFrame,
        time_window_minutes: int = 30,
        k: int = 5,
    ) -> list[tuple[str, str, float]]:
        """
        Find user pairs with semantically similar posts within a time window.

        For each post, queries the FAISS index for the top-``k`` nearest
        neighbors, then filters by:
          1. Cosine similarity ≥ ``self.similarity_threshold``.
          2. Temporal co-occurrence within ``time_window_minutes``.
          3. Different users (no self-edges).

        Returns
        -------
        list[tuple[str, str, float]]
            List of ``(user_a, user_b, similarity_score)`` edge triples.
        """
        distances, indices = index.search(embeddings, k)

        edges: list[tuple[str, str, float]] = []
        timestamps = posts_df["timestamp"].tolist()
        user_ids = posts_df["user_id"].tolist()

        n_posts = len(indices)
        for i in range(n_posts):
            user_i = user_ids[i]
            ts_i = timestamps[i]

            for j_idx, score in zip(indices[i], distances[i]):
                # Skip self-matches and invalid indices.
                if j_idx == i or j_idx < 0 or j_idx >= n_posts:
                    continue

                if score < self.similarity_threshold:
                    continue

                # Temporal co-occurrence filter.
                time_diff_minutes = (
                    abs((ts_i - timestamps[j_idx]).total_seconds()) / 60.0
                )
                if time_diff_minutes > time_window_minutes:
                    continue

                user_j = user_ids[j_idx]
                if user_i == user_j:
                    continue

                edges.append((user_i, user_j, float(score)))

        logger.info("Semantic edges found: %d", len(edges))
        return edges