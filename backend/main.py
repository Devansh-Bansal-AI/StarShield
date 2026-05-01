"""
StarShield AI — FastAPI Application Entry Point
=================================================

This module is the heart of the backend. It wires together:

* **Lifespan management** — ProcessPoolExecutor + DB tables created at
  startup, gracefully shut down on SIGTERM.
* **Structured logging** — JSON logs via structlog (configurable).
* **Security middleware** — CORS whitelist, rate limiting, request IDs.
* **Async detection endpoint** — CPU-bound ML inference is offloaded to
  a ``ProcessPoolExecutor`` so the event loop stays non-blocking.
* **Backward compatibility** — ``POST /run-detection`` is preserved as
  an alias so the existing Next.js frontend works without changes.

Run locally::

    uvicorn backend.main:app --reload --port 8000

Run via Docker::

    docker-compose up --build
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncGenerator

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from backend.config import settings
from backend.database import (
    async_session_factory,
    check_db_connection,
    create_tables,
    engine,
    DetectionRun,
    ThreatAlert,
)
from backend.middleware import RequestContextMiddleware
from backend.schemas import (
    DetectionResponse,
    DetectionStats,
    ErrorResponse,
    GraphData,
    GraphLink,
    GraphNode,
    HealthResponse,
    ReasonBreakdown,
    ScanMetadata,
    SuspiciousUser,
)


# =============================================================================
# Structured Logging Configuration
# =============================================================================

def _configure_logging() -> None:
    """
    Set up structlog with JSON or console rendering based on config.

    Called once before the app starts. All subsequent ``structlog.get_logger()``
    calls inherit this configuration.
    """
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    shared_processors: list = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.format_exc_info,
    ]

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


_configure_logging()
logger = structlog.get_logger("starshield.main")


# =============================================================================
# Rate Limiter
# =============================================================================

limiter = Limiter(key_func=get_remote_address)


# =============================================================================
# ML Pipeline Executor Function (top-level for pickling)
# =============================================================================

def _run_detection_in_worker() -> dict:
    """
    Execute the full detection pipeline synchronously.

    **This function runs inside a child process** spawned by the
    ``ProcessPoolExecutor``. It must be a top-level module function
    (not a lambda or closure) so that ``pickle`` can serialize it.

    Each worker process independently loads the SBERT model and runs
    the full pipeline. This isolates ML memory from the async event loop.

    Returns
    -------
    dict
        Raw detection result dictionary from the detection service.
    """
    # Import inside the function so each worker process gets its own
    # copy of the modules and models — no shared mutable state.
    from backend.services.detection_service import run_detection
    return run_detection()


# =============================================================================
# Application Lifespan (Startup / Shutdown)
# =============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Manages the lifecycle of expensive resources.

    Startup:
        1. Create database tables (if not exist).
        2. Spin up the ProcessPoolExecutor for ML workloads.
        3. Record the boot timestamp for uptime tracking.

    Shutdown:
        1. Drain and close the ProcessPoolExecutor.
        2. Dispose of the SQLAlchemy async engine (closes connection pool).
    """
    boot_start = time.perf_counter()
    logger.info("startup_begin", version=settings.app_version)

    # 1. Database initialization
    try:
        await create_tables()
        logger.info("database_tables_ready")
    except Exception:
        logger.exception("database_init_failed")
        raise

    # 2. ProcessPoolExecutor for CPU-bound ML inference
    executor = ProcessPoolExecutor(max_workers=settings.max_ml_workers)
    app.state.ml_executor = executor
    logger.info("ml_executor_ready", max_workers=settings.max_ml_workers)

    # 3. Boot timestamp for /health uptime calculation
    app.state.started_at = time.time()

    elapsed_ms = (time.perf_counter() - boot_start) * 1000
    logger.info("startup_complete", elapsed_ms=round(elapsed_ms, 2))

    yield  # ---- Application runs here ----

    # Shutdown sequence
    logger.info("shutdown_begin")
    executor.shutdown(wait=True, cancel_futures=False)
    logger.info("ml_executor_shut_down")
    await engine.dispose()
    logger.info("database_connections_closed")
    logger.info("shutdown_complete")


# =============================================================================
# FastAPI Application
# =============================================================================

app = FastAPI(
    title=settings.app_title,
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
)

# --- Middleware (outermost = first in stack) ---
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# --- Rate limiter wiring ---
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content=ErrorResponse(
            error="rate_limit_exceeded",
            detail=f"Too many requests. Limit: {exc.detail}",
            request_id=getattr(request.state, "request_id", None),
        ).model_dump(),
    )


# =============================================================================
# Routes
# =============================================================================

@app.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """
    Enriched health check for load balancers and monitoring.

    Returns system status including database connectivity,
    executor pool state, and uptime.
    """
    db_ok = await check_db_connection()
    uptime = time.time() - getattr(request.app.state, "started_at", time.time())

    executor: ProcessPoolExecutor | None = getattr(
        request.app.state, "ml_executor", None,
    )
    worker_count = executor._max_workers if executor else 0

    status = "healthy" if db_ok else "degraded"
    return HealthResponse(
        status=status,
        version=settings.app_version,
        uptime_seconds=round(uptime, 2),
        database_connected=db_ok,
        executor_workers=worker_count,
    )


