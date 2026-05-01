/**
 * StarShield AI — Next.js API Route Proxy
 * =========================================
 *
 * Proxies detection requests from the browser to the FastAPI backend.
 * This avoids CORS issues and keeps the backend URL server-side only.
 *
 * The backend URL is read from the `BACKEND_URL` environment variable
 * (server-side only — no NEXT_PUBLIC_ prefix needed for API routes).
 *
 * Includes:
 * - Configurable backend URL via environment variable.
 * - 120-second timeout via AbortController (ML inference is slow).
 * - Structured error forwarding with backend headers preserved.
 */

import { NextResponse } from "next/server";

/** Backend base URL — defaults to local Docker Compose setup. */
const BACKEND_URL = process.env.BACKEND_URL || "http://localhost:8000";

/** Timeout for ML pipeline execution (2 minutes). */
const PIPELINE_TIMEOUT_MS = 120_000;

export async function POST(): Promise<NextResponse> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), PIPELINE_TIMEOUT_MS);

  try {
    const res = await fetch(`${BACKEND_URL}/run-detection`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
    });

    const data: unknown = await res.json();

    // Forward the backend's status code and observability headers.
    const response = NextResponse.json(data, { status: res.status });

    const requestId = res.headers.get("x-request-id");
    const processTime = res.headers.get("x-process-time");
    if (requestId) response.headers.set("x-request-id", requestId);
    if (processTime) response.headers.set("x-process-time", processTime);

    return response;
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      return NextResponse.json(
        {
          error: "timeout",
          detail: `Backend did not respond within ${PIPELINE_TIMEOUT_MS / 1000}s.`,
          request_id: null,
        },
        { status: 504 },
      );
    }

    const message = err instanceof Error ? err.message : "Unknown proxy error";
    return NextResponse.json(
      {
        error: "proxy_error",
        detail: `Failed to reach backend: ${message}`,
        request_id: null,
      },
      { status: 502 },
    );
  } finally {
    clearTimeout(timer);
  }
}