"""GigaHintProvider -- real LLM hints via GigaChat API (Sber), model giga-chat-2.

Flow:
1. OAuth: POST {auth_url} with Basic(client_id:client_secret) -> access token
   (cached until ~60s before expiry).
2. Chat: POST {base_url}/chat/completions with a compact copilot prompt built
   from the compiled script + recent transcript.
3. Response parsed as JSON -> HintPayload. On any failure a deterministic
   fallback hint is produced so the UI never hangs without an update.

Implements the same protocol as MockHintProvider.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
import uuid
from typing import Any

import httpx

from app.models.domain import (
    HintPayload,
    HintStatus,
    TranscriptSegment,
    CompiledScript,
)
from app.core.keys import gigachat_config, gigachat_configured
from app.engines.labels import node_type_ru_upper, speaker_ru


class GigaHintProvider:
    def __init__(self, rag=None) -> None:
        cfg = gigachat_config()
        self._client_id = cfg["client_id"]
        self._client_secret = cfg["client_secret"]
        self._scope = cfg["scope"]
        self._model = cfg["model"]
        self._auth_url = cfg["auth_url"]
        self._base_url = cfg["base_url"].rstrip("/")
        self._timeout = cfg["timeout_seconds"]
        self._max_segments = cfg["max_transcript_segments"]

        verify: Any
        if cfg["ca_cert_path"]:
            verify = cfg["ca_cert_path"]
        else:
            verify = cfg["verify_ssl"]
        self._verify = verify

        # TLS handshake can be slow on the Sber gateway -- a shared client keeps
        # connections alive across hint generations.
        self._client: httpx.AsyncClient | None = None

        self._token: str | None = None
        self._token_expires_at: float = 0.0
        self._rag = rag

    async def _rag_knowledge(
        self, node, transcript: list[TranscriptSegment], script
    ) -> list[dict]:
        """RAG knowledge for the chosen node; skipped when categories empty."""
        if self._rag is None or not node.knowledge_categories:
            return []
        query = " ".join(s.text for s in transcript[-4:]) if transcript else node.body
        try:
            return await self._rag.retrieve(
                query, node.knowledge_categories, script.version
            )
        except Exception as exc:
            print(f"[rag] giga hint knowledge lookup failed: {exc!r}")
            return []

    # -- HTTP plumbing --

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            proxy = getattr(settings, "proxy_url", "") or None
            self._client = httpx.AsyncClient(
                verify=self._verify,
                timeout=httpx.Timeout(self._timeout),
                proxy=proxy,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def _get_token(self) -> str:
        if self._token and time.monotonic() < self._token_expires_at:
            return self._token

        basic = base64.b64encode(
            f"{self._client_id}:{self._client_secret}".encode()
        ).decode()
        resp = await self._get_client().post(
            self._auth_url,
            headers={
                "Authorization": f"Basic {basic}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={"scope": self._scope},
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        # refresh 60s early
        self._token_expires_at = time.monotonic() + max(
            60, int(data.get("expires_at", 3600))
        )
        return self._token

    # -- sysprompt --

    @staticmethod
    def _system_prompt() -> str:
        return (
            "Ты -- AI-копилот для менеджера по продажам во время живого звонка. "
            "Тебе дают скрипт продажи (узлы с правилами переходов) и последние "
            "реплики разговора ( кто говорил: manager | customer ).\n"
            "Твоя задача -- подсказать менеджеру СЛЕДУЮЩИЙ короткий шаг.\n"
            "Ответь СТРОГО одним JSON-объектом без пояснений и без markdown:\n"
            '{"title": "краткий заголовок <= 6 слов", '
            '"body": "что сказать/спросить менеджеру, 1-3 предложения", '
            '"script_node_id": "id подходящего узла скрипта или null", '
            '"confidence": число от 0 до 1}'
        )

    @staticmethod
    def _script_digest(script: CompiledScript) -> str:
        lines = [f"Скрипт: {script.name} (вход: {script.entry_node})"]
        for node in script.nodes.values():
            lines.append(
                f"- id={node.id} [{node.type.value}] {node.title}: {node.body}"
                + (
                    f" (переходы: {', '.join(node.outgoing_edges)})"
                    if node.outgoing_edges
                    else ""
                )
            )
        return "\n".join(lines)

    @staticmethod
    def _transcript_digest(transcript: list[TranscriptSegment], limit: int) -> str:
        recent = transcript[-limit:] if len(transcript) > limit else transcript
        return "\n".join(f"{s.speaker.value}: {s.text}" for s in recent)

    # -- provider protocol --

    async def generate(
        self,
        call_id: str,
        revision: int,
        transcript: list[TranscriptSegment],
        script: CompiledScript,
    ) -> HintPayload:
        try:
            return await self._generate(call_id, revision, transcript, script)
        except Exception as exc:
            print(f"[giga] generation failed: {exc!r}; using fallback hint")
            return await asyncio.to_thread(
                self._fallback, revision, transcript, script, str(exc)
            )

    async def _generate(
        self,
        call_id: str,
        revision: int,
        transcript: list[TranscriptSegment],
        script: CompiledScript,
    ) -> HintPayload:
        if not gigachat_configured():
            raise RuntimeError(
                "GigaChat is not configured: fill client_id/client_secret in secrets/keys.json"
            )

        token = await self._get_token()

        # Node selection mirrors the script engine's intent: keep it simple and
        # deterministic so RAG categories are known BEFORE retrieving knowledge.
        node_ids = list(script.nodes.keys())
        node_idx = min(len(transcript) // 3, len(node_ids) - 1) if node_ids else 0
        node = script.nodes[node_ids[node_idx]] if node_ids else None

        knowledge = await self._rag_knowledge(node, transcript, script)

        user_content = (
            f"## Скрипт продажи\n{self._script_digest(script)}\n\n"
            f"## База знаний (RAG, максимум {len(knowledge)} фрагментов)\n"
            + (
                self._knowledge_digest(knowledge)
                if knowledge
                else "(для этого узла RAG не используется)"
            )
            + "\n\n## Последние реплики звонка\n"
            + (
                self._transcript_digest(transcript, self._max_segments)
                or "(пока тишина)"
            )
        )

        resp = await self._get_client().post(
            f"{self._base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": self._system_prompt()},
                    {"role": "user", "content": user_content},
                ],
                "temperature": 0.3,
                "max_tokens": 300,
                "stream": False,
            },
        )
        resp.raise_for_status()
        content: str = resp.json()["choices"][0]["message"]["content"]

        parsed = self._parse_json(content)
        node_id = parsed.get("script_node_id")
        if node_id not in script.nodes:
            node_id = None

        return HintPayload(
            hint_id=str(uuid.uuid4()),
            revision=revision,
            status=HintStatus.FINAL,
            title=str(parsed.get("title") or "Подсказка"),
            body=str(parsed.get("body") or content[:400]),
            script_node_id=node_id,
            confidence=float(parsed.get("confidence") or 0.75),
        )

    @staticmethod
    def _knowledge_digest(chunks: list[dict]) -> str:
        lines = [
            f"[{c['source']} | score={round(c['score'], 2)}] {c['text']}"
            for c in chunks
        ]
        return "\n".join(lines)

    # -- helpers --

    @staticmethod
    def _parse_json(content: str) -> dict:
        """Extract the first JSON object from a possibly chatty LLM answer."""
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.M)
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        match = re.search(r"\{.*\}", text, flags=re.S)
        if match:
            try:
                obj = json.loads(match.group(0))
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
        return {"body": content.strip()[:400]}

    @staticmethod
    def _fallback(
        revision: int,
        transcript: list[TranscriptSegment],
        script: CompiledScript,
        error: str,
    ) -> HintPayload:
        """Deterministic hint when the LLM is unreachable -- mirrors MockHint."""
        node_ids = list(script.nodes.keys())
        idx = min(len(transcript) // 3, len(node_ids) - 1) if node_ids else 0
        node = script.nodes[node_ids[idx]] if node_ids else None

        recent = transcript[-3:] if len(transcript) >= 3 else transcript
        context = " | ".join(f"{speaker_ru(s.speaker)}: {s.text[:60]}" for s in recent)

        title = (
            f"[{node_type_ru_upper(node.type)}] {node.title}"
            if node
            else "Скрипт недоступен"
        )
        body = (
            f"(GigaChat недоступен: {error})\n"
            f"Контекст: {context}\n"
            f"Следующий шаг: {node.body}"
            if node
            else f"(GigaChat недоступен: {error})"
        )
        return HintPayload(
            hint_id=str(uuid.uuid4()),
            revision=revision,
            status=HintStatus.FINAL,
            title=title,
            body=body,
            script_node_id=node.id if node else None,
            confidence=0.5,
        )