@app.post(
    f"{settings.api_v1_prefix}/run-detection",
    response_model=DetectionResponse,
    responses={429: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
@limiter.limit(settings.rate_limit_detection)
async def run_detection_v1(request: Request) -> DetectionResponse:
    """
    Execute the full micro-swarm detection pipeline.

    **Architecture:** The ML pipeline (SBERT encoding, FAISS search,
    Isolation Forest, NetworkX graph analysis) is CPU-bound. It is
    dispatched to a ``ProcessPoolExecutor`` via ``run_in_executor``
    so the FastAPI event loop remains free to serve health checks and
    concurrent requests.

    The raw result is persisted to PostgreSQL and enriched with
    observability metadata before being returned.
    """
    scan_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc)
    pipeline_start = time.perf_counter()

    logger.info("detection_pipeline_started", scan_id=scan_id)

    try:
        # Offload CPU-bound ML work to the process pool.
        loop = asyncio.get_running_loop()
        raw_result: dict = await loop.run_in_executor(
            request.app.state.ml_executor,
            _run_detection_in_worker,
        )
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - pipeline_start) * 1000
        logger.error(
            "detection_pipeline_failed",
            scan_id=scan_id,
            error=str(exc),
            elapsed_ms=round(elapsed_ms, 2),
        )

        # Persist the failed run for audit trail.
        async with async_session_factory() as session:
            failed_run = DetectionRun(
                id=scan_id,
                status="failed",
                processing_time_ms=round(elapsed_ms, 2),
                insight=f"Pipeline error: {str(exc)[:500]}",
            )
            session.add(failed_run)
            await session.commit()

        return JSONResponse(
            status_code=500,
            content=ErrorResponse(
                error="detection_failed",
                detail=f"ML pipeline error: {str(exc)}",
                request_id=getattr(request.state, "request_id", None),
            ).model_dump(),
        )

    elapsed_ms = (time.perf_counter() - pipeline_start) * 1000

    # --- Parse raw result into typed models ---
    raw_users = raw_result.get("top_suspicious_users", [])
    raw_stats = raw_result.get("stats", {})
    raw_graph = raw_result.get("graph_data", {"nodes": [], "links": []})
    insight = raw_result.get("insight", "Analysis complete.")

    suspicious_users = [
        SuspiciousUser(
            user_id=u["user_id"],
            risk_score=u["risk_score"],
            reasons=ReasonBreakdown(**u.get("reasons", {
                "semantic": "Low",
                "behavioral": "Low",
                "graph_centrality": "Medium",
                "event_safety": "Passed",
            })),
            influence_score=u.get("influence_score", 0.0),
        )
        for u in raw_users
    ]

    stats = DetectionStats(
        total_users=raw_stats.get("total_users", 0),
        semantic_edges=raw_stats.get("semantic_edges", 0),
        suspicious_clusters=raw_stats.get("suspicious_clusters", 0),
    )

    graph_data = GraphData(
        nodes=[GraphNode(**n) for n in raw_graph.get("nodes", [])],
        links=[GraphLink(**lk) for lk in raw_graph.get("links", [])],
    )

    metadata = ScanMetadata(
        scan_id=scan_id,
        timestamp=started_at.isoformat(),
        processing_time_ms=round(elapsed_ms, 2),
        model_version=settings.app_version,
        sbert_model=settings.sbert_model_name,
    )

    # --- Persist to database ---
    try:
        async with async_session_factory() as session:
            run = DetectionRun(
                id=scan_id,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                processing_time_ms=round(elapsed_ms, 2),
                status="completed",
                total_users_analyzed=stats.total_users,
                threats_detected=len(suspicious_users),
                semantic_edges_found=stats.semantic_edges,
                swarm_clusters=stats.suspicious_clusters,
                is_event_detected="Mitigated" in insight,
                insight=insight,
            )

            for su in suspicious_users:
                alert = ThreatAlert(
                    detection_run_id=scan_id,
                    user_id=su.user_id,
                    risk_score=su.risk_score,
                    semantic_level=su.reasons.semantic,
                    behavioral_level=su.reasons.behavioral,
                    graph_centrality_level=su.reasons.graph_centrality,
                    event_safety_status=su.reasons.event_safety,
                    influence_score=su.influence_score,
                )
                session.add(alert)

            session.add(run)
            await session.commit()

        logger.info(
            "detection_run_persisted",
            scan_id=scan_id,
            threats=len(suspicious_users),
        )
    except Exception:
        # Database persistence failure should NOT fail the API response.
        # The ML results are still valid — log the error and continue.
        logger.exception("detection_persistence_failed", scan_id=scan_id)

    response = DetectionResponse(
        top_suspicious_users=suspicious_users,
        stats=stats,
        graph_data=graph_data,
        insight=insight,
        metadata=metadata,
    )

    logger.info(
        "detection_pipeline_completed",
        scan_id=scan_id,
        threats=len(suspicious_users),
        elapsed_ms=round(elapsed_ms, 2),
    )

    return response


# =============================================================================
# Legacy Endpoint (backward compatibility with existing frontend)
# =============================================================================

@app.post("/run-detection", include_in_schema=False)
@limiter.limit(settings.rate_limit_detection)
async def legacy_run_detection(request: Request) -> DetectionResponse:
    """
    Backward-compatible endpoint for the existing Next.js frontend.

    The frontend's ``route.ts`` proxy calls ``POST /run-detection`` on
    the backend. This alias delegates to the canonical v1 endpoint so
    the frontend works without any changes during the migration.

    This endpoint is excluded from the OpenAPI schema (``include_in_schema=False``)
    to encourage migration to ``/api/v1/run-detection``.
    """
    return await run_detection_v1(request)
