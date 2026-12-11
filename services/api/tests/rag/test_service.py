"""Service-level tests: empty categories skip RAG entirely; idempotent demo load.

Embedder and store are stubbed so no ONNX / no heavyweight deps needed here.
"""
import json
from pathlib import Path

import numpy as np
import pytest


class _BoomEmbedder:
    """Any accidental embedding path in a skip-test must fail loudly."""
    def __getattr__(self, name):
        raise AssertionError("embedder must NOT be touched when categories are empty")


class _FakeEmbedder:
    def __init__(self):
        self.calls = 0

    def embed_passages(self, texts):
        self.calls += 1
        return [[0.1] * 8 for _ in texts]

    def embed_query(self, q):
        self.calls += 1
        return [0.2] * 8


class _CountingStore:
    def __init__(self):
        self.points = 3  # pre-filled collection
        self.search_calls = 0

    def ensure_collection(self, dim=None):
        pass

    def collection_count(self):
        return self.points

    def upsert_chunks(self, chunks, vectors):
        self.points = len(chunks)

    def search(self, vector, categories, limit=None):
        self.search_calls += 1
        return [
            {"score": 0.9, "chunk_id": "a", "content_hash": "ha", "text": "ta", "source": "s", "heading": "", "categories": ["pricing"]},
            {"score": 0.8, "chunk_id": "b", "content_hash": "ha", "text": "ta", "source": "s", "heading": "", "categories": ["pricing"]},  # duplicate hash
            {"score": 0.7, "chunk_id": "c", "content_hash": "hc", "text": "tc", "source": "s", "heading": "", "categories": ["pricing"]},
        ]


@pytest.mark.asyncio
async def test_empty_categories_skip_rag_entirely(monkeypatch, tmp_path):
    from app.core.config import settings
    from app.rag.service import RagService

    monkeypatch.setattr(settings, "rag_enabled", True)
    svc = RagService()
    monkeypatch.setattr(svc, "embedder", _BoomEmbedder())
    monkeypatch.setattr(svc, "store", _CountingStore())

    out = await svc.retrieve("anything", [], "1.0.0")
    assert out == []


@pytest.mark.asyncio
async def test_dedupe_caps_at_top_k(monkeypatch):
    from app.core.config import settings
    from app.rag.service import RagService

    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "rag_top_k", 3)
    svc = RagService()
    monkeypatch.setattr(svc, "embedder", _FakeEmbedder())
    store = _CountingStore()
    monkeypatch.setattr(svc, "store", store)

    out = await svc.retrieve("сколько стоит?", ["pricing"], "1.0.0")
    # three raw hits, one duplicate by content_hash -> dedupe to 2, still <= top_k
    assert len(out) == 2
    assert [c["chunk_id"] for c in out] == ["a", "c"]
    assert store.search_calls == 1


@pytest.mark.asyncio
async def test_cache_hits_avoid_embed_and_search(monkeypatch):
    from app.core.config import settings
    from app.rag.service import RagService

    monkeypatch.setattr(settings, "rag_enabled", True)
    svc = RagService()
    embedder = _FakeEmbedder()
    monkeypatch.setattr(svc, "embedder", embedder)
    store = _CountingStore()
    monkeypatch.setattr(svc, "store", store)

    await svc.retrieve("q", ["pricing"], "1.0.0")
    first_calls = embedder.calls
    assert store.search_calls == 1

    out = await svc.retrieve("q", ["pricing"], "1.0.0")
    assert out, "cache must serve the same result"
    assert embedder.calls == first_calls, "repeat must NOT re-embed (no ONNX)"
    assert store.search_calls == 1, "repeat must NOT re-query Qdrant"
    assert svc.cache.hits == 1 and svc.cache.misses == 1


@pytest.mark.asyncio
async def test_demo_bundle_load_upload_only(monkeypatch, tmp_path: Path):
    """First run: prebuilt .npz/.jsonl are uploaded to Qdrant with ZERO embedding."""
    from app.core.config import settings
    from app.rag.service import RagService

    # prebuilt fixture
    prebuilt = tmp_path / "prebuilt"
    prebuilt.mkdir()
    vectors = np.asarray([[0.1] * 8, [0.2] * 8], dtype=np.float32)
    np.savez_compressed(prebuilt / "demo_vectors.npz", vectors=vectors)
    chunks = [
        {"chunk_id": "id1", "text": "t1", "source": "a.md", "heading": "", "chunk_index": 0,
         "content_hash": "h1", "categories": ["pricing"]},
        {"chunk_id": "id2", "text": "t2", "source": "a.md", "heading": "", "chunk_index": 1,
         "content_hash": "h2", "categories": ["objections"]},
    ]
    (prebuilt / "demo_payload.jsonl").write_text(
        "\n".join(json.dumps(c) for c in chunks), encoding="utf-8"
    )

    monkeypatch.setattr(settings, "rag_enabled", True)
    svc = RagService()
    monkeypatch.setattr(svc, "demo_paths", lambda: (prebuilt / "demo_vectors.npz", prebuilt / "demo_payload.jsonl"))

    class _UpStore:
        def __init__(self):
            self.points = 0
            self.uploads = []
            self.collection_name = "kb_test"

        def ensure_collection(self, dim=None): pass
        def collection_count(self): return self.points
        def upsert_chunks(self, chunks, vectors):
            self.points = len(chunks)
            self.uploads.append((len(chunks), len(vectors)))

    store = _UpStore()
    monkeypatch.setattr(svc, "store", store)

    before_calls = 0  # embedder never instantiated in this path
    n = await __import__("asyncio").to_thread(svc.load_demo_bundle_sync)
    assert n == 2
    assert store.uploads == [(2, 2)]
    # second load: collection already filled -> no-op (idempotent)
    n2 = await __import__("asyncio").to_thread(svc.load_demo_bundle_sync)
    assert n2 == 0 and store.points == 2
    assert svc.embedder.is_loaded() is False
    assert before_calls == 0
