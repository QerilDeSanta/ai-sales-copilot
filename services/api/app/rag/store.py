"""Qdrant Local wrapper (embedded engine, on-disk in %LOCALAPPDATA%).

- Collection is versioned: {prefix}_{kb_revision} (kb_v1 -> reindex => bump revision).
- Vectors: 384 dims, COSINE.
- Payload per point: source, heading, chunk_index, content_hash, categories(list), text.
- Idempotent upsert: point id == chunk_id (uuid5 of kb_revision+source+heading+index),
  so re-loading the same bundle never duplicates.
"""

from __future__ import annotations

import threading
from pathlib import Path

from app.core.config import settings


def qdrant_local_path() -> Path:
    if settings.qdrant_path:
        return Path(settings.qdrant_path)
    local_app = Path(__import__("os").environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local_app / "ai-sales-copilot" / "qdrant"


class VectorStore:
    def __init__(self) -> None:
        self._client = None
        self._lock = threading.Lock()

    def _ensure_client(self):
        if self._client is None:
            with self._lock:
                if self._client is None:
                    from qdrant_client import QdrantClient

                    path = qdrant_local_path()
                    path.mkdir(parents=True, exist_ok=True)
                    self._client = QdrantClient(path=str(path))
        return self._client

    @property
    def collection_name(self) -> str:
        return f"{settings.rag_collection_prefix}_{settings.kb_revision}"

    def ensure_collection(self, dim: int | None = None) -> None:
        from qdrant_client.models import Distance, VectorParams

        dim = dim or settings.fastembed_dim
        client = self._ensure_client()
        if not client.collection_exists(self.collection_name):
            client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

    def collection_count(self) -> int:
        client = self._ensure_client()
        if not client.collection_exists(self.collection_name):
            return 0
        info = client.get_collection(self.collection_name)
        return int(info.points_count or 0)

    def upsert_chunks(self, chunks: list[dict], vectors: list[list[float]]) -> None:
        from qdrant_client.models import PointStruct

        self.ensure_collection()
        points = [
            PointStruct(
                id=c["chunk_id"],
                vector=v,
                payload={
                    "source": c["source"],
                    "heading": c.get("heading", ""),
                    "chunk_index": c.get("chunk_index", 0),
                    "content_hash": c["content_hash"],
                    "categories": c.get("categories", []),
                    "text": c["text"],
                    "kb_revision": settings.kb_revision,
                },
            )
            for c, v in zip(chunks, vectors)
        ]
        self._ensure_client().upsert(collection_name=self.collection_name, points=points)

    def search(
        self,
        vector: list[float],
        categories: list[str],
        limit: int | None = None,
    ) -> list[dict]:
        """Filtered search: categories must любом overlap (any-of), revision pinned."""
        from qdrant_client.models import FieldCondition, Filter, MatchAny

        client = self._ensure_client()
        flt = Filter(must=[
            FieldCondition(key="categories", match=MatchAny(any=list(categories))),
            FieldCondition(
                key="kb_revision",
                match=MatchAny(any=[settings.kb_revision]),
            ),
        ])
        hits = client.query_points(
            collection_name=self.collection_name,
            query=vector,
            limit=limit or settings.rag_overfetch,
            query_filter=flt,
            with_payload=True,
        ).points
        return [
            {
                "score": float(h.score),
                "chunk_id": str(h.id),
                "source": h.payload.get("source"),
                "heading": h.payload.get("heading", ""),
                "text": h.payload.get("text", ""),
                "content_hash": h.payload.get("content_hash"),
                "categories": h.payload.get("categories", []),
            }
            for h in hits
        ]

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None
