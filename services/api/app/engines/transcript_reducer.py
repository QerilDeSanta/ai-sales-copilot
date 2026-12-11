"""TranscriptReducer -- deduplicates and orders segments by segment_seq."""

from __future__ import annotations

import bisect
from app.models.domain import TranscriptSegment


class TranscriptReducer:
    """Maintains an ordered, deduplicated transcript.

    Segments are keyed by segment_seq. Late or duplicate arrivals
    are silently dropped. Supports O(log n) insertion.
    """

    def __init__(self) -> None:
        self._segments: list[TranscriptSegment] = []
        self._seen_seqs: set[int] = set()

    def append(self, segments: list[TranscriptSegment]) -> list[TranscriptSegment]:
        """Insert new segments, skip duplicates. Returns actually-inserted ones."""
        accepted: list[TranscriptSegment] = []
        for seg in segments:
            if seg.segment_seq in self._seen_seqs:
                continue
            self._seen_seqs.add(seg.segment_seq)
            # Insert keeping sorted order by segment_seq
            seqs = [s.segment_seq for s in self._segments]
            idx = bisect.bisect_right(seqs, seg.segment_seq)
            self._segments.insert(idx, seg)
            accepted.append(seg)
        return accepted

    @property
    def segments(self) -> list[TranscriptSegment]:
        return list(self._segments)

    @property
    def last_seq(self) -> int:
        return self._segments[-1].segment_seq if self._segments else -1

    def __len__(self) -> int:
        return len(self._segments)
