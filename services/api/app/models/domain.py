"""Domain models -- shared with packages/contracts TypeScript types."""

from __future__ import annotations

from enum import Enum
from typing import Literal, Optional
from pydantic import BaseModel, Field


# -- Transcript --

class Speaker(str, Enum):
    AGENT = "agent"
    CUSTOMER = "customer"
    SYSTEM = "system"


class TranscriptSegment(BaseModel):
    segment_seq: int = Field(..., ge=0)
    speaker: Speaker
    text: str
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=0)
    confidence: float = Field(..., ge=0.0, le=1.0)


# -- Hints --

class HintStatus(str, Enum):
    DRAFT = "draft"
    FINAL = "final"
    STALE = "stale"


class HintPayload(BaseModel):
    hint_id: str
    revision: int = Field(..., ge=0)
    status: HintStatus
    title: str
    body: str
    script_node_id: Optional[str] = None
    confidence: float = Field(..., ge=0.0, le=1.0)


# -- Script --

class ScriptNodeType(str, Enum):
    OPENING = "opening"
    DISCOVERY = "discovery"
    PITCH = "pitch"
    OBJECTION = "objection"
    CLOSE = "close"


class ScriptNode(BaseModel):
    id: str
    type: ScriptNodeType
    title: str
    body: str
    outgoing_edges: list[str] = Field(default_factory=list)
    input_schema: dict = Field(default_factory=dict)
    # RAG: knowledge categories to filter vector search for this node.
    # Empty list => RAG is SKIPPED for this node (no embedding, no search).
    knowledge_categories: list[str] = Field(default_factory=list)


class ScriptEdge(BaseModel):
    id: str
    from_node: str
    to_node: str
    condition: Optional[str] = None


class CompiledScript(BaseModel):
    """Immutable compiled script with outgoing edges and prebuilt JSON schemas."""
    script_id: str
    name: str
    version: str
    nodes: dict[str, ScriptNode]
    edges: dict[str, ScriptEdge]
    entry_node: str

    def node_schema(self, node_id: str) -> dict | None:
        node = self.nodes.get(node_id)
        return node.input_schema if node else None


# -- Queue --

class QueueStatus(BaseModel):
    pending: int = 0
    active: bool = False
    active_revision: Optional[int] = None
    coalesced_count: int = 0
    completed_count: int = 0
    discarded_count: int = 0


# -- Latency --

class StageLatency(BaseModel):
    stage: Literal["queue", "provider", "render"]
    duration_ms: float
    started_at: str
    ended_at: str


class LatencyReport(BaseModel):
    call_id: str
    revision: int
    stages: list[StageLatency]
    total_ms: float


# -- WebSocket events --

class EventEnvelope(BaseModel):
    call_id: str
    seq: int = Field(..., ge=0)
    revision: int = Field(..., ge=0)
    timestamp: str


class SessionSnapshotEvent(EventEnvelope):
    type: Literal["session.snapshot"] = "session.snapshot"
    session_id: str
    transcript: list[TranscriptSegment]
    latest_hint: Optional[HintPayload] = None
    queue: QueueStatus
    script: CompiledScript


class TranscriptAppendEvent(EventEnvelope):
    type: Literal["transcript.append"] = "transcript.append"
    segments: list[TranscriptSegment]


class HintDraftEvent(EventEnvelope):
    type: Literal["hint.draft"] = "hint.draft"
    payload: HintPayload


class HintFinalEvent(EventEnvelope):
    type: Literal["hint.final"] = "hint.final"
    payload: HintPayload
    latency: LatencyReport


class HintStaleEvent(EventEnvelope):
    type: Literal["hint.stale"] = "hint.stale"
    hint_id: str
    superseded_by_revision: int


class QueueStatusEvent(EventEnvelope):
    type: Literal["queue.status"] = "queue.status"
    payload: QueueStatus
