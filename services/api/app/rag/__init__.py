"""RAG subsystem: local Qdrant + E5-small-384 FastEmbed + LRU cache.

Public surface:
    get_rag_service() -> RagService   (process singleton)
"""

from app.rag.service import RagService, get_rag_service, reset_rag_service

__all__ = ["RagService", "get_rag_service", "reset_rag_service"]
