"""Provider protocols -- interfaces for STT and Hint providers."""

from __future__ import annotations

from typing import Protocol, AsyncIterator
from app.models.domain import TranscriptSegment, HintPayload, CompiledScript


class SttProvider(Protocol):
    """Streaming speech-to-text provider."""

    async def stream(self, call_id: str) -> AsyncIterator[list[TranscriptSegment]]:
        """Yield batches of transcript segments as they arrive."""
        ...


class HintProvider(Protocol):
    """LLM hint provider. Implementations must be safe for single-flight use."""

    async def generate(
        self,
        call_id: str,
        revision: int,
        transcript: list[TranscriptSegment],
        script: CompiledScript,
    ) -> HintPayload:
        """Generate a hint for the given revision. Called by SingleFlightHintWorker."""
        ...
