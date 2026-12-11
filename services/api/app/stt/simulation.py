"""File-based two-channel simulation: feeds PCM files through the SAME
pipeline (mono -> soxr 16k -> Silero VAD -> segmenter -> scheduler) without
audio devices. Used by tests and by demo mode on machines without capture.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from app.stt.pcm import SoxrResampler, to_mono_f32
from app.stt.segments import SpeechSegment
from app.stt.vad import SileroVad, VADSegmenter, fresh_silero_state


class _FileWorker(threading.Thread):
    """Streams a file as one channel in ~real time (speed factor configurable)."""

    def __init__(self, channel: str, path: Path, speed: float,
                 vad: SileroVad | None, loop: asyncio.AbstractEventLoop,
                 out_q: "asyncio.Queue[SpeechSegment]") -> None:
        super().__init__(daemon=True, name=f"stt-sim-{channel}")
        self.path = path
        self.channel = channel
        self.path = path
        self.speed = speed
        self.vad = vad
        self.loop = loop
        self.out_q = out_q
        self._stop_flag = threading.Event()
        self.segmenter = VADSegmenter(channel)
        self.state = fresh_silero_state() if vad else None
        self.error: Exception | None = None

    def stop(self) -> None:
        self._stop_flag.set()

    def run(self) -> None:
        try:
            data, rate = sf.read(str(self.path), dtype="float32", always_2d=True)
            mono = to_mono_f32(data)
            resampler = SoxrResampler(rate)
            pcm16k = resampler.push(mono, last=True)

            frame = 512
            sleep_s = frame / 16000.0 / max(self.speed, 0.01)
            vad = self.vad
            for off in range(0, pcm16k.size, frame):
                if self._stop_flag.is_set():
                    return
                chunk = pcm16k[off:off + frame]
                if chunk.size < frame:
                    chunk = np.pad(chunk, (0, frame - chunk.size))
                prob = 1.0  # no VAD -> treat every frame as speech
                if vad is not None:
                    prob, self.state = vad.speech_prob(chunk, self.state)
                seg = self.segmenter.feed(chunk, prob)
                if seg:
                    self.loop.call_soon_threadsafe(self.out_q.put_nowait, seg)
                self._stop_flag.wait(sleep_s)
            seg = self.segmenter.flush()
            if seg:
                self.loop.call_soon_threadsafe(self.out_q.put_nowait, seg)
        except Exception as exc:
            self.error = exc
            print(f"[stt] sim {self.channel} crashed: {exc!r}")


class FileSimulation:
    """Two-channel file simulation (client + manager tracks)."""

    def __init__(self, client_file: str, manager_file: str, speed: float = 1.0,
                 vad: bool = True) -> None:
        self.client_file = client_file
        self.manager_file = manager_file
        self.speed = speed
        self.use_vad = vad
        self.workers: list[_FileWorker] = []

    def start(self, out_q: "asyncio.Queue[SpeechSegment]",
              loop: asyncio.AbstractEventLoop) -> None:
        vad = SileroVad() if self.use_vad else None
        for channel, path in (("client", self.client_file), ("manager", self.manager_file)):
            if not path or not Path(path).exists():
                print(f"[stt] sim: skip missing file for {channel}: {path}")
                continue
            w = _FileWorker(channel, Path(path), self.speed, vad, loop, out_q)
            self.workers.append(w)
        for w in self.workers:
            w.start()
        print(f"[stt] simulation started: {[w.channel for w in self.workers]}")

    def stop(self) -> None:
        for w in self.workers:
            w.stop()

