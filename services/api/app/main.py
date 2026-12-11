"""FastAPI application entrypoint."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.api.v1.rest import router as rest_router
from app.api.v1.ws import router as ws_router
from app.api.v1.settings import router as settings_router, apply_persisted
from app.api.v1.crm import router as crm_router


async def _warm_stt() -> None:
    """Load the local transcription model in the background.

    The first real call would otherwise block for several seconds while
    faster-whisper loads its weights (and much longer on a cold HF cache).
    Failures are non-fatal: the model is still loaded lazily on first use.
    """
    if settings.stt_provider == "mock":
        return
    if settings.stt_engine not in ("local", "offline", "faster-whisper"):
        return
    try:
        from app.stt.whisper_offline import OfflineWhisperTranscriber

        transcriber = OfflineWhisperTranscriber()
        await asyncio.to_thread(transcriber._ensure_model)
        print(f"[stt] warm: local whisper '{settings.stt_offline_model}' is loaded")
    except Exception as exc:
        print(f"[stt] warm skipped/degraded: {exc!r}")


async def _warm_hint() -> None:
    """Pre-create the GigaChat client and fetch the OAuth token.

    Otherwise the FIRST hint of a call pays an extra ~1 s for TLS + auth on
    top of the model latency; warming keeps every hint around 0.4-0.5 s.
    """
    if settings.hint_provider != "giga":
        return
    try:
        from app.providers.giga_sdk_hint import get_giga_client

        client = get_giga_client()
        await client.aget_token()
        print("[giga] warm: OAuth token acquired")
    except Exception as exc:
        print(f"[giga] warm skipped/degraded: {exc!r}")


async def _warm_rag() -> None:
    """Load the knowledge base in the background.

    Keeping this out of the startup path matters: loading the demo bundle and
    warming the embedder takes longer than a minute on a cold cache, and a
    backend that answers /health only after that looks dead to the desktop UI
    (every page shows "Failed to fetch"). Retrieval is best-effort anyway --
    an empty collection simply yields no context.
    """
    try:
        from app.rag import get_rag_service

        rag = get_rag_service()
        if not rag.enabled:
            return
        await rag.ensure_ready()
        s = rag.stats()
        print(
            f"[rag] ready: collection={s['collection']} points={s['points']} "
            f"embedder={s['embedder_backend'] or 'not-loaded'} warm={s['warm']}"
        )
    except Exception as exc:
        print(f"[rag] warm skipped/degraded: {exc!r}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    apply_persisted()
    print(
        f"{settings.app_name} v{settings.version} "
        f"on http://{settings.host}:{settings.api_port} | hints: {settings.hint_provider}"
    )
    warm_tasks = [
        asyncio.create_task(_warm_stt()),
        asyncio.create_task(_warm_hint()),
        asyncio.create_task(_warm_rag()),
    ]
    yield
    for task in warm_tasks:
        task.cancel()
    # Close Qdrant explicitly: leaving it to __del__ at interpreter shutdown
    # raises a harmless but noisy ImportError (sys.meta_path is None).
    try:
        from app.rag import reset_rag_service

        reset_rag_service()
    except Exception:
        pass


app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(rest_router, prefix="/api/v1")
app.include_router(ws_router)
app.include_router(settings_router, prefix="/api/v1")
app.include_router(crm_router, prefix="/api/v1")
