"""Silero VAD (ONNX) + per-channel segmentation state machine.

- SileroVad : onnxruntime wrapper; v4 (h/c) and v5 (state) layouts.
  Inference shared, but each channel keeps its OWN state (independent).
- VADSegmenter : speech-probability -> SpeechSegment state machine.
  client  (loopback): silence 300-350 ms, max 4 s
  manager (mic):      silence 500 ms,     max 6-8 s
"""

from __future__ import annotations

import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.core.config import settings
from app.stt.segments import SpeechSegment

SILERO_URLS = [
    "https://github.com/snakers4/silero-vad/raw/master/files/silero_vad.onnx",
    "https://hf-mirror.com/deepghs/silero_vad_onnx/resolve/main/silero_vad.onnx",
]

FRAME_16K = 512


def silero_model_path() -> Path:
    # app/stt/vad.py -> services/api is parents[2]; cache lives there
    base = Path(__file__).resolve().parents[2] / ".hf-cache" / "silero"
    base.mkdir(parents=True, exist_ok=True)
    return base / "silero_vad.onnx"


def ensure_silero_model(path: Path | None = None) -> Path:
    p = path or silero_model_path()
    if p.exists() and p.stat().st_size > 100_000:
        return p
    last_err: Exception | None = None
    for url in SILERO_URLS:
        try:
            urllib.request.urlretrieve(url, p)
            if p.stat().st_size > 100_000:
                print(f"[vad] silero model downloaded -> {p}")
                return p
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"cannot download silero_vad.onnx: {last_err!r}")


def fresh_silero_state() -> dict:
    return {
        "h": np.zeros((2, 1, 128), dtype=np.float32),
        "c": np.zeros((2, 1, 128), dtype=np.float32),
        "state": np.zeros((2, 1, 128), dtype=np.float32),
        "ctx64": np.zeros(64, dtype=np.float32),  # v5: previous chunk tail
    }


class SileroVad:
    def __init__(self, model_path: Path | None = None) -> None:
        import onnxruntime as ort

        path = ensure_silero_model(model_path)
        self.session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        inputs = self.session.get_inputs()
        names = [i.name for i in inputs]
        self._v5 = "state" in names
        self._zero = fresh_silero_state()
        if self._v5:
            shape = next(i.shape for i in inputs if i.name == "state")
            safe = tuple(
                1 if (d is None or isinstance(d, str) or d == -1) else d for d in shape
            )
            self._zero["state"] = np.zeros(safe, dtype=np.float32)

    def speech_prob(self, frame16k: np.ndarray, state: dict) -> tuple[float, dict]:
        """v5: feed 64-sample context + 512-sample chunk (576 total)."""
        chunk = frame16k[-512:].astype(np.float32)
        if self._v5:
            x = np.concatenate(
                [state.get("ctx64", np.zeros(64, dtype=np.float32)), chunk]
            )[None, :]
            out, new_state = self.session.run(
                None,
                {
                    "input": x,
                    "state": state["state"],
                    "sr": np.array([16000], dtype=np.int64),
                },
            )[:2]
            new = dict(state)
            new["state"] = new_state
            new["ctx64"] = chunk[-64:].copy()
            return float(out[0][0]), new
        out, h, c = self.session.run(
            None,
            {
                "input": chunk[None, :],
                "h": state["h"],
                "c": state["c"],
                "sr": np.array([16000], dtype=np.int64),
            },
        )[:3]
        new = dict(state)
        new["h"], new["c"] = h, c
        return float(out[0][0]), new


# ---------------------------------------------------------------- state machine


@dataclass
class SegmenterParams:
    silence_ms: int
    max_seg_ms: int
    start_thresh: float = 0.5
    end_thresh: float = 0.42


def channel_params(channel: str) -> SegmenterParams:
    return SegmenterParams(
        silence_ms=(
            settings.stt_client_silence_ms
            if channel == "client"
            else settings.stt_manager_silence_ms
        ),
        max_seg_ms=(
            settings.stt_client_max_seg_ms
            if channel == "client"
            else settings.stt_manager_max_seg_ms
        ),
        start_thresh=settings.stt_vad_start_thresh,
        end_thresh=settings.stt_vad_end_thresh,
    )


class VADSegmenter:
    """Frame-wise segmentation for ONE channel. Testable without ONNX."""

    # Speech onset never lands exactly on a frame boundary: without a pre-roll
    # the first syllable of every phrase is clipped, which is exactly where
    # Whisper loses context and starts inventing words.
    PREROLL_MS = 300

    def __init__(self, channel: str, seq_start: int = 0) -> None:
        self.channel = channel
        self.params = channel_params(channel)
        self.next_seq = seq_start
        self._t_ms: float = 0.0  # absolute stream cursor
        self._in_speech = False
        self._start_ms: float = 0.0
        self._buf: list[np.ndarray] = []
        self._speech_ms: float = 0.0
        self._silence_ms: float = 0.0
        self._emit_ms: float = 0.0  # speech kept for emit (trailing silence excluded)
        self._preroll: list[np.ndarray] = []
        self._preroll_ms: float = 0.0

    def _mk(self, pcm: np.ndarray) -> SpeechSegment:
        seg = SpeechSegment(
            self.channel,
            self.next_seq,
            pcm,
            self._start_ms,
            self._start_ms + self._emit_ms,
        )
        self.next_seq += 1
        self._in_speech = False
        self._buf = []
        self._speech_ms = self._silence_ms = self._emit_ms = 0.0
        return seg

    def _remember(self, frame_pcm: np.ndarray, frame_ms: float) -> None:
        self._preroll.append(frame_pcm)
        self._preroll_ms += frame_ms
        while self._preroll and self._preroll_ms > self.PREROLL_MS:
            self._preroll_ms -= len(self._preroll[0]) / 16.0
            self._preroll.pop(0)

    def feed(self, frame_pcm: np.ndarray, prob: float) -> SpeechSegment | None:
        frame_ms = len(frame_pcm) / 16.0
        t0 = self._t_ms
        self._t_ms += frame_ms

        if not self._in_speech:
            if prob >= self.params.start_thresh:
                self._in_speech = True
                # start 300 ms BEFORE the trigger frame so the onset survives
                pre = list(self._preroll)
                pre_ms = self._preroll_ms
                self._start_ms = max(0.0, t0 - pre_ms)
                self._buf = pre + [frame_pcm]
                self._speech_ms = pre_ms + frame_ms
                self._silence_ms = 0.0
                self._emit_ms = self._speech_ms
                self._preroll = []
                self._preroll_ms = 0.0
            else:
                self._remember(frame_pcm, frame_ms)
            return None

        self._buf.append(frame_pcm)
        self._speech_ms += frame_ms
        if prob >= self.params.end_thresh:
            self._silence_ms = 0.0
            self._emit_ms = self._speech_ms
        else:
            self._silence_ms += frame_ms

        if self._speech_ms >= self.params.max_seg_ms:
            return self._mk(self._trim_tail(self._emit_ms))

        if self._silence_ms >= self.params.silence_ms:
            if self._emit_ms == self._speech_ms:
                return self._mk(np.concatenate(self._buf))
            return self._mk(self._trim_tail(self._emit_ms))
        return None

    def _trim_tail(self, keep_ms: float) -> np.ndarray:
        pcm = np.concatenate(self._buf)
        expected = max(1, int(keep_ms * 16))
        return pcm[-expected:]

    def flush(self) -> SpeechSegment | None:
        if self._in_speech:
            return self._mk(np.concatenate(self._buf))
        return None
