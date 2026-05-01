"""
StarShield AI — Request Middleware
===================================

Injects observability headers and structured logging into every request.

Headers Added
-------------
* ``X-Request-ID``  — UUID v4 correlation ID for distributed tracing.
* ``X-Process-Time`` — Wall-clock time in milliseconds for the request.

Logging
-------
Every request emits two structured log entries via ``structlog``:

1. ``request_started``  — method, path, client IP.
2. ``request_completed`` — status code, processing time.

Both entries share the same ``request_id`` via ``structlog.contextvars``.
"""

from __future__ import annotations

import time
import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

logger = structlog.get_logger(__name__)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """
    Starlette middleware that wraps every request with:

    1. A unique request ID (stored in ``request.state.request_id``).
    2. Structured logging of request start/end.
    3. Timing headers on the response.
    """

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint,
    ) -> Response:
        # Generate a unique correlation ID for this request.
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id

        # Bind context variables so all log entries within this request
        # automatically include the request_id, method, and path.
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=str(request.url.path),
            client=request.client.host if request.client else "unknown",
        )

        start_time = time.perf_counter()
        logger.info("request_started")

        try:
            response = await call_next(request)
        except Exception:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.exception("request_failed", process_time_ms=round(elapsed_ms, 2))
            raise

        # Calculate processing time.
        elapsed_ms = (time.perf_counter() - start_time) * 1000

        # Inject observability headers.
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time"] = f"{elapsed_ms:.2f}ms"

        logger.info(
            "request_completed",
            status_code=response.status_code,
            process_time_ms=round(elapsed_ms, 2),
        )

        return response
