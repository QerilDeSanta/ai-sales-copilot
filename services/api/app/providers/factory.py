"""Provider factory -- builds STT / Hint providers from settings.

Selection via environment (env prefix COPILOT_):
    COPILOT_STT_PROVIDER=mock|whisper|salute|groq
    COPILOT_HINT_PROVIDER=mock|giga|groq

Heavy/real providers are imported lazily so the mock mode has zero extra deps.
"""

from __future__ import annotations

from app.core.config import settings


def build_stt():
    if settings.stt_provider == "whisper":
        from app.providers.whisper_stt import WhisperStt

        return WhisperStt()
    if settings.stt_provider == "salute":
        from app.providers.salute_stt import SaluteStt

        return SaluteStt()
    if settings.stt_provider == "groq":
        from app.providers.groq_stt import GroqSttProvider

        return GroqSttProvider()
    return __import__("app.providers.mock_stt", fromlist=["MockStt"]).MockStt()


def build_hint():
    if settings.hint_provider == "giga":
        # Official SDK provider (GigaChat-2, structured output, strict validation)
        from app.providers.giga_sdk_hint import GigaChatSdkHintProvider

        return GigaChatSdkHintProvider(rag=_maybe_rag())
    if settings.hint_provider == "groq":
        from app.providers.groq_hint import GroqHintProvider

        return GroqHintProvider(rag=_maybe_rag())
    return __import__("app.providers.mock_hint", fromlist=["MockHintProvider"]).MockHintProvider(rag=_maybe_rag())


def _maybe_rag():
    """Inject the RAG service when enabled; None keeps providers RAG-free."""
    if not settings.rag_enabled:
        return None
    from app.rag import get_rag_service

    return get_rag_service()


def stt_provider_name() -> str:
    """Active STT provider id (for the Settings UI status panel)."""
    return settings.stt_provider


def hint_provider_name() -> str:
    """Active hint provider id (for the Settings UI status panel)."""
    return settings.hint_provider


def stt_available() -> dict[str, bool]:
    """Which STT providers are actually usable in this installation.

    Offline providers (whisper) need their heavy deps; cloud ones need a key.
    Never raises -- a missing dep simply reports unavailable.
    """
    def _importable(module: str) -> bool:
        import importlib.util

        try:
            return importlib.util.find_spec(module) is not None
        except Exception:
            return False

    from app.core import keyring_store

    return {
        "mock": True,
        "whisper": _importable("faster_whisper") and _importable("pyaudiowpatch"),
        "groq": bool(keyring_store.get_secret("groq:api_key")),
        "salute": bool(keyring_store.get_secret("salute:auth_key")),
    }
