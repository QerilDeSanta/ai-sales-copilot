/**
 * Shared contracts between FastAPI backend and React frontend.
 * Mirrors services/api/app/schemas/ Pydantic models.
 */

// -- Domain primitives --

export type CallId = string;
export type SegmentSeq = number;
export type Revision = number;
export type EventSeq = number;

// -- Transcript --

export type Speaker = "agent" | "customer" | "system";

export interface TranscriptSegment {
  segment_seq: SegmentSeq;
  speaker: Speaker;
  text: string;
  start_ms: number;
  end_ms: number;
  confidence: number;
}

// -- Hints --

export type HintStatus = "draft" | "final" | "stale";

export interface HintPayload {
  hint_id: string;
  revision: Revision;
  status: HintStatus;
  title: string;
  body: string;
  script_node_id: string | null;
  confidence: number;
}

// -- Script / CompiledScript --

export type ScriptNodeType = "opening" | "discovery" | "pitch" | "objection" | "close";

export interface ScriptNode {
  id: string;
  type: ScriptNodeType;
  title: string;
  body: string;
  /** Outgoing edge IDs -- traversal order matters */
  outgoing_edges: string[];
  /** Prebuilt JSON Schema for validating node-local data */
  input_schema: Record<string, unknown>;
  /** RAG knowledge categories; empty array => RAG skipped for this node */
  knowledge_categories: string[];
}

export interface ScriptEdge {
  id: string;
  from_node: string;
  to_node: string;
  condition: string | null; // DSL expression, null = unconditional
}

export interface CompiledScript {
  script_id: string;
  name: string;
  version: string;
  nodes: Record<string, ScriptNode>;
  edges: Record<string, ScriptEdge>;
  entry_node: string;
}

// -- Queue --

export interface QueueStatus {
  pending: number;
  active: boolean;
  active_revision: Revision | null;
  coalesced_count: number;
  completed_count: number;
  discarded_count: number;
}

// -- Latency --

export interface StageLatency {
  stage: string; // "queue" | "provider" | "render"
  duration_ms: number;
  started_at: string; // ISO-8601
  ended_at: string;
}

export interface LatencyReport {
  call_id: CallId;
  revision: Revision;
  stages: StageLatency[];
  total_ms: number;
}

// -- WebSocket events --

interface EventEnvelope {
  call_id: CallId;
  seq: EventSeq;
  revision: Revision;
  timestamp: string; // ISO-8601
}

export interface SessionSnapshotEvent extends EventEnvelope {
  type: "session.snapshot";
  payload: {
    session_id: string;
    transcript: TranscriptSegment[];
    latest_hint: HintPayload | null;
    queue: QueueStatus;
    script: CompiledScript;
  };
}

export interface TranscriptAppendEvent extends EventEnvelope {
  type: "transcript.append";
  payload: {
    segments: TranscriptSegment[];
  };
}

export interface HintDraftEvent extends EventEnvelope {
  type: "hint.draft";
  payload: HintPayload;
}

export interface HintFinalEvent extends EventEnvelope {
  type: "hint.final";
  payload: HintPayload;
  latency: LatencyReport;
}

export interface HintStaleEvent extends EventEnvelope {
  type: "hint.stale";
  payload: {
    hint_id: string;
    superseded_by_revision: Revision;
  };
}

export interface QueueStatusEvent extends EventEnvelope {
  type: "queue.status";
  payload: QueueStatus;
}

export type CopilotEvent =
  | SessionSnapshotEvent
  | TranscriptAppendEvent
  | HintDraftEvent
  | HintFinalEvent
  | HintStaleEvent
  | QueueStatusEvent;

// -- WebSocket auth --

export interface WsAuthQuery {
  token: string;
}

// -- API responses --

export interface HealthResponse {
  status: "ok";
  version: string;
  timestamp: string;
}

export interface CallStartRequest {
  script_id: string;
}

export interface CallStartResponse {
  call_id: CallId;
  ws_url: string;
}
