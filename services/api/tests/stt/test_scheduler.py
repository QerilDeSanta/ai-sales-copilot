"""Acceptance tests for the STT scheduler.

- long manager request must NOT block a new client request (separate slots);
- backlog merge preserves segment_seq;
- 429 -> backoff + requeue, no retry storm, no seq loss.
"""
import asyncio
import time

import numpy as np
import pytest

from app.stt.scheduler import STTScheduler
from app.stt.segments import SpeechSegment
from app.stt.groq_client import RateLimited


def seg(channel: str, seq: int, dur_ms: int = 500) -> SpeechSegment:
    return SpeechSegment(channel, seq, np.zeros(int(dur_ms * 16), dtype=np.float32),
                         0.0, float(dur_ms))


class SlowTranscriber:
    """Simulates a long-running request (e.g. big manager batch).
    Delay scales with audio size: big manager batches are slow, small client
    segments are fast."""
    def __init__(self, delay: float = 0.8):
        self.delay = delay
        self.calls = []

    async def transcribe(self, pcm):
        self.calls.append(("slow", len(pcm)))
        d = self.delay if len(pcm) > 50_000 else 0.05
        await asyncio.sleep(d)
        return "результат"


@pytest.mark.asyncio
async def test_manager_request_does_not_block_client_slot():
    tr = SlowTranscriber(delay=0.8)
    results = []

    async def on_result(segs, text):
        results.append((segs[0].channel, text, time.monotonic()))

    sch = STTScheduler(tr, on_result=on_result)

    # manager fires a long request first
    await sch.submit(seg("manager", 1, dur_ms=7000))
    await asyncio.sleep(0.05)  # manager slot now busy

    # a NEW client request must start immediately in its own slot
    t0 = time.monotonic()
    await sch.submit(seg("client", 1, dur_ms=300))
    await asyncio.sleep(0.15)
    client_done = any(r[0] == "client" for r in results)
    took = time.monotonic() - t0

    assert client_done, "client request must finish while manager request is in flight"
    assert took < 0.7, "client slot must not wait for the manager request"
    assert sch.stats()["manager_active"], "manager request still running"
    await sch.close()


@pytest.mark.asyncio
async def test_backlog_merge_preserves_seq_order():
    tr = SlowTranscriber(delay=0.05)
    seen = []

    async def on_result(segs, text):
        seen.append([s.seq for s in segs])

    sch = STTScheduler(tr, on_result=on_result)
    # burst arrives before the slot picks it up -> merged into ONE request
    for i in range(5):
        await sch.submit(seg("client", i, dur_ms=200))

    await asyncio.sleep(0.4)
    assert len(seen) == 1, "pending segments merge into a single request"
    assert seen[0] == [0, 1, 2, 3, 4], "seq order preserved, none lost"
    await sch.close()


@pytest.mark.asyncio
async def test_429_no_retry_storm_and_no_seq_loss(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "stt_max_attempts", 3)
    attempts = []

    class Flaky:
        async def transcribe(self, pcm):
            attempts.append(time.monotonic())
            if len(attempts) <= 2:
                raise RateLimited(retry_after=0.5)  # Retry-After honored
            return "готово"

    results = []

    async def on_result(segs, text):
        results.append(([s.seq for s in segs], text))

    sch = STTScheduler(Flaky(), on_result=on_result)
    for i in range(3):
        await sch.submit(seg("client", 10 + i, dur_ms=250))

    # poll robustly instead of fixed sleep: under heavy CI load attempts lag
    deadline = time.monotonic() + 10
    while not results and time.monotonic() < deadline:
        await asyncio.sleep(0.05)

    assert len(attempts) == 3, f"retry count capped: no retry storm ({len(attempts)})"
    gap = attempts[1] - attempts[0]
    assert gap >= 0.45, "retry honors Retry-After cooldown"
    assert results == [([10, 11, 12], "готово")], "segment_seq preserved through 429s"
    await sch.close()


@pytest.mark.asyncio
async def test_client_priority_and_manager_anti_starvation():
    started = []

    class Gated:
        async def transcribe(self, pcm):
            started.append(("manager" if len(pcm) > 50_000 else "client",
                            time.monotonic()))
            await asyncio.sleep(0.02)
            return "ok"

    sch = STTScheduler(Gated(), on_result=None)
    # client burst first; manager waits behind it (priority), but must not starve
    for i in range(3):
        await sch.submit(seg("client", i, dur_ms=300))
    await sch.submit(seg("manager", 1, dur_ms=7000))

    await asyncio.sleep(0.6)
    kinds = [k for k, _ in started]
    assert kinds.count("client") >= 1
    assert "manager" in kinds, "manager must start despite client priority (anti-starvation)"
    # manager did not start before at least the first client
    first_client = next(t for k, t in started if k == "client")
    manager_start = next(t for k, t in started if k == "manager")
    assert manager_start >= first_client, "client queue has priority"
    await sch.close()
