"""LRU cache for RAG lookups.

Key: sha256(normalized_query | sorted categories | script_version | kb_revision).
Value: list of deduplicated chunk dicts asi served to the provider.

A repeated identical query is served WITHOUT touching embedding (ONNX)
or Qdrant -- this is the acceptance criterion for the warm path.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from typing import Any, Callable, Generic, TypeVar

V = TypeVar("V")


class RagLRUCache:
    def __init__(self, maxsize: int = 128) -> None:
        self._maxsize = max(1, maxsize)
        self._data: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()
        # counters for benchmarking
        self.hits = 0
        self.misses = 0

    def make_key(
        self,
        query: str,
        categories: list[str] | tuple[str, ...] | None,
        script_version: str,
        kb_revision: str,
    ) -> str:
        normalized = " ".join(query.lower().split())
        cats = ",".join(sorted({c.strip().lower() for c in (categories or []) if c.strip()}))
        basis = json.dumps(
            {"q": normalized, "c": cats, "sv": script_version, "kb": kb_revision},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Any:
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                self.hits += 1
                return self._data[key]
            self.misses += 1
            return None

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self._maxsize:
                self._data.popitem(last=False)

    def get_or_put(self, key: str, factory: Callable[[], V]) -> V:
        """Factory runs OUTSIDE the lock (it may be slow: embed + qdrant)."""
        hit = self.get(key)
        if hit is not None:
            return hit
        value = factory()
        self.put(key, value)
        return value

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._data)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = 0
            self.misses = 0
