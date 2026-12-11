"""Speech segment model shared by capture/VAD/scheduler."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

Channel = str  # "client" (system/loopback) | "manager" (microphone)


@dataclass
class SpeechSegment:
    channel: Channel
    seq: int                     # per-channel monotonic counter (never lost)
    pcm: np.ndarray              # float32 mono @16k
    start_ms: float = 0.0
    end_ms: float = 0.0

    @property
    def duration_ms(self) -> float:
        return self.end_ms - self.start_ms


@dataclass
class MergedRequest:
    channel: Channel
    pcm: np.ndarray
    seqs: list[int] = field(default_factory=list)
    attempts: int = 0
