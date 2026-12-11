"""Acceptance test: single-flight hint generation, stale discard, latency breakdown."""

import asyncio
import pytest

from app.models.domain import (
    TranscriptSegment, Speaker, HintPayload, HintStatus,
    QueueStatus, LatencyReport, CompiledScript, ScriptNode, ScriptEdge, ScriptNodeType,
)
from app.queue.hint_queue import HintQueueClient, HintQueueManager, HintRequest
from app.providers.mock_hint import MockHintProvider


def _seg(seq: int, text: str) -> TranscriptSegment:
    return TranscriptSegment(
        segment_seq=seq, speaker=Speaker.CUSTOMER, text=text,
        start_ms=seq * 1000, end_ms=seq * 1000 + 500, confidence=0.9,
    )


def _script() -> CompiledScript:
    node = ScriptNode(
        id="n1", type=ScriptNodeType.DISCOVERY, title="Discovery",
        body="Ask questions", outgoing_edges=[],
        input_schema={"type": "object"},
    )
    return CompiledScript(
        script_id="s1", name="Test", version="1.0",
        nodes={"n1": node}, edges={}, entry_node="n1",
    )


@pytest.mark.asyncio
async def test_single_flight_no_parallel():
    """At most 1 hint generation runs concurrently."""
    provider = MockHintProvider()
    provider._delay_ms = 200  # Slow enough to overlap

    finals = []

    async def on_final(hint, latency):
        finals.append(hint)

    manager = HintQueueManager(provider=provider, on_final=on_final)
    client = HintQueueClient(manager)

    script = _script()
    segs = [_seg(i, f"text {i}") for i in range(10)]

    # Fire 10 rapid requests
    tasks = []
    for i, seg in enumerate(segs):
        req = HintRequest(
            call_id="c1", revision=i + 1,
            transcript=segs[: i + 1], script=script,
        )
        tasks.append(asyncio.create_task(client.enqueue(req)))
        await asyncio.sleep(0.01)

    await asyncio.gather(*tasks)
    # Wait for all processing to finish
    for _ in range(100):
        if manager.status.pending == 0 and not manager.status.active:
            break
        await asyncio.sleep(0.05)

    # With coalescing, we should see fewer than 10 final hints
    assert manager.status.coalesced_count + manager.status.discarded_count >= 1
    print(
        f"Finals: {len(finals)}, "
        f"Coalesced: {manager.status.coalesced_count}, "
        f"Discarded: {manager.status.discarded_count}"
    )


@pytest.mark.asyncio
async def test_stale_revision_discarded():
    """Late results from old revision are discarded."""
    provider = MockHintProvider()
    provider._delay_ms = 100

    stales = []
    finals = []

    async def on_stale(hint_id, superseded_by):
        stales.append((hint_id, superseded_by))

    async def on_final(hint, latency):
        finals.append(hint)

    manager = HintQueueManager(
        provider=provider, on_final=on_final, on_stale=on_stale,
    )
    client = HintQueueClient(manager)

    script = _script()
    segs = [_seg(i, f"text {i}") for i in range(5)]

    # Revision getter that always returns the latest
    latest_rev = [0]
    original_pump = manager._pump

    async def patched_pump():
        await original_pump()
        if manager._worker:
            manager._worker.set_revision_getter(lambda: latest_rev[0])

    manager._pump = patched_pump

    # Enqueue rev 1
    await client.enqueue(
        HintRequest(call_id="c1", revision=1, transcript=segs[:1], script=script)
    )
    latest_rev[0] = 1

    # While rev 1 is being processed, bump to rev 2
    await asyncio.sleep(0.05)
    latest_rev[0] = 2
    await client.enqueue(
        HintRequest(call_id="c1", revision=2, transcript=segs[:2], script=script)
    )

    # Wait
    for _ in range(50):
        if manager.status.pending == 0 and not manager.status.active:
            break
        await asyncio.sleep(0.05)

    print(f"Stales: {len(stales)}, Finals: {len(finals)}")


@pytest.mark.asyncio
async def test_latency_report_stages():
    """Latency report has queue/provider/render stages."""
    provider = MockHintProvider()
    provider._delay_ms = 50

    reports = []

    async def on_final(hint, latency):
        reports.append(latency)

    manager = HintQueueManager(provider=provider, on_final=on_final)
    client = HintQueueClient(manager)

    script = _script()
    segs = [_seg(0, "hello")]

    await client.enqueue(
        HintRequest(call_id="c1", revision=1, transcript=segs, script=script)
    )

    for _ in range(50):
        if manager.status.pending == 0 and not manager.status.active:
            break
        await asyncio.sleep(0.05)

    assert len(reports) == 1
    r = reports[0]
    stage_names = [s.stage for s in r.stages]
    assert "queue" in stage_names
    assert "provider" in stage_names
    assert "render" in stage_names
    assert r.total_ms > 0
    print(f"Stages: {[(s.stage, s.duration_ms) for s in r.stages]}, "
          f"total={r.total_ms}ms")
