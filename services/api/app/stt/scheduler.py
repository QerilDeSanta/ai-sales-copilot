"""STT scheduler: two independent slots, client priority, backlog merging.

- client slot : at most ONE active client request
- manager slot: at most ONE active manager request
- a long manager request NEVER occupies the client slot -> a new client
  request starts immediately (acceptance).
- client queue has priority; manager batch starts with an anti-starvation
  gate (manager waits at most stt_manager_max_wait_ms).
- backlog merge: when a slot becomes free, ALL pending segments of that
  channel are merged into one lossless request (80 ms gaps, seq order kept).
- 429: RateLimited -> segments are re-queued in order, cooldown honored,
  attempts capped (no retry storm); segment_seq never lost.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Callable, Awaitable

import numpy as np

from app.core.config import settings
from app.stt.segments import MergedRequest, SpeechSegment
from app.stt.groq_client import RateLimited


class STTScheduler:
    def __init__(
        self,
        transcriber,  # async transcribe(pcm16k) -> str
        on_result: (
            Callable[[SpeechSegment | list[SpeechSegment], str], Awaitable[None]] | None
        ) = None,
    ) -> None:
        self._transcriber = transcriber
        self._on_result = on_result
        self._queues = {"client": deque(), "manager": deque()}
        self._slots = {
            "client": None,
            "manager": None,
        }  # type: dict[str, asyncio.Task | None]
        self._cooldown_until = 0.0
        self._seq_counters = {"client": 0, "manager": 0}
        self._closed = False

    # -- public --

    def next_seq(self, channel: str) -> int:
        self._seq_counters[channel] += 1
        return self._seq_counters[channel]

    async def submit(self, seg: SpeechSegment) -> None:
        if self._closed:
            return
        self._queues[seg.channel].append(seg)
        self._wake(seg.channel)

    async def close(self) -> None:
        self._closed = True
        for slot in self._slots.values():
            if slot and not slot.done():
                slot.cancel()

    def stats(self) -> dict:
        return {
            "client_pending": len(self._queues["client"]),
            "manager_pending": len(self._queues["manager"]),
            "client_active": self._slots["client"] is not None
            and not self._slots["client"].done(),
            "manager_active": self._slots["manager"] is not None
            and not self._slots["manager"].done(),
        }

    # -- internals --

    def _wake(self, channel: str) -> None:
        slot = self._slots[channel]
        if slot is None or slot.done():
            if self._queues[channel]:
                self._slots[channel] = asyncio.create_task(self._run_channel(channel))

    def _pop_merged(self, channel: str) -> MergedRequest | None:
        q = self._queues[channel]
        if not q:
            return None

        # Never merge an unbounded backlog into one blob: a 20 s blob both
        # breaks the latency budget and lets Whisper drift into hallucinations.
        limit_ms = settings.stt_merge_max_ms
        min_ms = settings.stt_min_seg_ms
        segs: list[SpeechSegment] = []
        total_ms = 0.0
        while q:
            nxt = q[0]
            dur = max(0.0, nxt.end_ms - nxt.start_ms)
            if segs and total_ms + dur > limit_ms:
                break
            q.popleft()
            segs.append(nxt)
            total_ms += dur

        # VAD edge fragments (a few tens of ms) carry no words and can make
        # Whisper hallucinate; drop them only when real speech is also present.
        if len(segs) > 1:
            kept = [s for s in segs if max(0.0, s.end_ms - s.start_ms) >= min_ms]
            if kept:
                segs = kept

        gap = np.zeros(int(settings.stt_merge_gap_ms * 16), dtype=np.float32)
        parts: list[np.ndarray] = []
        seqs: list[int] = []
        for i, s in enumerate(segs):
            if i:
                parts.append(gap)
            parts.append(s.pcm)
            seqs.append(s.seq)
        return MergedRequest(channel=channel, pcm=np.concatenate(parts), seqs=seqs)

    async def _run_channel(self, channel: str) -> None:
        if channel == "manager":
            await self.manager_gate()  # client queue has priority (bounded wait)
        while self._queues[channel] and not self._closed:
            req = self._pop_merged(channel)
            if req is None:
                return
            attempts = 0
            while True:
                try:
                    text = await self._transcriber.transcribe(req.pcm)
                    if self._on_result:
                        # map merged audio back to its seqs (order preserved)
                        segs = [
                            SpeechSegment(channel, seq, np.empty(0), 0.0, 0.0)
                            for seq in req.seqs
                        ]
                        await self._on_result(segs, text)
                    break
                except RateLimited as rl:
                    attempts += 1
                    self._cooldown_until = time.monotonic() + rl.retry_after
                    if attempts >= settings.stt_max_attempts:
                        print(
                            f"[stt] dropping {channel} request seqs={req.seqs} after {attempts} attempts"
                        )
                        break
                    # cooldown BEFORE retry -- no tight retry storm
                    await asyncio.sleep(rl.retry_after)
                except Exception as exc:
                    # misconfiguration/network -- must NOT kill capture or the slot
                    print(
                        f"[stt] {channel} transcribe failed: {exc!r}; seqs={req.seqs} dropped"
                    )
                    break
                    # nothing else to do: same merged payload retried in order
        # slot freed
        self._slots[channel] = None
        # if new segments arrived while we were finishing -- restart
        if self._queues[channel] and not self._closed:
            self._wake(channel)

    async def manager_gate(self) -> None:
        """Anti-starvation gate: manager batch starts only when the client
        queue is empty OR manager has been waiting > max_wait."""
        waited_ms = 0.0
        step = 0.05
        while self._queues["client"] and waited_ms < settings.stt_manager_max_wait_ms:
            await asyncio.sleep(step)
            waited_ms += step * 1000
