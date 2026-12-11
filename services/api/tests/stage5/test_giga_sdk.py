"""Stage 5 tests: compact context budgets, SDK provider validation/fallback,
draft-before-final ordering, pending snapshot replacement (coalescing)."""
import asyncio

import numpy as np
import pytest

from app.models.domain import (
    CompiledScript, HintPayload, HintStatus, TranscriptSegment,
)
from app.providers.compact_context import (
    CompactContextBuilder, MAX_TOKENS, MAX_RAG_CHUNKS, MAX_TRANSCRIPT_LINES,
)
from app.providers.giga_sdk_hint import GigaChatSdkHintProvider
from app.queue.hint_queue import HintQueueManager, HintRequest, deterministic_hint


def seg(speaker: str, text: str) -> TranscriptSegment:
    return TranscriptSegment(segment_seq=0, speaker=speaker, text=text,
                             start_ms=0, end_ms=1000, confidence=1)


def script() -> CompiledScript:
    from app.engines.script_engine import compile_script
    raw = {
        "script_id": "s", "name": "S", "version": "1", "entry_node": "a",
        "nodes": [
            {"id": "a", "type": "opening", "title": "A", "body": "ba",
             "outgoing_edges": ["e1"], "knowledge_categories": []},
            {"id": "b", "type": "pitch", "title": "B", "body": "bb",
             "outgoing_edges": [], "knowledge_categories": ["pricing"]},
        ],
        "edges": [{"id": "e1", "from_node": "a", "to_node": "b", "condition": None}],
    }
    return compile_script(raw)


# ---- compact context ----

def test_compact_context_limits():
    s = script()
    b = CompactContextBuilder(s)
    transcript = [seg("agent", f"реплика {i} "*5) for i in range(10)]
    rag = [{"text": "x"*1000, "source": "a.md", "score": 0.9} for _ in range(5)]
    ctx = b.build(transcript, "a", rag)
    assert ctx.max_tokens == MAX_TOKENS == 170
    assert "реплика" in ctx.user
    assert "реплика 0" not in ctx.user and "реплика 9" in ctx.user, "only last 3-4 lines"
    assert ctx.allowed_ids == ["a", "b"], "precompiled allowed ids"
    body = ctx.user
    chunks_lines = [l for l in body.splitlines() if l.startswith("- [")]
    assert len(chunks_lines) <= MAX_RAG_CHUNKS == 3
    assert all(len(l) <= 640 for l in chunks_lines), "chunks clamped to 500-600 chars"
    # enum present in the strict schema
    assert ctx.response_schema()["json_schema"]["schema"]["properties"]["script_node_id"]["enum"] == ["a", "b"]


# ---- SDK provider validation / fallback (fake client, no network) ----

class FakeClient:
    def __init__(self, behavior: str):
        self.behavior = behavior
        self.calls = 0

    async def achat_parse(self, payload, *, response_format, strict=True):
        self.calls += 1
        if self.behavior == "valid":
            return None, response_format(
                exact_phrase="Назовите размер вашей команды",
                bullets=["уточнить цикл", "предложить демо"],
                script_node_id="a", confidence=0.8,
            )
        if self.behavior == "invalid_json":
            raise ValueError("bad json")
        if self.behavior == "wrong_id":
            return None, response_format(
                exact_phrase="x", bullets=[], script_node_id="НЕ_СУЩЕСТВУЕТ",
                confidence=0.9,
            )
        raise TimeoutError("giga timeout")


def make_provider(fake):
    return GigaChatSdkHintProvider(rag=None, client=fake)


@pytest.mark.asyncio
@pytest.mark.parametrize("behavior", ["invalid_json", "wrong_id", "timeout_sim"])
async def test_no_second_llm_call_on_failure(behavior):
    class TimeoutClient(FakeClient):
        async def achat_parse(self, payload, *, response_format, strict=True):
            self.calls += 1
            raise TimeoutError("giga timeout")

    fake = TimeoutClient(behavior="irrelevant") if behavior == "timeout_sim" else FakeClient(behavior)
    p = make_provider(fake)
    p.set_fallback(deterministic_hint([], script(), revision=1))
    hint = await p.generate("call", 1, [], script())
    assert fake.calls == 1, "NO second LLM call after failure"
    assert hint.status == HintStatus.FINAL
    assert hint.script_node_id in ("a", "b"), "deterministic fallback uses valid node"


@pytest.mark.asyncio
async def test_valid_answer_enforces_budgets():
    fake = FakeClient("valid")
    p = make_provider(fake)
    p.set_fallback(deterministic_hint([], script(), 1))
    hint = await p.generate("call", 1, [], script())
    assert hint.script_node_id == "a"
    assert hint.status == HintStatus.FINAL
    bullets = [l for l in hint.body.splitlines() if l.startswith("- ")]
    assert len(bullets) <= 2, "two bullets by default"
    exact = hint.body.splitlines()[0].replace("Next step: ", "")
    assert len(exact.split()) <= 25


# ---- draft immediately after STT; final only after validation ----

@pytest.mark.asyncio
async def test_draft_emitted_immediately_and_final_after_validation():
    class Slow:
        def __init__(self): self.calls = 0
        async def generate(self, call_id, revision, transcript, script):
            self.calls += 1
            await asyncio.sleep(0.3)
            return HintPayload(hint_id="f", revision=revision, status=HintStatus.FINAL,
                               title="T", body="Next step: ok", script_node_id="b",
                               confidence=0.9)

    drafts, finals = [], []

    async def on_draft(h): drafts.append(h.revision)
    async def on_final(h, lat): finals.append(h.revision)

    mgr = HintQueueManager(provider=Slow(), on_draft=on_draft, on_final=on_final)
    s = script()
    draft = deterministic_hint([], s, revision=1)

    # WS layer emits the deterministic draft BEFORE enqueuing (no second check)
    await on_draft(draft)
    await mgr.submit(HintRequest(call_id="c", revision=1, transcript=[], script=s, draft=draft))
    await asyncio.sleep(0.02)
    assert drafts == [1], "draft emitted IMMEDIATELY (before provider finishes)"
    assert finals == []
    await asyncio.sleep(0.6)
    assert finals == [1], "final only after provider validation completes"


@pytest.mark.asyncio
async def test_new_revision_replaces_pending_snapshot():
    class Slow:
        def __init__(self): self.generated = []
        async def generate(self, call_id, revision, transcript, script):
            self.generated.append(revision)
            await asyncio.sleep(0.25)
            return HintPayload(hint_id="f", revision=revision, status=HintStatus.FINAL,
                               title="T", body="Next step: x", script_node_id=None,
                               confidence=0.9)

    finals = []
    async def on_final(h, lat): finals.append(h.revision)

    mgr = HintQueueManager(provider=Slow(), on_final=on_final)
    s = script()
    # all three submit synchronously while the worker has not started yet:
    # rev1 goes active, rev2 is REPLACED by rev3 in the pending snapshot
    await mgr.submit(HintRequest(call_id="c", revision=1, transcript=[], script=s))
    await mgr.submit(HintRequest(call_id="c", revision=2, transcript=[], script=s))
    await mgr.submit(HintRequest(call_id="c", revision=3, transcript=[], script=s))
    await asyncio.sleep(1.0)

    assert finals == [1, 3], "superseded rev2 never emitted; latest pending rev3 runs"
    assert mgr._provider.generated == [1, 3]
