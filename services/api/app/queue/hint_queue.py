"""Hint queue: client (producer) + manager (consumer) + SingleFlightHintWorker.

Architecture:
- HintQueueClient: called by transcript/STT layer to enqueue hint requests.
- HintQueueManager: owns the asyncio.Queue, coalesces pending requests,
  and drives the SingleFlightHintWorker.
- SingleFlightHintWorker: ensures at most ONE hint generation runs at a time.
  Late results from superseded revisions are discarded.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, Callable, Awaitable

from app.engines.labels import node_type_ru_upper
from app.models.domain import (
    HintPayload,
    HintStatus,
    QueueStatus,
    LatencyReport,
    StageLatency,
    TranscriptSegment,
    CompiledScript,
)
from app.providers.base import HintProvider


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def deterministic_hint(
    transcript, script: CompiledScript, revision: int, node_id: str | None = None
) -> HintPayload:
    """Deterministic draft straight from the current node (no LLM).

    Emitted immediately after STT so the manager always has a usable next step
    while the model is still thinking. Drafts never change the graph.
    """
    node = script.nodes.get(node_id or "")
    if node is None:
        node_ids = list(script.nodes.keys())
        idx = min(len(transcript) // 3, len(node_ids) - 1) if node_ids else 0
        node = script.nodes[node_ids[idx]] if node_ids else None
    return HintPayload(
        hint_id=str(uuid.uuid4()),
        revision=revision,
        status=HintStatus.DRAFT,
        title=(
            f"[{node_type_ru_upper(node.type)}] {node.title}" if node else "Подсказка"
        ),
        body=f"Следующий шаг: {node.body}" if node else "Продолжайте по скрипту",
        script_node_id=node.id if node else None,
        confidence=0.55,
    )


# -- Request --


@dataclass
class HintRequest:
    call_id: str
    revision: int
    transcript: list[TranscriptSegment]
    script: CompiledScript
    enqueued_at: float = field(default_factory=time.monotonic)
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    draft: Optional[HintPayload] = None  # deterministic payload built at STT time
    node_id: Optional[str] = None  # script node the conversation is at


# -- Client (producer) --


class HintQueueClient:
    """Producer interface. Called from STT/transcript handlers."""

    def __init__(self, manager: "HintQueueManager") -> None:
        self._manager = manager

    async def enqueue(self, request: HintRequest) -> None:
        await self._manager.submit(request)


# -- Manager --


class HintQueueManager:
    """Owns the queue, coalesces pending requests, drives the worker.

    latest-pending coalescing: if a request for revision N is pending and
    revision N+1 arrives, the pending request is replaced (coalesced).
    The worker always processes the latest pending revision.
    """

    def __init__(
        self,
        provider: HintProvider,
        on_draft: Callable[[HintPayload], Awaitable[None]] | None = None,
        on_final: Callable[[HintPayload, LatencyReport], Awaitable[None]] | None = None,
        on_stale: Callable[[str, int], Awaitable[None]] | None = None,
        on_queue_status: Callable[[QueueStatus], Awaitable[None]] | None = None,
    ) -> None:
        self._provider = provider
        self._pending: Optional[HintRequest] = None
        self._worker: Optional[SingleFlightHintWorker] = None
        self._on_draft = on_draft
        self._on_final = on_final
        self._on_stale = on_stale
        self._on_queue_status = on_queue_status

        # Stats
        self._coalesced = 0
        self._completed = 0
        self._discarded = 0

    async def submit(self, request: HintRequest) -> None:
        """Enqueue or coalesce a hint request."""
        if self._pending is not None and self._pending.revision < request.revision:
            # Coalesce: replace pending with newer revision
            self._coalesced += 1
            self._pending = request
        elif self._pending is None:
            self._pending = request
        else:
            # Same or older revision already pending -- drop
            self._discarded += 1

        await self._emit_queue_status()
        await self._pump()

    async def _pump(self) -> None:
        """If worker is idle and work is pending, start the worker."""
        if (self._worker is None or self._worker.done) and self._pending is not None:
            req = self._pending
            self._pending = None
            self._worker = SingleFlightHintWorker(
                provider=self._provider,
                request=req,
                on_draft=self._on_draft,
                on_final=self._on_final,
                on_stale=self._on_stale,
                on_complete=self._on_worker_complete,
            )
            await self._worker.start()
            await self._emit_queue_status()

    def _on_worker_complete(self, discarded: bool) -> None:
        if discarded:
            self._discarded += 1
        else:
            self._completed += 1
        self._worker = None
        # single-flight accounting: the NEXT call starts only NOW that the
        # previous request has factually completed (or was discarded)
        if self._pending is not None:
            try:
                asyncio.get_running_loop().create_task(self._pump())
            except RuntimeError:  # no loop (shutdown): pending work is dropped
                pass

    async def _emit_queue_status(self) -> None:
        if self._on_queue_status:
            await self._on_queue_status(self.status)

    @property
    def status(self) -> QueueStatus:
        return QueueStatus(
            pending=1 if self._pending is not None else 0,
            active=self._worker is not None and not self._worker.done,
            active_revision=(
                self._worker.request.revision
                if self._worker and not self._worker.done
                else None
            ),
            coalesced_count=self._coalesced,
            completed_count=self._completed,
            discarded_count=self._discarded,
        )


# -- Single-Flight Worker --


class SingleFlightHintWorker:
    """Runs exactly one hint generation. Late results from old revisions are discarded.

    Lifecycle:
    1. Mark start time (queue latency = start - enqueued_at)
    2. Call provider.generate() (provider latency)
    3. Check if revision is still current; if not, discard and emit hint.stale
    4. Otherwise emit hint.final with full latency report
    """

    def __init__(
        self,
        provider: HintProvider,
        request: HintRequest,
        on_draft: Callable[[HintPayload], Awaitable[None]] | None = None,
        on_final: Callable[[HintPayload, LatencyReport], Awaitable[None]] | None = None,
        on_stale: Callable[[str, int], Awaitable[None]] | None = None,
        on_complete: Callable[[bool], None] | None = None,
    ) -> None:
        self._provider = provider
        self.request = request
        self._on_draft = on_draft
        self._on_final = on_final
        self._on_stale = on_stale
        self._on_complete = on_complete
        self._task: Optional[asyncio.Task] = None
        self._done = False
        self._current_revision_ref: Callable[[], int] | None = None

    def set_revision_getter(self, getter: Callable[[], int]) -> None:
        """Called by session to let worker check latest revision."""
        self._current_revision_ref = getter

    @property
    def done(self) -> bool:
        return self._done

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        req = self.request
        queue_start = time.monotonic()
        stages: list[StageLatency] = []

        # Stage 1: queue wait
        queue_dur = (queue_start - req.enqueued_at) * 1000
        stages.append(
            StageLatency(
                stage="queue",
                duration_ms=round(queue_dur, 2),
                started_at=_now_iso(),
                ended_at=_now_iso(),
            )
        )

        # Stage 2: provider call (single-flight: the NEXT call cannot start
        # until this request ACTUALLY completes -- success, fallback or error)
        provider_start = time.monotonic()
        try:
            if req.draft is not None and hasattr(self._provider, "set_fallback"):
                # deterministic fallback for SDK provider: no second LLM call
                self._provider.set_fallback(req.draft)
            if req.node_id and hasattr(self._provider, "set_current_node"):
                # anchor the hint on the real script position, not on a guess
                self._provider.set_current_node(req.node_id)
            hint = await self._provider.generate(
                call_id=req.call_id,
                revision=req.revision,
                transcript=req.transcript,
                script=req.script,
            )
        except Exception:
            self._done = True
            if self._on_complete:
                self._on_complete(True)
            return

        provider_end = time.monotonic()
        stages.append(
            StageLatency(
                stage="provider",
                duration_ms=round((provider_end - provider_start) * 1000, 2),
                started_at=_now_iso(),
                ended_at=_now_iso(),
            )
        )

        # Stage 3: render (serialization + send)
        render_start = time.monotonic()

        # Check if this revision is still current
        current_rev = (
            self._current_revision_ref() if self._current_revision_ref else req.revision
        )

        if current_rev > req.revision:
            # Superseded -- discard and emit stale
            hint.status = HintStatus.STALE
            if self._on_stale:
                await self._on_stale(hint.hint_id, current_rev)
            self._done = True
            if self._on_complete:
                self._on_complete(True)
            return

        # Emit draft before final (simulates streaming LLM)
        draft = hint.model_copy(update={"status": HintStatus.DRAFT})
        if self._on_draft:
            await self._on_draft(draft)

        render_end = time.monotonic()
        stages.append(
            StageLatency(
                stage="render",
                duration_ms=round((render_end - render_start) * 1000, 2),
                started_at=_now_iso(),
                ended_at=_now_iso(),
            )
        )

        total_ms = (render_end - req.enqueued_at) * 1000
        latency = LatencyReport(
            call_id=req.call_id,
            revision=req.revision,
            stages=stages,
            total_ms=round(total_ms, 2),
        )

        if self._on_final:
            await self._on_final(hint, latency)

        self._done = True
        if self._on_complete:
            self._on_complete(False)
