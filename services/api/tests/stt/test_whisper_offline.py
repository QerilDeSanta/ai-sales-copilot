"""Tests for the OFFLINE local Whisper transcriber (faster-whisper).

No network in CI expectations: if faster-whisper is not installed, the model
tests SKIP (installation is a separate step). If the package IS present but
model weights cannot be loaded (no network for the HF download), the tests
SKIP with a clear message too -- they never FAIL on environment issues.

Synthetic audio is NOT real speech: correctness of recognized text is NOT
asserted, only types/single-load/shape behavior.
"""

from __future__ import annotations

import numpy as np
import pytest

from app.core.config import settings


def _speech_like_pcm(seconds: float = 3.0, sr: int = 16000) -> np.ndarray:
    """Synthetic 'speech-like' audio: amplitude-modulated noise bursts with
    pauses -- enough to exercise the pipeline, not to be understood."""
    rng = np.random.default_rng(42)
    n = int(sr * seconds)
    t = np.arange(n, dtype=np.float32) / sr
    burst = (np.sin(2 * np.pi * 180.0 * t) * 0.4 + rng.normal(0, 0.15, n)).astype(np.float32)
    envelope = (0.5 * (1 + np.sign(np.sin(2 * np.pi * 1.7 * t)))).astype(np.float32)
    pcm = burst * envelope
    return np.clip(pcm, -1.0, 1.0)


def _load_model_or_skip() -> None:
    """Raise pytest.skip if faster-whisper or its weights are unavailable."""
    pytest.importorskip("faster_whisper", reason="faster-whisper not installed (offline engine optional)")
    # probe a real load once; a failed HF download / bad model -> skip, not fail
    from app.stt.whisper_offline import OfflineWhisperTranscriber

    try:
        OfflineWhisperTranscriber()._ensure_model()
    except Exception as exc:  # noqa: BLE001 - any load failure = environment
        pytest.skip(f"offline whisper model could not be loaded: {exc!r}")


# -- wiring (works even without faster-whisper installed: deferred import) --


def test_select_transcriber_wiring(monkeypatch):
    from app.providers.groq_stt import _select_transcriber
    from app.stt.whisper_offline import OfflineWhisperTranscriber

    for engine in ("local", "offline", "faster-whisper"):
        monkeypatch.setattr(settings, "stt_engine", engine)
        assert isinstance(_select_transcriber(), OfflineWhisperTranscriber), engine

    # smoke: unknown engine still falls back to groq (existing behavior)
    from app.stt.groq_client import AsyncGroqTranscriber

    monkeypatch.setattr(settings, "stt_engine", "no-such-engine")
    assert isinstance(_select_transcriber(), AsyncGroqTranscriber)


# -- real model tests (skipped without faster-whisper / weights) --


@pytest.mark.asyncio
async def test_transcribe_returns_str_on_synthetic_audio():
    _load_model_or_skip()
    from app.stt.whisper_offline import OfflineWhisperTranscriber

    t = OfflineWhisperTranscriber()
    text = await t.transcribe(_speech_like_pcm())
    assert isinstance(text, str)
    # noise-only audio: do NOT assert content; empty output is acceptable


@pytest.mark.asyncio
async def test_model_loaded_once_two_calls():
    _load_model_or_skip()
    from app.stt import whisper_offline
    from app.stt.whisper_offline import OfflineWhisperTranscriber

    t = OfflineWhisperTranscriber()
    pcm = np.zeros(16000, dtype=np.float32)
    text1 = await t.transcribe(pcm)
    model_after_first = whisper_offline._MODEL
    assert model_after_first is not None, "model must be loaded after first call"
    text2 = await t.transcribe(pcm)
    assert isinstance(text1, str)
    assert isinstance(text2, str)
    assert whisper_offline._MODEL is model_after_first, "second call must reuse the singleton"


@pytest.mark.asyncio
async def test_zero_pcm_returns_str():
    _load_model_or_skip()
    from app.stt.whisper_offline import OfflineWhisperTranscriber

    t = OfflineWhisperTranscriber()
    text = await t.transcribe(np.zeros(3 * 16000, dtype=np.float32))
    assert isinstance(text, str)  # silence -> possibly "", still a str
