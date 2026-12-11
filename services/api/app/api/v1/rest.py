"""REST endpoints: health, token, call start."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter

from app.core.config import settings
from app.core.security import issue_token

router = APIRouter()


@router.get("/rag/stats")
async def rag_stats() -> dict:
    """Live RAG observability: collection size, embedder state, LRU counters."""
    from app.rag import get_rag_service

    return get_rag_service().stats()


@router.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "version": settings.version,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/auth/token")
async def get_token() -> dict:
    """Issue a loopback JWT for WebSocket auth."""
    token = issue_token()
    return {"token": token, "expires_in": settings.jwt_expire_seconds}


@router.post("/call/start")
async def start_call(
    script_id: str = "default",
    client_id: str | None = None,
    client_name: str = "",
) -> dict:
    """Start a new call session. Returns call_id and ws_url."""
    import uuid
    call_id = str(uuid.uuid4())
    token = issue_token(subject=f"call:{call_id}")
    from urllib.parse import urlencode
    params = urlencode({
        "token": token,
        "call_id": call_id,
        "script_id": script_id,
        "client_id": client_id or "",
        "client_name": client_name,
    })
    ws_url = f"ws://{settings.host}:{settings.api_port}/ws/copilot?{params}"
    return {"call_id": call_id, "ws_url": ws_url, "script_id": script_id}


@router.get("/providers")
async def providers_status() -> dict:
    """Runtime status of STT / hint / RAG providers (for the Settings UI)."""
    from app.providers.factory import (
        stt_provider_name, hint_provider_name, stt_available,
    )
    rag_info: dict = {"enabled": False}
    try:
        from app.rag import get_rag_service
        rag_info = get_rag_service().stats()
    except Exception:
        pass
    return {
        "stt_provider": stt_provider_name(),
        "stt_engine": settings.stt_engine,
        "stt_available": stt_available(),
        "hint_provider": settings.hint_provider,
        "rag": {
            "enabled": rag_info.get("enabled", False),
            "points": rag_info.get("points", 0),
            "embedder": rag_info.get("embedder_backend"),
            "warm": rag_info.get("warm", False),
        },
    }
