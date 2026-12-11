"""Lossless FLAC encoding (16 kHz mono) via soundfile -- replaces WAV upload."""

from __future__ import annotations

import io

import numpy as np
import soundfile as sf


def encode_flac16k_mono(pcm: np.ndarray, rate: int = 16000) -> bytes:
    """float32 [-1..1] mono -> FLAC container bytes."""
    buf = io.BytesIO()
    sf.write(buf, pcm, rate, format="FLAC", subtype="PCM_16")
    return buf.getvalue()
