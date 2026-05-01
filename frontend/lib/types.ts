/**
 * StarShield AI — TypeScript Type Definitions
 * =============================================
 *
 * Strict interface definitions mirroring the backend Pydantic v2 schemas
 * in `backend/schemas.py`. These are the **single source of frontend truth**
 * for all API response shapes.
 *
 * Rule: No `any`. Every field is explicitly typed.
 *
 * @module types
 */

// =============================================================================
// Sub-Models
// =============================================================================

/** Explainable AI breakdown for a single flagged user. */
export interface ReasonBreakdown {
  /** Semantic similarity level: "Low" | "Medium" | "High" */
  semantic: string;
  /** Behavioral anomaly level: "Low" | "Medium" | "High" */
  behavioral: string;
  /** Graph centrality level: "Medium" | "High" | "Very High" */
  graph_centrality: string;
  /** Event burst safety: "Passed" | "Mitigated (Event Detected)" */
  event_safety: string;
}

/** A single user flagged by the detection pipeline. */
export interface SuspiciousUser {
  /** Unique identifier of the flagged user. */
  user_id: string;
  /** Fused risk score in [0, 1]. */
  risk_score: number;
  /** Explainable breakdown of why this user was flagged. */
  reasons: ReasonBreakdown;
  /** Degree centrality × 100. */
  influence_score: number;
}

/** A node in the D3.js force-directed graph. */
export interface GraphNode {
  /** User ID. */
  id: string;
  /** 1 = high-risk hub, 2 = standard account. */
  group: number;
  /** Centrality percentage. */
  influence: number;
}

/** An edge in the D3.js force-directed graph. */
export interface GraphLink {
  source: string;
  target: string;
}

/** Complete graph payload for the SwarmGraph component. */
export interface GraphData {
  nodes: GraphNode[];
  links: GraphLink[];
}

/** Aggregate statistics from a single detection run. */
export interface DetectionStats {
  total_users: number;
  semantic_edges: number;
  suspicious_clusters: number;
}

/** Observability metadata injected by the API layer. */
export interface ScanMetadata {
  /** UUID of this detection run. */
  scan_id: string;
  /** ISO-8601 start time. */
  timestamp: string;
  /** Wall-clock pipeline duration in milliseconds. */
  processing_time_ms: number;
  /** API version string. */
  model_version: string;
  /** Sentence-BERT model identifier. */
  sbert_model: string;
}

// =============================================================================
// Top-Level Response Models
// =============================================================================

/**
 * Complete response from `POST /api/v1/run-detection`.
 *
 * This is the single contract between backend and frontend.
 * Mirrors `backend.schemas.DetectionResponse` exactly.
 */
export interface DetectionResponse {
  top_suspicious_users: SuspiciousUser[];
  stats: DetectionStats;
  graph_data: GraphData;
  insight: string;
  metadata: ScanMetadata;
}

/** Response from `GET /health`. */
export interface HealthResponse {
  status: "healthy" | "degraded";
  version: string;
  uptime_seconds: number;
  database_connected: boolean;
  executor_workers: number;
}

/** Standardized error envelope for all 4xx/5xx responses. */
export interface ErrorResponse {
  error: string;
  detail: string;
  request_id: string | null;
}

// =============================================================================
// Legacy Compatibility
// =============================================================================

/**
 * Legacy response shape from the old `/run-detection` endpoint.
 * Used only during the migration period — the new `DetectionResponse`
 * is a superset that includes `metadata`.
 *
 * @deprecated Use `DetectionResponse` instead.
 */
export interface LegacyDetectionResponse {
  top_suspicious_users: SuspiciousUser[];
  stats: DetectionStats;
  graph_data: GraphData;
  insight: string;
}
