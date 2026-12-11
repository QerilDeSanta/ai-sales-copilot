"""CompactContextBuilder: minimal, token-frugal LLM context.

- 3-4 latest transcript REPLIks only (dialog history lives in the UI, not here)
- the CURRENT script node + PRECOMPILED allowed node ids (enum)
- <= 3 RAG chunks, each clamped to 500-600 chars
- short system prompt; two bullets default; exact phrase <= 25 words
- output budget ~150-170 tokens (max_tokens=170)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.domain import CompiledScript, TranscriptSegment

MAX_TRANSCRIPT_LINES = 4  # latest 3-4 repliks
MAX_RAG_CHUNKS = 3
RAG_CHUNK_CHARS = (500, 600)  # clamp window
MAX_TOKENS = 170
BULLETS_DEFAULT = 2
EXACT_MAX_WORDS = 25

SYSTEM_PROMPT = (
    "Ты молчаливый копилот звонка по продажам. Отвечай СТРОГО валидным JSON-объектом "
    "без markdown и пояснений. Поля: "
    '{"exact_phrase": "одна фраза <= 25 слов, которую СЕЙЧАС скажет МЕНЕДЖЕР", '
    '"bullets": [2 коротких пункта-подсказки менеджеру], '
    '"script_node_id": id ТОЛЬКО из карты скрипта, '
    '"confidence": 0..1}. '
    "exact_phrase всегда от лица менеджера: вопрос клиенту или следующий шаг. "
    "НИКОГДА не пересказывай и не цитируй слова клиента и не говори от его лица. "
    "Узел возражения выбирай ТОЛЬКО если клиент действительно возразил "
    "(дорого, не сейчас, решает руководство, и так работает); иначе веди по этапам "
    "скрипта вперёд. Не выдумывай названия компаний и имена: если их нет в "
    "репликах, используй плейсхолдеры [имя], [компания]. "
    "Язык ответа: русский."
)


class HintLLM(BaseModel):
    """LLM response contract (structured)."""

    exact_phrase: str = Field(..., description="фраза менеджеру, <= 25 слов")
    bullets: List[str] = Field(default_factory=list, max_items=2)
    script_node_id: str
    confidence: float = Field(..., ge=0.0, le=1.0)


class CompactContext:
    """Result bundle handed to the LLM client."""

    __slots__ = ("system", "user", "allowed_ids", "max_tokens", "bullets_default")

    def __init__(
        self,
        system: str,
        user: str,
        allowed_ids: List[str],
        max_tokens: int,
        bullets_default: int,
    ) -> None:
        self.system = system
        self.user = user
        self.allowed_ids = allowed_ids
        self.max_tokens = max_tokens
        self.bullets_default = bullets_default

    def response_schema(self) -> Dict[str, Any]:
        """JSON Schema with enum for script_node_id (strict mode)."""
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "sales_hint",
                "strict": True,  # noqa: inferred by the API
                "schema": {
                    "type": "object",
                    "properties": {
                        "exact_phrase": {"type": "string"},
                        "bullets": {"type": "array", "items": {"type": "string"}},
                        "script_node_id": {
                            "type": "string",
                            "enum": self.allowed_ids,
                        },
                        "confidence": {"type": "number"},
                    },
                    "required": [
                        "exact_phrase",
                        "bullets",
                        "script_node_id",
                        "confidence",
                    ],
                    "additionalProperties": False,
                },
            },
        }


class CompactContextBuilder:
    def __init__(self, script: CompiledScript) -> None:
        self._script = script
        # PRECOMPILED allowed node ids (never recomputed per call)
        self.allowed_ids: List[str] = list(script.nodes.keys())
        # Compact map "id — type: title" so the model can pick a MEANINGFUL node
        # instead of guessing among bare ids. ~20 short lines, cheap in tokens.
        self.node_map: str = "\n".join(
            f"{n.id} — {n.type.value}: {n.title}" for n in script.nodes.values()
        )

    def build(
        self,
        transcript: List[TranscriptSegment],
        current_node_id: Optional[str],
        rag_chunks: Optional[List[Dict[str, Any]]] = None,
    ) -> CompactContext:
        lines = [
            f"{s.speaker.value}: {s.text.strip()}"
            for s in transcript[-MAX_TRANSCRIPT_LINES:]
        ]
        node = self._script.nodes.get(current_node_id or "", None)
        if node is None:
            node = next(iter(self._script.nodes.values()))

        user_parts = [
            "## Последние реплики",
            "\n".join(lines) or "(тишина)",
            "",
            "## Текущий узел скрипта",
            f"{node.id} — {node.title}: {node.body}",
            "",
            "## Карта скрипта (выбери узел, соответствующий разговору)",
            self.node_map,
        ]

        chunks = (rag_chunks or [])[:MAX_RAG_CHUNKS]
        if chunks:
            clamped = [_clamp_chunk(c) for c in chunks]
            user_parts.append("")
            user_parts.append("## База знаний (краткие фрагменты)")
            user_parts.extend(clamped)

        return CompactContext(
            system=SYSTEM_PROMPT,
            user="\n".join(user_parts),
            allowed_ids=self.allowed_ids,
            max_tokens=MAX_TOKENS,
            bullets_default=BULLETS_DEFAULT,
        )


def _clamp_chunk(chunk: Dict[str, Any]) -> str:
    text = str(chunk.get("text", "")).replace("\n", " ")
    lo, hi = RAG_CHUNK_CHARS
    if len(text) > hi:
        text = text[: hi - 1] + "…"
    elif len(text) < lo and len(text) < len(str(chunk.get("text", ""))):
        text = text  # never pad with filler
    src = chunk.get("source", "?")
    score = chunk.get("score", 0)
    return f"- [{src}|{round(float(score), 2)}] {text}"
