"""STT provider: full pipeline wiring (capture/simulation -> VAD -> scheduler
-> transcription engine -> backchannel filter -> transcript batch).

Transcription engines (settings.stt_engine):
- "groq"           : Whisper-large-v3-turbo via Groq (default)
- "salute"         : Sber SaluteSpeech ASR
- "local"          : faster-whisper offline (no keys; synonyms: "offline",
                     "faster-whisper")

Backchannel filter (exact interjections only, gated by audio duration):
silence (VAD never emits) and short "угу/ага" must NOT reach the transcript,
hence never trigger GigaChat.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import AsyncIterator

from app.core.config import settings
from app.models.domain import TranscriptSegment, Speaker
from app.stt.segments import SpeechSegment
from app.stt.scheduler import STTScheduler

BACKCHANNEL = {
    "угу",
    "угум",
    "угу!",
    "угу.",
    "угу?",
    "угу?",
    "ага",
    "ага!",
    "ага.",
    "ага?",
    "м-м",
    "мм",
    "ммм",
    "ну",
    "ну да",
    "да",
    "да да",
    "ну-ну",
    "вот",
    "ок",
    "окей",
    "хорошо",
    "ладно",
    "yes",
    "yeah",
    "yep",
    "ok",
    "uh-huh",
    "mm-hm",
    "mhm",
    "aha",
    "uhu",
}
_STRIP = re.compile(r"[\s.,!?;:\-—\"'()]+")

# length of each merged request's audio, used for the duration gate:
_MS_PER_SAMPLE = 1 / 16.0


def is_backchannel(text: str, audio_duration_ms: float) -> bool:
    """True -> segment must be DROPPED (exact interjection, short audio)."""
    if audio_duration_ms >= settings.stt_backchannel_min_ms:
        return False
    norm = _STRIP.sub("", text.lower())
    return norm in BACKCHANNEL


def _similar(a: str, b: str) -> float:
    from difflib import SequenceMatcher

    na, nb = _STRIP.sub("", a.lower()), _STRIP.sub("", b.lower())
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def _stems(text: str) -> list[str]:
    return [w[:5] for w in _STRIP.sub(" ", text.lower()).split() if len(w) > 2]


def _stems(text: str) -> list[str]:
    return [w[:5] for w in _STRIP.sub(" ", text.lower()).split() if len(w) > 2]


def _trigrams(text: str) -> set[str]:
    s = _STRIP.sub("", text.lower())
    return {s[i : i + 3] for i in range(max(0, len(s) - 2))}


def _containment(part: str, whole: str) -> float:
    """Share of `part`'s character trigrams that also occur in `whole`.

    Echo arrives late and garbled (ASR hears "минувку"/"вода мая" for the
    client's words), so word matching stays ~0.35 while real answers measure
    <0.15. Character trigrams are robust to that distortion: measured 0.41-0.61
    for echo vs 0.05-0.15 for genuine manager speech.
    """
    grams = _trigrams(part)
    if len(grams) < 12:  # too short to judge
        return 0.0
    pool = _trigrams(whole)
    return len(grams & pool) / len(grams)


def is_echo(
    text: str, channel: str, recent: list[tuple[str, float, str]], window_s: float = 5.0
) -> bool:
    """True -> manager segment is just the speakers bleeding into the mic.

    Without a headset the microphone re-captures the client's voice, which
    would duplicate every client phrase as if the manager said it (and trigger
    a second, wrong hint). Text-level echo suppression is device independent.
    """
    if channel != "manager":
        return False
    now = time.monotonic()
    client_text = " ".join(
        t for ch, ts, t in recent if ch == "client" and now - ts <= window_s
    )
    if not client_text:
        return False
    return _containment(text, client_text) >= 0.3


def _select_transcriber(settings_obj=settings):
    """Choose the transcription engine:
    'salute' -> Sber SaluteSpeech, 'local'/'offline'/'faster-whisper' ->
    local faster-whisper (offline, no keys), otherwise Groq Whisper."""
    if settings_obj.stt_engine == "salute":
        from app.stt.salute_asr import SaluteAsrClient

        print("[salute] stt_engine=salute -> Sber SaluteSpeech ASR")
        return SaluteAsrClient()
    if settings_obj.stt_engine in ("local", "offline", "faster-whisper"):
        from app.stt.whisper_offline import OfflineWhisperTranscriber

        print(
            f"[stt] stt_engine={settings_obj.stt_engine!r} -> local Whisper (offline)"
        )
        return OfflineWhisperTranscriber()

    from app.stt.groq_client import AsyncGroqTranscriber

    return AsyncGroqTranscriber()


class GroqSttProvider:
    def __init__(self) -> None:
        self._seq = 0
        self._scheduler: STTScheduler | None = None
        self._transcriber = _select_transcriber()
        self._source = None
        self._capture_q: asyncio.Queue = asyncio.Queue()
        self._result_q: asyncio.Queue = asyncio.Queue()

    async def stream(self, call_id: str) -> AsyncIterator[list[TranscriptSegment]]:
        if self._transcriber is None:
            self._transcriber = _select_transcriber()
        self._scheduler = STTScheduler(self._transcriber, on_result=self._on_result)

        # TWO queues: capture segments -> scheduler; scheduler results -> here.
        cap_q: asyncio.Queue = asyncio.Queue()
        res_q: asyncio.Queue = asyncio.Queue()
        self._result_q = res_q

        if settings.stt_sim_client or settings.stt_sim_manager:
            from app.stt.simulation import FileSimulation

            self._source = FileSimulation(
                settings.stt_sim_client,
                settings.stt_sim_manager,
                speed=float(settings.stt_sim_speed),
            )
        else:
            from app.stt.capture import PyAudioWpatchCapture

            self._source = PyAudioWpatchCapture()

        self._source.start(cap_q, asyncio.get_running_loop())
        print(f"[stt] provider started for call {call_id[:8]}")

        async def pump() -> None:
            while True:
                seg = await cap_q.get()
                await self._scheduler.submit(seg)

        pump_task = asyncio.create_task(pump())

        try:
            recent: list[tuple[str, float, str]] = []
            while True:
                channel, dur_ms, text, audio_ms = await res_q.get()
                if not text:
                    continue
                if is_backchannel(text, audio_ms):
                    print(f"[stt] backchannel dropped: {text!r} ({audio_ms:.0f}ms)")
                    continue
                if is_echo(text, channel, recent):
                    print(f"[stt] echo dropped ({channel}): {text[:60]!r}")
                    continue
                recent.append((channel, time.monotonic(), text))
                if len(recent) > 8:
                    recent.pop(0)
                self._seq += 1
                now_ms = self._seq * 1000
                yield [
                    TranscriptSegment(
                        segment_seq=self._seq,
                        speaker=(
                            Speaker.AGENT if channel == "manager" else Speaker.CUSTOMER
                        ),
                        text=text,
                        start_ms=max(0, now_ms - int(audio_ms)),
                        end_ms=now_ms,
                        confidence=0.9,
                    )
                ]
        finally:
            pump_task.cancel()
            if self._source:
                self._source.stop()
            if self._scheduler:
                await self._scheduler.close()
            if self._transcriber and hasattr(self._transcriber, "aclose"):
                await self._transcriber.aclose()

    async def _on_result(self, segs: list[SpeechSegment], text: str) -> None:
        """Called by the scheduler (in-loop) when a merged request finished."""
        channel = segs[0].channel if segs else "client"
        dur_ms = sum(max(0.0, s.end_ms - s.start_ms) for s in segs) or 0.0
        if not dur_ms:
            # derive from seqs count as fallback
            dur_ms = max(600.0, 400.0 * len(segs))
        self._result_q.put_nowait((channel, dur_ms, text, dur_ms))
