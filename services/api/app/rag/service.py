"""RagService -- orchestrates chunking, embedding, Qdrant, LRU cache, executor.

retrieve(query, categories, script_version) -> list[chunk dicts]  (<= top_k)

Cache semantics: key = normalized query + sorted categories + script_version +
kb_revision. On hit: NO ONNX inference and NO Qdrant IO happens.
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Iterable

from app.core.config import settings
from app.rag.cache import RagLRUCache
from app.rag.embedder import Embedder
from app.rag.executor import run_cpu
from app.rag.store import VectorStore


class RagUnavailable(Exception):
    """Raised when RAG cannot serve (disabled, no collection, no embedder)."""


class RagService:
    def __init__(self) -> None:
        self.cache = RagLRUCache(maxsize=settings.rag_cache_maxsize)
        self.embedder = Embedder()
        self.store = VectorStore()
        self._warm = False
        self._demo_loaded = False
        # app/rag/service.py -> repo root is parents[4]
        self._demo_dir = (
            Path(settings.demo_dir) if settings.demo_dir
            else Path(__file__).resolve().parents[4] / "services" / "api" / "demo"
        )

    # -- properties --

    @property
    def enabled(self) -> bool:
        return settings.rag_enabled and settings.rag_backend != "disabled"

    @property
    def demo_dir(self) -> Path:
        return self._demo_dir

    def demo_paths(self) -> tuple[Path, Path]:
        demo = self._demo_dir / "prebuilt"
        return demo / "demo_vectors.npz", demo / "demo_payload.jsonl"

    # -- lifecycle --

    def warmup_sync(self) -> None:
        """Blocking warm-up: load embedder, embed one tiny query."""
        if not self.enabled:
            return
        self.store.ensure_collection()
        self.embedder.warmup()
        self._warm = True

    async def warmup(self) -> None:
        if self.enabled:
            await run_cpu(self.warmup_sync)

    # -- demo bootstrap --

    def load_demo_bundle_sync(self) -> int:
        """First-run path: upload PRECOMPUTED vectors into Qdrant.

        No embedding happens here -- vectors come from demo_vectors.npz
        produced by scripts/build_demo_vectors.py at build time.
        """
        if not self.enabled:
            return 0
        npz_path, jsonl_path = self.demo_paths()
        if not (npz_path.exists() and jsonl_path.exists()):
            return 0
        if self.store.collection_count() > 0:
            self._demo_loaded = True
            return 0  # already loaded (idempotent)

        import json

        import numpy as np

        data = np.load(npz_path)
        vectors = data["vectors"]
        with jsonl_path.open("r", encoding="utf-8") as fh:
            chunks = [json.loads(line) for line in fh if line.strip()]
        if len(chunks) != len(vectors):
            raise RuntimeError("demo bundle corrupted: vectors/payload length mismatch")

        # uploads must go through the shared executor (bounds CPU contention)
        self.store.ensure_collection()
        batch = 256
        for i in range(0, len(chunks), batch):
            self.store.upsert_chunks(chunks[i:i + batch], [v.tolist() for v in vectors[i:i + batch]])
        self._demo_loaded = True
        print(f"[rag] demo bundle loaded: {len(chunks)} vectors -> {self.store.collection_name} (no embedding)")
        return len(chunks)

    async def ensure_ready(self) -> None:
        """Startup sequence: demo bundle load (first run) + warm-up embed."""
        if not self.enabled:
            return
        await run_cpu(self.load_demo_bundle_sync)
        if settings.rag_warmup:
            await self.warmup()

    # -- ingestion (build-time / optional runtime reindex) --

    def ingest_directory_sync(self, directory: Path) -> int:
        """Full pipeline: parse -> chunk -> embed -> upsert. NOT for user demo."""
        from app.rag.chunking import chunk_file

        chunks: list[dict] = []
        for order, path in enumerate(sorted(directory.rglob("*"))):
            if not path.is_file() or path.suffix.lower() not in {".md", ".markdown", ".txt", ".pdf", ".docx"}:
                continue
            chunks.extend(chunk_file(
                path,
                target_chars=settings.rag_chunk_target_chars,
                overlap_chars=settings.rag_chunk_overlap_chars,
                kb_revision=settings.kb_revision,
            ))
        if not chunks:
            return 0
        vectors = self.embedder.embed_passages([c["text"] for c in chunks])
        # demote chunk ids from uuid5(file-based) to embed-agnostic: keep as-is
        self.store.upsert_chunks(chunks, vectors)
        return len(chunks)

    # -- retrieval --

    async def retrieve(
        self,
        query: str,
        categories: list[str] | None,
        script_version: str,
    ) -> list[dict]:
        """Main API. Empty categories -> caller should skip RAG entirely."""
        if not self.enabled:
            return []
        cats = [c.strip() for c in (categories or []) if c.strip()]
        if not cats:
            return []  # nothing to filter on -> skip RAG by contract (no IO at all)

        key = self.cache.make_key(query, cats, script_version, settings.kb_revision)

        def factory() -> list[dict]:
            try:
                if self.store.collection_count() == 0:
                    return []
                vec = self.embedder.embed_query(query)
                raw = self.store.search(vec, cats)
                return self._dedupe(raw)[:settings.rag_top_k]
            except Exception as exc:
                # RAG is best-effort: provider hints must not fail because of it
                print(f"[rag] retrieve failed: {exc!r}")
                return []

        return await run_cpu(lambda: self.cache.get_or_put(key, factory))

    def _dedupe(self, hits: list[dict]) -> list[dict]:
        seen: set[str] = set()
        out: list[dict] = []
        for h in hits:
            marker = h.get("content_hash") or h.get("chunk_id")
            if marker in seen:
                continue
            seen.add(marker)
            out.append(h)
        return out

    # -- stats for benchmark/observability --

    def stats(self) -> dict:
        return {
            "enabled": self.enabled,
            "collection": self.store.collection_name if self.enabled else None,
            "points": self.store.collection_count() if self.enabled else 0,
            "embedder_backend": self.embedder.backend,
            "embedder_loaded": self.embedder.is_loaded(),
            "cache_size": self.cache.size,
            "cache_hits": self.cache.hits,
            "cache_misses": self.cache.misses,
            "demo_loaded": self._demo_loaded,
            "warm": self._warm,
        }


# -- process singleton --

_service: RagService | None = None


def get_rag_service() -> RagService:
    global _service
    if _service is None:
        _service = RagService()
    return _service


def reset_rag_service() -> None:
    global _service
    if _service is not None:
        _service.store.close()
    _service = None
