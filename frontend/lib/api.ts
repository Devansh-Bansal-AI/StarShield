/**
 * StarShield AI — Type-Safe API Client
 * ======================================
 *
 * All backend communication flows through this module.
 * No raw `fetch` calls elsewhere in the frontend.
 *
 * Features:
 * - Strict return types (no `any`).
 * - Structured error handling with `StarShieldError`.
 * - 60-second timeout via AbortController for ML-heavy endpoints.
 *
 * @module api
 */

import type { DetectionResponse, HealthResponse } from "./types";

// =============================================================================
// Error Class
// =============================================================================

/** Structured error for failed API calls. */
export class StarShieldError extends Error {
  public readonly statusCode: number;
  public readonly requestId: string | null;

  constructor(message: string, statusCode: number, requestId: string | null = null) {
    super(message);
    this.name = "StarShieldError";
    this.statusCode = statusCode;
    this.requestId = requestId;
  }
}

// =============================================================================
// Internal Helpers
// =============================================================================

const DETECTION_TIMEOUT_MS = 120_000; // 2 minutes — SBERT + FAISS is heavy

/**
 * Wrapper around fetch with timeout and structured error handling.
 */
async function safeFetch(
  url: string,
  options: RequestInit = {},
  timeoutMs: number = 30_000,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(url, {
      ...options,
      signal: controller.signal,
    });

    if (!response.ok) {
      const requestId = response.headers.get("x-request-id");
      let detail: string;
      try {
        const body = await response.json();
        detail = body.detail || body.error || response.statusText;
      } catch {
        detail = response.statusText;
      }
      throw new StarShieldError(detail, response.status, requestId);
    }

    return response;
  } catch (err) {
    if (err instanceof StarShieldError) throw err;
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new StarShieldError(
        `Request timed out after ${timeoutMs / 1000}s. The ML pipeline may still be running.`,
        408,
      );
    }
    throw new StarShieldError(
      err instanceof Error ? err.message : "Network error — is the backend running?",
      0,
    );
  } finally {
    clearTimeout(timer);
  }
}

// =============================================================================
// Public API
// =============================================================================

/**
 * Trigger the full micro-swarm detection pipeline.
 *
 * Routes through the Next.js API proxy (`/api/run-detection`) which
 * forwards to the FastAPI backend. The proxy handles CORS.
 *
 * @returns Typed `DetectionResponse` with users, stats, graph, and metadata.
 * @throws {StarShieldError} On timeout, network error, or backend failure.
 */
export async function runDetection(): Promise<DetectionResponse> {
  const res = await safeFetch(
    "/api/run-detection",
    { method: "POST" },
    DETECTION_TIMEOUT_MS,
  );

  const data: DetectionResponse = await res.json();

  // Runtime guard — validate the response has the expected shape.
  if (!data.top_suspicious_users || !Array.isArray(data.top_suspicious_users)) {
    throw new StarShieldError(
      "Invalid backend response: missing top_suspicious_users array.",
      502,
    );
  }

  return data;
}

/**
 * Check backend health status.
 *
 * @returns Typed `HealthResponse` with system status.
 * @throws {StarShieldError} On network error.
 */
export async function checkHealth(): Promise<HealthResponse> {
  const res = await safeFetch("/api/health", { method: "GET" }, 5_000);
  return res.json();
}