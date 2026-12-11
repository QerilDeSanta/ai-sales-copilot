"""Offline local transcription engine (faster-whisper, NO network, NO keys).

Drop-in transcriber for STTScheduler: `async def transcribe(pcm) -> str`.
- pcm arrives as float32 [-1..1] mono 16 kHz (what faster-whisper accepts
  directly as np.float32);
- the WhisperModel is loaded lazily ONCE (module-level singleton, guarded by
  a lock so concurrent first calls load a single copy);
- inference runs in a worker thread (asyncio.to_thread) so the event loop,
  capture threads and the scheduler slots stay responsive;
- wrong/unavailable model (e.g. weights missing and no network to download)
  raises -- the caller/tests decide whether to skip or degrade.

Env (prefix COPILOT_):
  COPILOT_STT_OFFLINE_MODEL    tiny (default) | base | small | ...
  COPILOT_STT_OFFLINE_DEVICE   cpu (default) | cuda
  COPILOT_STT_OFFLINE_COMPUTE  int8 (default) | float16 | ...
"""

from __future__ import annotations

import asyncio
import re
import threading
from typing import Any

import numpy as np

from app.core.config import settings

SAMPLE_RATE = 16000  # whisper native rate

# Domain glossary: the small model reliably mishears product terms, and these
# are exactly the words the hint engine needs. Biasing the decoder with
# initial_prompt/hotwords measured WORSE (37-39% vs 19% WER) and echoed the
# prompt on short clips, so terms are fixed deterministically after decoding.
_TERM_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:все|всё)\s+(?:оры|ары|эры)\b", re.I), "CRM"),
    (re.compile(r"\b(?:стяры|стеры|сяры|серы|сэры)\b", re.I), "CRM"),
    (re.compile(r"\bамо\s*срм\b", re.I), "amoCRM"),
    (re.compile(r"\bбитрикс\s*24\b", re.I), "Bitrix24"),
    (re.compile(r"\bклауд\s*флоу\b", re.I), "CloudFlow"),
    (re.compile(r"\bклоуд\s*флоу\b", re.I), "CloudFlow"),
    (re.compile(r"\bделк(а|у|и|ой)\b", re.I), r"сделк\1"),
    (re.compile(r"\b(?:миногу|минугу|минуга)\b", re.I), "минутку"),
]


def fix_terms(text: str) -> str:
    """Repair domain terms the acoustic model systematically mishears."""
    for pattern, repl in _TERM_FIXES:
        text = pattern.sub(repl, text)
    return text


_REPEAT = re.compile(r"(\b[\w\-]+(?:[ ,.!?]+\b[\w\-]+){0,5}[ ,.!?]+)\1{2,}", re.I)


def collapse_repeats(text: str) -> str:
    """Cut Whisper's repetition loops ("...и в этом случае, и в этом случае...").

    On near-silence the model can emit the same phrase dozens of times; the
    loop is meaningless for a hint and floods the transcript.
    """
    prev = None
    while prev != text:
        prev = text
        text = _REPEAT.sub(r"\1", text)
    return text.strip()


# module-level singleton: one WhisperModel per (model, device, compute)
_MODEL: Any = None
_MODEL_KEY: tuple[str, str, str] | None = None
_MODEL_LOCK = threading.Lock()


class OfflineWhisperTranscriber:
    """Local faster-whisper transcriber, compatible with STTScheduler."""

    def __init__(
        self,
        model_size: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
        prompt: str | None = None,
    ) -> None:
        self._model_size = model_size or settings.stt_offline_model
        self._device = device or settings.stt_offline_device
        self._compute = compute_type or settings.stt_offline_compute
        self._prompt = settings.stt_offline_prompt if prompt is None else prompt

    def _ensure_model(self) -> Any:
        """Blocking load; returns the shared WhisperModel (or raises)."""
        global _MODEL, _MODEL_KEY
        key = (self._model_size, self._device, self._compute)
        with _MODEL_LOCK:
            if _MODEL is not None and _MODEL_KEY == key:
                return _MODEL
            from faster_whisper import WhisperModel  # deferred: heavy import

            print(
                f"[offline-whisper] loading model '{self._model_size}' "
                f"device={self._device} compute={self._compute} ..."
            )
            model = WhisperModel(
                self._model_size,
                device=self._device,
                compute_type=self._compute,
            )
            _MODEL = model
            _MODEL_KEY = key
            ram_hint = {"tiny": "~300 MB", "base": "~500 MB", "small": "~1 GB"}
            print(
                f"[offline-whisper] model '{self._model_size}' ready "
                f"(device={self._device}, compute={self._compute}, "
                f"RAM {ram_hint.get(self._model_size, 'model-size dependent')})"
            )
            return _MODEL

    def _transcribe_sync(self, pcm: np.ndarray) -> str:
        """Blocking inference: float32 [-1..1] mono 16 kHz -> text."""
        audio = np.asarray(pcm, dtype=np.float32)
        model = self._ensure_model()
        segments, _info = model.transcribe(
            audio,
            language="ru",
            # VAD already ran upstream (Silero): a second pass here would only
            # add latency and occasionally clip the first syllable.
            vad_filter=False,
            beam_size=1,  # low-latency over quality
            # ONE decode pass. The default temperature ladder re-decodes the
            # same clip up to 6 times on "suspicious" audio, which turned a
            # 1.6 s fragment into a 21 s stall during a live call.
            temperature=0.0,
            condition_on_previous_text=False,
            # NOTE: no initial_prompt/hotwords (measured WORSE: 37-39% vs 19%
            # WER, plus prompt echo on short clips) and no without_timestamps
            # (19% -> 32% WER). Timestamps stay enabled on purpose.
        )
        return collapse_repeats(fix_terms(" ".join(s.text for s in segments).strip()))

    async def transcribe(self, pcm: np.ndarray) -> str:
        """Never blocks the event loop: load + inference run in a thread."""
        return await asyncio.to_thread(self._transcribe_sync, pcm)

    async def aclose(self) -> None:
        """Protocol-compatible shutdown hook (nothing to close: local model)."""
        return None
