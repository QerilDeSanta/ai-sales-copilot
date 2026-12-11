"""WebSocket endpoint: authenticated loopback, pushes copilot events.

Also owns the per-call lifecycle: on disconnect the finished call is scored
and persisted (call history for Analytics / Progress).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query

from app.models.domain import (
    TranscriptSegment,
    HintPayload,
    QueueStatus,
    SessionSnapshotEvent,
    TranscriptAppendEvent,
    HintDraftEvent,
    HintFinalEvent,
    QueueStatusEvent,
    CompiledScript,
)
from app.engines.transcript_reducer import TranscriptReducer
from app.engines.navigator import walk
from app.engines.scripts import get_script
from app.engines.call_scorer import score_call
from app.core.security import verify_token
from app.providers.factory import build_stt, build_hint
from app.queue.hint_queue import (
    HintQueueClient,
    HintQueueManager,
    HintRequest,
    deterministic_hint,
)
from app.store import db as store

router = APIRouter()

# In-memory session store (single-process dev)
_sessions: dict[str, "CallSession"] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class CallSession:
    """Per-call session: transcript, hints, queue, event sequencing."""

    def __init__(
        self,
        call_id: str,
        script: CompiledScript,
        client_id: str | None = None,
        client_name: str = "",
    ) -> None:
        self.call_id = call_id
        self.script = script
        self.client_id = client_id
        self.client_name = client_name
        self.reducer = TranscriptReducer()
        self.revision = 0
        self.event_seq = 0
        self.ws: WebSocket | None = None
        self.latest_hint: HintPayload | None = None
        self.visited_nodes: list[str] = [script.entry_node]
        self.hint_count = 0
        self.started_at = _now_iso()
        self._persisted = False

        self.queue_manager = HintQueueManager(
            provider=build_hint(),
            on_draft=self._handle_draft,
            on_final=self._handle_final,
            on_stale=self._handle_stale,
            on_queue_status=self._handle_queue_status,
        )
        self.queue_client = HintQueueClient(self.queue_manager)

    def _next_seq(self) -> int:
        self.event_seq += 1
        return self.event_seq

    @staticmethod
    def _nested_payload(event_model) -> dict:
        """Reshape a flat event model into the contract shape: payload: {...}."""
        ev = event_model.model_dump(mode="json")
        nested_keys = [
            k
            for k in ev
            if k
            not in {
                "call_id",
                "seq",
                "revision",
                "timestamp",
                "type",
                "payload",
                "latency",
            }
        ]
        ev["payload"] = {k: ev.pop(k) for k in nested_keys}
        return ev

    async def send_event(self, event: dict) -> None:
        if self.ws:
            await self.ws.send_json(event)

    def _track_node(self, node_id: str | None) -> None:
        if node_id and (not self.visited_nodes or self.visited_nodes[-1] != node_id):
            self.visited_nodes.append(node_id)

    # -- Callbacks from queue --

    async def _handle_draft(self, hint: HintPayload) -> None:
        await self.send_event(
            HintDraftEvent(
                call_id=self.call_id,
                seq=self._next_seq(),
                revision=hint.revision,
                timestamp=_now_iso(),
                payload=hint,
            ).model_dump(mode="json")
        )

    async def _handle_final(self, hint: HintPayload, latency) -> None:
        self.latest_hint = hint
        self.hint_count += 1
        self._track_node(hint.script_node_id)
        await self.send_event(
            HintFinalEvent(
                call_id=self.call_id,
                seq=self._next_seq(),
                revision=hint.revision,
                timestamp=_now_iso(),
                payload=hint,
                latency=latency,
            ).model_dump(mode="json")
        )

    async def _handle_stale(self, hint_id: str, superseded_by: int) -> None:
        await self.send_event(
            {
                "call_id": self.call_id,
                "seq": self._next_seq(),
                "revision": superseded_by,
                "timestamp": _now_iso(),
                "type": "hint.stale",
                "payload": {
                    "hint_id": hint_id,
                    "superseded_by_revision": superseded_by,
                },
            }
        )

    async def _handle_queue_status(self, status: QueueStatus) -> None:
        await self.send_event(
            QueueStatusEvent(
                call_id=self.call_id,
                seq=self._next_seq(),
                revision=self.revision,
                timestamp=_now_iso(),
                payload=status,
            ).model_dump(mode="json")
        )

    # -- Transcript ingestion --

    async def ingest_segments(self, segments: list[TranscriptSegment]) -> None:
        accepted = self.reducer.append(segments)
        if not accepted:
            return

        self.revision += 1

        await self.send_event(
            self._nested_payload(
                TranscriptAppendEvent(
                    call_id=self.call_id,
                    seq=self._next_seq(),
                    revision=self.revision,
                    timestamp=_now_iso(),
                    segments=accepted,
                )
            )
        )

        # Where the conversation actually is: deterministic walk over the script
        # graph using the customer's own words (not "how many lines were said").
        node_id = walk(self.script, self.visited_nodes, self.reducer.segments)
        self._track_node(node_id)

        draft = deterministic_hint(
            self.reducer.segments, self.script, self.revision, node_id
        )
        await self._handle_draft(draft)

        await self.queue_client.enqueue(
            HintRequest(
                call_id=self.call_id,
                revision=self.revision,
                transcript=self.reducer.segments,
                script=self.script,
                draft=draft,
                node_id=node_id,
            )
        )

    # -- Persistence --

    def persist(self) -> None:
        """Score + save the finished call exactly once."""
        if self._persisted:
            return
        self._persisted = True
        try:
            transcript = self.reducer.segments
            if not transcript:
                return
            score = score_call(transcript, self.script, self.visited_nodes)
            ended = _now_iso()
            try:
                start_dt = datetime.fromisoformat(self.started_at)
                end_dt = datetime.fromisoformat(ended)
                duration_ms = int((end_dt - start_dt).total_seconds() * 1000)
            except Exception:
                duration_ms = 0
            store.save_call(
                {
                    "id": self.call_id,
                    "script_id": self.script.script_id,
                    "script_name": self.script.name,
                    "client_id": self.client_id,
                    "client_name": self.client_name,
                    "is_training": self.script.script_id.startswith("training_"),
                    "started_at": self.started_at,
                    "ended_at": ended,
                    "duration_ms": duration_ms,
                    "transcript": [s.model_dump(mode="json") for s in transcript],
                    "hint_count": self.hint_count,
                    "score": score,
                    "summary": score.get("summary", ""),
                }
            )
            print(
                f"[call] persisted {self.call_id[:8]}: "
                f"segments={len(transcript)} score={score.get('overall')}"
            )
        except Exception as exc:
            print(f"[call] persist failed for {self.call_id[:8]}: {exc!r}")


async def _watch_disconnect(websocket: WebSocket) -> None:
    """Return as soon as the client goes away (or sends anything)."""
    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                return
    except Exception:
        return


@router.websocket("/ws/copilot")
async def copilot_ws(
    websocket: WebSocket,
    token: str = Query(...),
    call_id: str = Query(...),
    script_id: str = Query("default"),
    client_id: str | None = Query(None),
    client_name: str = Query(""),
) -> None:
    payload = verify_token(token)
    if payload is None:
        await websocket.close(code=4401, reason="Unauthorized")
        return

    await websocket.accept()

    if call_id not in _sessions:
        script = get_script(script_id)
        _sessions[call_id] = CallSession(call_id, script, client_id, client_name)

    session = _sessions[call_id]
    session.ws = websocket

    await session.send_event(
        session._nested_payload(
            SessionSnapshotEvent(
                call_id=call_id,
                seq=session._next_seq(),
                revision=session.revision,
                timestamp=_now_iso(),
                session_id=call_id,
                transcript=session.reducer.segments,
                latest_hint=session.latest_hint,
                queue=session.queue_manager.status,
                script=session.script,
            )
        )
    )

    stt = build_stt()

    async def consume() -> None:
        async for batch in stt.stream(call_id):
            if session.queue_manager._worker:
                session.queue_manager._worker.set_revision_getter(
                    lambda: session.revision
                )
            await session.ingest_segments(batch)

    # The STT stream is endless (live audio), so a plain `async for` would never
    # notice that the operator hung up: race it against the disconnect watcher.
    stream_task = asyncio.create_task(consume())
    disconnect_task = asyncio.create_task(_watch_disconnect(websocket))
    try:
        done, _pending = await asyncio.wait(
            {stream_task, disconnect_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        # surface real stream failures (the normal "client left" path is quiet)
        if stream_task in done and not stream_task.cancelled():
            exc = stream_task.exception()
            if exc is not None and not isinstance(exc, WebSocketDisconnect):
                print(f"[ws] stream error for {call_id[:8]}: {exc!r}")
    except Exception as exc:
        print(f"[ws] session error for {call_id[:8]}: {exc!r}")
    finally:
        for task in (stream_task, disconnect_task):
            task.cancel()
        for task in (stream_task, disconnect_task):
            try:
                await task
            except BaseException:
                pass
        session.ws = None
        session.persist()
        _sessions.pop(call_id, None)
        # The STT stream can end on its own (mock / simulated dialog): close the
        # socket explicitly so the client sees a normal close instead of hanging.
        try:
            await websocket.close()
        except Exception:
            pass
