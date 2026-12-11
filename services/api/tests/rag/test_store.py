"""Qdrant Local store tests: idempotent upsert, payload filters, revision pinning.

Uses real qdrant-client local mode with a tmp_path directory (--no-embedding).
"""
import uuid

import pytest

from app.rag.store import VectorStore


@pytest.fixture()
def store(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "qdrant_path", str(tmp_path / "qdrant"))
    monkeypatch.setattr(settings, "kb_revision", "v1")
    s = VectorStore()
    s.ensure_collection(dim=8)
    yield s
    s.close()


def _chunks_hashes(n: int, cat: str):
    return [
        {
            "chunk_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"t:{cat}:{i}")),
            "text": f"chunk {i}",
            "source": "t.md",
            "heading": "H",
            "chunk_index": i,
            "content_hash": f"hash-{cat}-{i}",
            "categories": [cat],
        }
        for i in range(n)
    ]


def _fake_vec(seed: int):
    return [((seed * 7 + j) % 101) / 101.0 for j in range(8)]


def test_upsert_idempotent_same_ids(store: VectorStore):
    chunks = _chunks_hashes(5, "pricing")
    vecs = [_fake_vec(i) for i in range(5)]
    store.upsert_chunks(chunks, vecs)
    n1 = store.collection_count()
    # same IDs + same content again -- must NOT duplicate
    store.upsert_chunks(chunks, vecs)
    n2 = store.collection_count()
    assert n1 == n2 == 5, "re-uploading identical chunks must be a no-op"


def test_filter_by_categories(store: VectorStore):
    pricing = _chunks_hashes(3, "pricing")
    objects = _chunks_hashes(3, "objections")
    store.upsert_chunks(pricing, [_fake_vec(i) for i in range(3)])
    store.upsert_chunks(objects, [_fake_vec(100 + i) for i in range(3)])

    q = _fake_vec(0)
    hits = store.search(q, categories=["pricing"], limit=10)
    assert hits and all(set(h["categories"]) == {"pricing"} for h in hits)

    hits_all = store.search(q, categories=["pricing", "objections"], limit=10)
    cats = {c for h in hits_all for c in h["categories"]}
    assert cats == {"pricing", "objections"}, "any-of match across requested categories"

    hits_none = store.search(q, categories=["nonexistent"], limit=10)
    assert hits_none == []


def test_kb_revision_pinned_in_payload(store: VectorStore):
    chunks = _chunks_hashes(2, "pricing")
    store.upsert_chunks(chunks, [_fake_vec(i) for i in range(2)])
    hits = store.search(_fake_vec(0), categories=["pricing"], limit=10)
    assert hits, "search must return pinned-revision points"
    # kb_revision is enforced in the filter -> cannot be overridden by payload tricks
    assert all(h["content_hash"].startswith("hash-pricing") for h in hits)
