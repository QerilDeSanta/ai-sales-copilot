"""PCM helpers: stereo->mono downmix + streaming resample to 16 kHz (soxr)."""

from __future__ import annotations

import numpy as np
import soxr

TARGET_RATE = 16000


def to_mono_f32(block: np.ndarray) -> np.ndarray:
    """Any-shape int/float block -> mono float32 [-1..1]."""
    if block.ndim == 1:
        x = block.astype(np.float32)
    else:
        x = block.astype(np.float32)
        if x.shape[1] > 1:
            x = x.mean(axis=1)
        else:
            x = x[:, 0]
    peak = np.max(np.abs(x)) or 1.0
    if peak > 1.0:  # int input
        x = x / (np.iinfo(np.int16).max if block.dtype.kind == "i" else peak)
    return np.clip(x, -1.0, 1.0)


def int16_bytes_to_f32(data: bytes) -> np.ndarray:
    raw = np.frombuffer(data, dtype="<i2")
    return raw.astype(np.float32) / 32768.0


def int16_bytes_to_mono(data: bytes, channels: int) -> np.ndarray:
    """Interleaved int16 PCM -> mono float32 in [-1..1].

    A multichannel device delivers interleaved samples; treating them as a
    flat mono stream doubles the sample count, which makes the resampler run
    the audio at 2x speed and mixes channels into noise. Downmix FIRST.
    """
    raw = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1 and raw.size >= channels:
        usable = (raw.size // channels) * channels
        raw = raw[:usable].reshape(-1, channels).mean(axis=1)
    return np.clip(raw, -1.0, 1.0)


class SoxrResampler:
    """Streaming resampler to 16 kHz mono. One instance PER channel (stateful)."""

    def __init__(self, in_rate: int) -> None:
        self._stream = soxr.ResampleStream(in_rate, TARGET_RATE, 1, dtype="float32")

    def push(self, mono: np.ndarray, last: bool = False) -> np.ndarray:
        return self._stream.resample_chunk(mono, last=last)
