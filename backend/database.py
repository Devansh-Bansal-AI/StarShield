"""
StarShield AI — Async Database Layer
=====================================

Provides the SQLAlchemy 2.0 async engine, session factory, ORM models,
and utility functions for PostgreSQL persistence.

Models
------
* **DetectionRun** — One row per scan invocation. Tracks timing, stats,
  and status (pending → running → completed | failed).
* **ThreatAlert** — One row per flagged user within a scan. Stores the
  risk score and the explainable reason breakdown.

Usage
-----
::

    from backend.database import async_session_factory, DetectionRun

    async with async_session_factory() as session:
        run = DetectionRun(total_users_analyzed=600, status="completed")
        session.add(run)
        await session.commit()
"""

from __future__ import annotations

import uuid as _uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
)

from backend.config import settings


# =============================================================================
# Declarative Base
# =============================================================================

class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""
    pass


# =============================================================================
# ORM Models
# =============================================================================

class DetectionRun(Base):
    """
    Represents a single execution of the detection pipeline.

    Lifecycle: pending → running → completed | failed
    """

    __tablename__ = "detection_runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(_uuid.uuid4()),
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    processing_time_ms: Mapped[float | None] = mapped_column(
        Float, nullable=True, doc="Wall-clock time for the full pipeline.",
    )
    status: Mapped[str] = mapped_column(
        String(20), default="pending",
        doc="One of: pending, running, completed, failed.",
    )

    # --- Aggregate stats from the scan ---
    total_users_analyzed: Mapped[int] = mapped_column(Integer, default=0)
    threats_detected: Mapped[int] = mapped_column(Integer, default=0)
    semantic_edges_found: Mapped[int] = mapped_column(Integer, default=0)
    swarm_clusters: Mapped[int] = mapped_column(Integer, default=0)
    is_event_detected: Mapped[bool] = mapped_column(Boolean, default=False)
    insight: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Relationships ---
    alerts: Mapped[list["ThreatAlert"]] = relationship(
        back_populates="detection_run",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_detection_runs_started_at", "started_at"),
    )


class ThreatAlert(Base):
    """
    A single flagged user within a detection run, with explainable scores.
    """

    __tablename__ = "threat_alerts"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(_uuid.uuid4()),
    )
    detection_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("detection_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True,
    )
    risk_score: Mapped[float] = mapped_column(Float, nullable=False)

    # Explainable reason levels
    semantic_level: Mapped[str] = mapped_column(String(20), default="Low")
    behavioral_level: Mapped[str] = mapped_column(String(20), default="Low")
    graph_centrality_level: Mapped[str] = mapped_column(String(20), default="Medium")
    event_safety_status: Mapped[str] = mapped_column(String(50), default="Passed")
    influence_score: Mapped[float] = mapped_column(Float, default=0.0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
    )

    # --- Relationships ---
    detection_run: Mapped["DetectionRun"] = relationship(
        back_populates="alerts",
    )

    __table_args__ = (
        Index("ix_threat_alerts_risk_score", "risk_score"),
    )


# =============================================================================
# Engine & Session Factory
# =============================================================================

engine = create_async_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    echo=settings.db_echo,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


# =============================================================================
# Utility Functions
# =============================================================================

async def check_db_connection() -> bool:
    """
    Lightweight connectivity check for the health endpoint.

    Returns ``True`` if a ``SELECT 1`` succeeds against the database.
    """
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


async def create_tables() -> None:
    """
    Create all ORM tables if they don't exist.

    Called once during application startup. In production, use Alembic
    migrations instead of ``create_all``.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
