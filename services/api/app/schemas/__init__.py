"""Wire schemas -- mirror packages/contracts TypeScript types.

These are re-exports of domain models used on the wire. Kept separate
so the wire format can evolve independently from internal domain.
"""

from app.models.domain import (
    TranscriptSegment, HintPayload, QueueStatus, LatencyReport,
    SessionSnapshotEvent, TranscriptAppendEvent,
    HintDraftEvent, HintFinalEvent, HintStaleEvent, QueueStatusEvent,
    CompiledScript, ScriptNode, ScriptEdge,
)

__all__ = [
    "TranscriptSegment", "HintPayload", "QueueStatus", "LatencyReport",
    "SessionSnapshotEvent", "TranscriptAppendEvent",
    "HintDraftEvent", "HintFinalEvent", "HintStaleEvent", "QueueStatusEvent",
    "CompiledScript", "ScriptNode", "ScriptEdge",
]
