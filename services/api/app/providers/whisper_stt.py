"""WhisperStt -- real streaming speech-to-text via faster-whisper.

Audio sources (Windows):
- microphone  -> Speaker.AGENT   (what the sales manager says)
- system audio (WASAPI loopback) -> Speaker.CUSTOMER (the other side of the call)

Audio is captured with `sounddevice` on background streams, accumulated into
chunks of `chunk_seconds`, and transcribed by faster-whisper in a worker thread
so the asyncio event loop stays responsive.

Implements the same protocol as MockStt: `async def stream(call_id)` yielding
batches of TranscriptSegment.
"""

from __future__ import annotations

import asyncio
import queue
import time
from typing import AsyncIterator, Optional

import numpy as np

from app.models.domain import TranscriptSegment, Speaker
from app.core.keys import whisper_config

SAMPLE_RATE = 16000  # whisper native rate


class _ChannelCapture:
    """A sounddevice InputStream pushing float32 mono blocks into a thread-safe queue."""

    def __init__(
        self,
        label: str,
        loopback: bool = False,
        sample_rate: int = SAMPLE_RATE,
        blocksize_ms: int = 100,
    ) -> None:
        import sounddevice as sd  # noqa: deferred import

        self._sd = sd
        self.label = label
        self.blocks: "queue.Queue[np.ndarray]" = queue.Queue()
        self._stream: Optional[sd.InputStream] = None

        kwargs: dict = {
            "samplerate": sample_rate,
            "channels": 1,
            "dtype": "float32",
            "blocksize": max(1, int(sample_rate * blocksize_ms / 1000)),
            "callback": self._on_audio,
        }

        if loopback:
            # WASAPI loopback captures the default OUTPUT device (remote party's voice)
            out_device = sd.query_devices(kind="output")
            kwargs["device"] = out_device["index"]
            kwargs["extra_settings"] = sd.WasapiSettings(loopback=True)
            self.label = f"{label}({out_device['name']})"

        self._stream = sd.InputStream(**kwargs)

    def start(self) -> None:
        assert self._stream is not None
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def _on_audio(self, indata, frames, time_info, status) -> None:
        if status:
            pass  # overflow etc. -- drop silently, best-effort capture
        self.blocks.put(indata[:, 0].copy())

    def drain(self) -> np.ndarray:
        """Pop everything accumulated so far; concatenated float32 array."""
        chunks: list[np.ndarray] = []
        while True:
            try:
                chunks.append(self.blocks.get_nowait())
            except queue.Empty:
                break
        if not chunks:
            return np.empty(0, dtype=np.float32)
        return np.concatenate(chunks)


class WhisperStt:
    """Real STT provider. Two channels: mic (agent) + system loopback (customer)."""

    def __init__(self) -> None:
        cfg = whisper_config()
        self._model_size = cfg["model_size"]
        self._device = cfg["device"]
        self._compute_type = cfg["compute_type"]
        self._language = cfg["language"]
        self._chunk_s = max(0.5, cfg["chunk_seconds"])
        self._silence_rms = cfg["silence_rms_threshold"]
        self._model = None  # faster-whisper WhisperModel, loaded lazily

    # -- model loading / inference (blocking, run in a thread) --

    def _ensure_model(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel

        print(f"[whisper] loading model '{self._model_size}' device={self._device} ...")
        self._model = WhisperModel(
            self._model_size,
            device=self._device,
            compute_type=self._compute_type,
        )
        print("[whisper] model ready")

    def _transcribe(self, audio: np.ndarray) -> list[str]:
        assert self._model is not None
        segments, _info = self._model.transcribe(
            audio,
            language=self._language,
            vad_filter=True,
            beam_size=1,  # low-latency over quality
            condition_on_previous_text=False,
        )
        return [s.text.strip() for s in segments if s.text.strip()]

    # -- provider protocol --

    async def stream(self, call_id: str) -> AsyncIterator[list[TranscriptSegment]]:
        try:
            import sounddevice  # noqa: F401  (presence check)
        except ImportError as exc:
            raise RuntimeError(
                "WhisperStt requires the 'whisper' extra: pip install -e '.[whisper]'"
            ) from exc

        # Load model off the event loop (heavy, several seconds on first run)
        await asyncio.to_thread(self._ensure_model)

        mic = _ChannelCapture("mic")
        mic.start()

        sys_cap: Optional[_ChannelCapture] = None
        try:
            sys_cap = _ChannelCapture("system", loopback=True)
            sys_cap.start()
            print(f"[whisper] capturing: mic + system loopback ({sys_cap.label})")
        except Exception as exc:
            sys_cap = None
            print(f"[whisper] system loopback unavailable ({exc}); mic only")

        seq = 0
        base = time.monotonic()
        min_samples = int(SAMPLE_RATE * 0.4)  # skip ultra-short fragments

        try:
            while True:
                await asyncio.sleep(self._chunk_s)

                channels = [(Speaker.AGENT, mic.drain())]
                if sys_cap is not None:
                    channels.append((Speaker.CUSTOMER, sys_cap.drain()))

                segments: list[TranscriptSegment] = []
                for speaker, audio in channels:
                    if audio.size < min_samples:
                        continue
                    if float(np.sqrt(np.mean(np.square(audio)))) < self._silence_rms:
                        continue  # silence -- do not burn model time

                    texts = await asyncio.to_thread(self._transcribe, audio)
                    now_ms = int((time.monotonic() - base) * 1000)
                    dur_ms = int(audio.size / SAMPLE_RATE * 1000)

                    for text in texts:
                        seq += 1
                        segments.append(TranscriptSegment(
                            segment_seq=seq,
                            speaker=speaker,
                            text=text,
                            start_ms=max(0, now_ms - dur_ms),
                            end_ms=now_ms,
                            confidence=0.90,
                        ))

                if segments:
                    yield segments
        finally:
            mic.stop()
            if sys_cap is not None:
                sys_cap.stop()
