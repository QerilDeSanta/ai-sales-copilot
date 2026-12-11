"""MockHintProvider -- deterministic mock hint provider with simulated latency."""

from __future__ import annotations

import asyncio
import uuid
from typing import Optional

from app.models.domain import HintPayload, HintStatus, TranscriptSegment, CompiledScript
from app.core.config import settings
from app.engines.labels import node_type_ru_upper, speaker_ru


class MockHintProvider:
    """Generates hints from the current script node and recent transcript.

    Simulates provider latency so queue/provider/render breakdown is visible.
    Optionally enriches the hint with RAG knowledge chunks (categories-aware).
    """

    def __init__(self, rag=None) -> None:
        self._delay_ms = settings.mock_hint_delay_ms
        self._rag = rag

    async def _rag_knowledge(
        self, node, transcript: list[TranscriptSegment], script
    ) -> list[dict]:
        if self._rag is None or not node.knowledge_categories:
            return []  # empty knowledge_categories -> skip RAG entirely
        query = " ".join(s.text for s in transcript[-4:]) if transcript else node.body
        try:
            return await self._rag.retrieve(
                query, node.knowledge_categories, script.version
            )
        except Exception as exc:
            print(f"[rag] mock hint knowledge lookup failed: {exc!r}")
            return []

    def _fmt(self, chunks: list[dict]) -> str:
        lines = []
        for c in chunks:
            text = c["text"].replace("\n", " ")
            snippet = text[:180] + ("…" if len(text) > 180 else "")
            lines.append(f"- [{c['source']}|{round(c['score'], 2)}] {snippet}")
        return "\n".join(lines)

    async def generate(
        self,
        call_id: str,
        revision: int,
        transcript: list[TranscriptSegment],
        script: CompiledScript,
    ) -> HintPayload:
        # Simulate LLM call latency
        await asyncio.sleep(self._delay_ms / 1000.0)

        # Pick node based on transcript length (simple deterministic logic)
        node_ids = list(script.nodes.keys())
        node_idx = min(len(transcript) // 3, len(node_ids) - 1)
        node = script.nodes[node_ids[node_idx]]

        # Build hint body from recent transcript
        recent = transcript[-3:] if len(transcript) >= 3 else transcript
        context = " | ".join(f"{speaker_ru(s.speaker)}: {s.text[:60]}" for s in recent)

        title = f"[{node_type_ru_upper(node.type)}] {node.title}"
        body = (
            f"Сценарий: {script.name} (этап: {node.title})\n"
            f"Контекст: {context}\n"
            f"Следующий шаг: {node.body}"
        )

        knowledge = await self._rag_knowledge(node, transcript, script)
        if knowledge:
            body += "\nЗнания (RAG):\n" + self._fmt(knowledge)

        return HintPayload(
            hint_id=str(uuid.uuid4()),
            revision=revision,
            status=HintStatus.FINAL,
            title=title,
            body=body,
            script_node_id=node.id,
            confidence=0.85,
        )
