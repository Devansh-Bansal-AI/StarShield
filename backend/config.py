"""
StarShield AI — Centralized Configuration
==========================================

Single source of truth for every tunable parameter in the system.
Uses ``pydantic-settings`` v2 so values can be overridden via:

  1. Environment variables   (highest priority)
  2. ``.env`` file           (auto-loaded from project root)
  3. Defaults defined below  (lowest priority)

Architecture Notes
------------------
* **ML settings** control model selection and detection thresholds.
  Changing these values does NOT require a code change or redeployment —
  set them in the environment and restart the container.

* **MAX_ML_WORKERS** controls the ``ProcessPoolExecutor`` pool size.
  Each worker loads its own copy of the SBERT model (~90 MB RAM).
  On a 4-core/8 GB machine, ``2`` is the safe ceiling.

* **Database settings** default to the PostgreSQL container defined
  in ``docker-compose.yml``.  For local development without Docker,
  override ``DATABASE_URL`` to point at a local PostgreSQL instance.

Usage
-----
::

    from backend.config import settings

    print(settings.sbert_model_name)   # "all-MiniLM-L6-v2"
    print(settings.database_url)       # "postgresql+asyncpg://..."
"""

from __future__ import annotations

from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Immutable application configuration loaded once at startup."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Nested models can be set via `__`-separated env vars, e.g.
        # CORS_ORIGINS='["http://localhost:3000"]'
        extra="ignore",
    )

    # -------------------------------------------------------------------------
    # API Identity
    # -------------------------------------------------------------------------
    app_title: str = Field(
        default="StarShield AI",
        description="Application title shown in OpenAPI docs.",
    )
    app_version: str = Field(
        default="2.0.0",
        description="Semantic version of the API.",
    )
    api_v1_prefix: str = Field(
        default="/api/v1",
        description="URL prefix for all v1 API routes.",
    )
    debug: bool = Field(
        default=False,
        description="Enable debug mode. NEVER True in production.",
    )

    # -------------------------------------------------------------------------
    # Database (PostgreSQL via asyncpg)
    # -------------------------------------------------------------------------
    database_url: str = Field(
        default="postgresql+asyncpg://starshield:starshield_dev_secret@localhost:5432/starshield",
        description=(
            "SQLAlchemy async connection string. "
            "The Docker Compose default points at the `db` service."
        ),
    )
    db_pool_size: int = Field(
        default=5,
        ge=1,
        le=50,
        description="SQLAlchemy connection pool size.",
    )
    db_max_overflow: int = Field(
        default=10,
        ge=0,
        le=100,
        description="Max connections above pool_size before blocking.",
    )
    db_echo: bool = Field(
        default=False,
        description="Echo all SQL statements to the log (noisy — dev only).",
    )

    # -------------------------------------------------------------------------
    # CORS
    # -------------------------------------------------------------------------
    cors_origins: List[str] = Field(
        default=["http://localhost:3000", "http://127.0.0.1:3000"],
        description="Allowed CORS origins. Set to a strict list in production.",
    )

    # -------------------------------------------------------------------------
    # Rate Limiting
    # -------------------------------------------------------------------------
    rate_limit_default: str = Field(
        default="30/minute",
        description="Default rate limit for unauthenticated endpoints.",
    )
    rate_limit_detection: str = Field(
        default="5/minute",
        description=(
            "Rate limit for /run-detection — lower because each call "
            "triggers heavy ML inference."
        ),
    )

    # -------------------------------------------------------------------------
    # ML: Semantic Engine
    # -------------------------------------------------------------------------
    sbert_model_name: str = Field(
        default="all-MiniLM-L6-v2",
        description="HuggingFace Sentence-BERT model identifier.",
    )
    similarity_threshold: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        description="Minimum cosine similarity to create a semantic edge.",
    )
    time_window_minutes: int = Field(
        default=30,
        ge=1,
        description="Max time gap (minutes) for temporal co-occurrence filter.",
    )

    # -------------------------------------------------------------------------
    # ML: Behavioral Engine
    # -------------------------------------------------------------------------
    isolation_forest_contamination: float = Field(
        default=0.08,
        ge=0.0,
        le=0.5,
        description="Expected proportion of anomalies in the dataset.",
    )

    # -------------------------------------------------------------------------
    # ML: Fusion Engine
    # -------------------------------------------------------------------------
    fusion_graph_weight: float = Field(
        default=0.6,
        ge=0.0,
        le=1.0,
        description="Weight of graph score in the fusion formula.",
    )
    fusion_behavioral_weight: float = Field(
        default=0.4,
        ge=0.0,
        le=1.0,
        description="Weight of behavioral score in the fusion formula.",
    )

    @field_validator("fusion_behavioral_weight")
    @classmethod
    def _validate_fusion_weights(cls, v: float, info) -> float:
        """Ensure graph + behavioral weights sum to 1.0."""
        graph_w = info.data.get("fusion_graph_weight", 0.6)
        total = graph_w + v
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                f"fusion_graph_weight ({graph_w}) + fusion_behavioral_weight ({v}) "
                f"= {total}, but must equal 1.0"
            )
        return v

    # -------------------------------------------------------------------------
    # ML: Event Safety
    # -------------------------------------------------------------------------
    event_safety_min_users: int = Field(
        default=15,
        ge=1,
        description="Minimum distinct users to consider an event burst.",
    )
    event_safety_max_centrality: float = Field(
        default=0.15,
        ge=0.0,
        le=1.0,
        description="Max degree centrality before pattern is classified as bot-like.",
    )
    event_safety_min_time_spread: int = Field(
        default=90,
        ge=1,
        description="Minimum time spread (minutes) for a legitimate event.",
    )

    # -------------------------------------------------------------------------
    # ProcessPoolExecutor for CPU-bound ML tasks
    # -------------------------------------------------------------------------
    max_ml_workers: int = Field(
        default=2,
        ge=1,
        le=8,
        description=(
            "Number of processes in the executor pool. Each worker loads "
            "its own SBERT model (~90 MB). Set conservatively."
        ),
    )

    # -------------------------------------------------------------------------
    # Data Paths (relative to project root or absolute)
    # -------------------------------------------------------------------------
    users_csv_path: str = Field(
        default="dataset_generator/users.csv",
        description="Path to the users CSV dataset.",
    )
    posts_csv_path: str = Field(
        default="dataset_generator/posts.csv",
        description="Path to the posts CSV dataset.",
    )

    # -------------------------------------------------------------------------
    # Logging
    # -------------------------------------------------------------------------
    log_level: str = Field(
        default="INFO",
        description="Root log level: DEBUG, INFO, WARNING, ERROR, CRITICAL.",
    )
    log_json: bool = Field(
        default=True,
        description="Emit logs as JSON (production) vs. human-readable (dev).",
    )

    # -------------------------------------------------------------------------
    # Observability
    # -------------------------------------------------------------------------
    top_k_suspicious_users: int = Field(
        default=10,
        ge=1,
        le=100,
        description="Number of top suspicious users to return per scan.",
    )


# ---------------------------------------------------------------------------
# Singleton — instantiated once and imported everywhere.
# ---------------------------------------------------------------------------
settings = Settings()
