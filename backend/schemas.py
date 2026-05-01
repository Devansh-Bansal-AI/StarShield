"""
StarShield AI — Pydantic v2 Response Schemas
=============================================

Strict type definitions for every API response shape. These models
serve triple duty:

1. **FastAPI response serialization** — automatic OpenAPI docs.
2. **Frontend contract** — TypeScript interfaces mirror these exactly.
3. **Runtime validation** — Pydantic v2 validates all outbound data.

No ``Any`` types. No ``dict``. Every field is explicitly typed.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


# =============================================================================
# Sub-Models (building blocks)
# =============================================================================

class ReasonBreakdown(BaseModel):
    """Explainable AI breakdown for a single flagged user."""

    semantic: str = Field(
        ..., description="Semantic similarity level: Low, Medium, High.",
    )
    behavioral: str = Field(
        ..., description="Behavioral anomaly level: Low, Medium, High.",
    )
    graph_centrality: str = Field(
        ..., description="Graph centrality level: Medium, High, Very High.",
    )
    event_safety: str = Field(
        ..., description="Event burst safety status: Passed or Mitigated.",
    )


class SuspiciousUser(BaseModel):
    """A single user flagged by the detection pipeline."""

    user_id: str = Field(..., description="Unique identifier of the flagged user.")
    risk_score: float = Field(
        ..., ge=0.0, le=1.0, description="Fused risk score in [0, 1].",
    )
    reasons: ReasonBreakdown = Field(
        ..., description="Explainable breakdown of why this user was flagged.",
    )
    influence_score: float = Field(
        default=0.0, ge=0.0, description="Degree centrality × 100.",
    )


class GraphNode(BaseModel):
    """A node in the D3.js force-directed graph."""

    id: str
    group: int = Field(..., description="1 = high-risk hub, 2 = standard.")
    influence: float = Field(..., ge=0.0, description="Centrality percentage.")


class GraphLink(BaseModel):
    """An edge in the D3.js force-directed graph."""

    source: str
    target: str


class GraphData(BaseModel):
    """Complete graph payload for the SwarmGraph component."""

    nodes: list[GraphNode] = Field(default_factory=list)
    links: list[GraphLink] = Field(default_factory=list)


class DetectionStats(BaseModel):
    """Aggregate statistics from a single detection run."""

    total_users: int = Field(..., ge=0)
    semantic_edges: int = Field(..., ge=0)
    suspicious_clusters: int = Field(..., ge=0)


class ScanMetadata(BaseModel):
    """Metadata injected by the API layer for observability."""

    scan_id: str = Field(..., description="UUID of this detection run.")
    timestamp: str = Field(..., description="ISO-8601 start time.")
    processing_time_ms: float = Field(
        ..., ge=0.0, description="Wall-clock pipeline duration.",
    )
    model_version: str = Field(..., description="API version string.")
    sbert_model: str = Field(..., description="Sentence-BERT model identifier.")


# =============================================================================
# Top-Level Response Models
# =============================================================================

class DetectionResponse(BaseModel):
    """
    Complete response from ``POST /api/v1/run-detection``.

    This is the single contract between backend and frontend.
    The TypeScript ``DetectionResult`` interface mirrors this exactly.
    """

    top_suspicious_users: list[SuspiciousUser] = Field(
        ..., description="Ranked list of flagged users.",
    )
    stats: DetectionStats
    graph_data: GraphData
    insight: str = Field(
        ..., description="Human-readable summary of the detection result.",
    )
    metadata: ScanMetadata


class HealthResponse(BaseModel):
    """Response from ``GET /health``."""

    status: str = Field(
        ..., description="'healthy' or 'degraded'.",
    )
    version: str
    uptime_seconds: float = Field(..., ge=0.0)
    database_connected: bool
    executor_workers: int = Field(..., ge=0)


class ErrorResponse(BaseModel):
    """Standardized error envelope for all 4xx/5xx responses."""

    error: str = Field(..., description="Machine-readable error code.")
    detail: str = Field(..., description="Human-readable error message.")
    request_id: str | None = Field(
        default=None, description="Correlation ID from X-Request-ID header.",
    )