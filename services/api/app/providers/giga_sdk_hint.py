"""GigaChatSdkHintProvider -- official `gigachat` SDK, model GigaChat-2.

- personal freemium scope (GIGACHAT_API_PERS)
- ONE shared async client / OAuth session (module singleton)
- verify_ssl_certs=False is an EXPLICIT local-only option (keys.json);
  production must set ca_bundle path instead
- NO other models, NO parallel LLM calls (single-flight worker upstream)
- structured output: achat_parse(response_format=HintLLM) primary;
  Function Calling ONLY as an alternative format (flag)
- invalid JSON / timeout / wrong node id -> deterministic fallback from the
  prebuilt draft; a SECOND LLM call is never issued
"""

from __future__ import annotations

import asyncio
import base64
import threading
import uuid
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.keys import gigachat_config, gigachat_configured
from app.engines.labels import node_type_ru_upper
from app.models.domain import HintPayload, HintStatus, TranscriptSegment, CompiledScript
from app.providers.compact_context import (
    BULLETS_DEFAULT,
    EXACT_MAX_WORDS,
    HintLLM,
    CompactContextBuilder,
)

_GIGA: Any = None
_GIGA_LOCK = threading.Lock()
_GIGA_SIGNATURE: Optional[tuple] = None


def _credentials_b64(client_id: str, client_secret: str) -> str:
    """Sber cabinet gives ONE authorization key = base64(id:secret).
    If client_secret already IS that key (decodes to "<client_id>:..."),
    use it as-is; otherwise encode id:secret ourselves."""
    try:
        decoded = base64.b64decode(client_secret, validate=False).decode(
            "utf-8", "ignore"
        )
        if decoded.startswith(f"{client_id}:"):
            return client_secret  # already the authorization key
    except Exception:
        pass
    return base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()


def get_giga_client():
    """Singleton SDK client; OAuth token lifecycle handled by the SDK."""
    global _GIGA, _GIGA_SIGNATURE
    cfg = gigachat_config()
    signature = (
        cfg["client_id"],
        cfg["client_secret"],
        cfg["scope"],
        cfg["model"],
        cfg["verify_ssl"],
        cfg["ca_cert_path"],
        cfg["base_url"],
        cfg["auth_url"],
    )
    with _GIGA_LOCK:
        if _GIGA is not None and _GIGA_SIGNATURE == signature:
            return _GIGA
        from gigachat import GigaChat

        kwargs: Dict[str, Any] = {
            "credentials": _credentials_b64(cfg["client_id"], cfg["client_secret"]),
            "scope": cfg["scope"],
            "model": cfg["model"],
            "verify_ssl_certs": cfg["verify_ssl"],  # explicit local-only option
        }
        if cfg["ca_cert_path"]:
            # PRODUCTION path: CA bundle instead of disabling verification
            kwargs["ca_bundle_file"] = cfg["ca_cert_path"]
        if cfg["base_url"]:
            kwargs["base_url"] = cfg["base_url"]
        if cfg["auth_url"]:
            kwargs["auth_url"] = cfg["auth_url"]
        if settings.proxy_url:
            kwargs["proxy"] = settings.proxy_url
        _GIGA = GigaChat(**kwargs)
        _GIGA_SIGNATURE = signature
        print(
            f"[giga] SDK client ready: model={cfg['model']} scope={cfg['scope']} "
            f"verify_ssl={cfg['verify_ssl']} ca={'yes' if cfg['ca_cert_path'] else 'no'}"
        )
        if not cfg["verify_ssl"] and not cfg["ca_cert_path"]:
            print(
                "[giga] WARNING: TLS verification DISABLED (local-only option; "
                "set ca_cert_path in secrets/keys.json for production)"
            )
        return _GIGA


class GigaChatSdkHintProvider:
    def __init__(self, rag=None, client=None) -> None:
        self._rag = rag
        self._client_override = client  # tests inject a fake here
        self._fallback: Optional[HintPayload] = None
        self._context_builder: Optional[CompactContextBuilder] = None
        self._builder_script: str = ""  # script version the builder was built for
        self._last_call_count = 0
        self._current_node: Optional[str] = None

    # -- single-flight support: prebuilt deterministic draft as fallback --

    def set_fallback(self, draft: HintPayload) -> None:
        self._fallback = draft

    def set_current_node(self, node_id: Optional[str]) -> None:
        """Script position resolved by the deterministic navigator."""
        self._current_node = node_id

    @property
    def llm_calls(self) -> int:
        return self._last_call_count

    # -- provider protocol --

    async def generate(
        self,
        call_id: str,
        revision: int,
        transcript: List[TranscriptSegment],
        script: CompiledScript,
    ) -> HintPayload:
        self._last_call_count = 0
        try:
            return await self._generate(call_id, revision, transcript, script)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # invalid JSON, timeout, wrong id, transport error:
            # NO second LLM call -- deterministic fallback wins
            print(
                f"[giga-sdk] generation failed ({exc!r}); deterministic fallback, no retry"
            )
            return self._fallback_hint(revision, transcript, script)

    def _ensure_builder(self, script: CompiledScript) -> CompactContextBuilder:
        if self._context_builder is None or self._builder_script != script.version:
            self._context_builder = CompactContextBuilder(script)
            self._builder_script = script.version
        return self._context_builder

    async def _generate(
        self,
        call_id: str,
        revision: int,
        transcript: List[TranscriptSegment],
        script: CompiledScript,
    ) -> HintPayload:
        if not gigachat_configured():
            raise RuntimeError(
                "GigaChat is not configured (Credential Manager / keys.json)"
            )

        node_ids = list(script.nodes.keys())
        node = script.nodes.get(self._current_node or "")
        if node is None:
            node_idx = min(len(transcript) // 3, len(node_ids) - 1) if node_ids else 0
            node = script.nodes[node_ids[node_idx]] if node_ids else None

        rag = await self._rag_knowledge(node, transcript, script)

        builder = self._ensure_builder(script)
        ctx = builder.build(transcript, node.id if node else None, rag)
        self._last_call_count = 1

        payload: Dict[str, Any] = {
            "model": gigachat_config()["model"],
            "messages": [
                {"role": "system", "content": ctx.system},
                {"role": "user", "content": ctx.user},
            ],
            "temperature": 0.2,
            "max_tokens": ctx.max_tokens,
        }

        client = self._client_override or get_giga_client()

        if settings.gigachat_use_function_calling:
            # FC is ONLY the alternative format: same single call
            parsed = await self._via_function_calling(client, payload, ctx.allowed_ids)
        else:
            # primary: SDK structured output (Pydantic validated)
            _, parsed = await client.achat_parse(
                payload,
                response_format=HintLLM,
                strict=False,
            )

        hinted = self._validate(parsed, script, revision)
        if hinted is None:
            raise ValueError("LLM answer invalid after validation")
        return hinted

    async def _via_function_calling(
        self, client, payload: dict, allowed_ids: List[str]
    ) -> Any:
        """Alternative format: FC-based extraction (still ONE call)."""
        schema = {
            "type": "object",
            "properties": {
                "exact_phrase": {"type": "string"},
                "bullets": {"type": "array", "items": {"type": "string"}},
                "script_node_id": {"type": "string", "enum": allowed_ids},
                "confidence": {"type": "number"},
            },
            "required": ["exact_phrase", "script_node_id"],
        }
        from gigachat.models import Function, FunctionParameters

        fc_payload = {
            **payload,
            "functions": [
                Function(
                    name="emit_hint",
                    description="Выдать подсказку менеджеру в строгом формате",
                    parameters=FunctionParameters.model_validate(schema),
                )
            ],
            "function_call": "auto",
        }
        completion = await client.achat(fc_payload)
        msg = completion.choices[0].message
        if getattr(msg, "function_call", None):
            args = msg.function_call.arguments
            data = args if isinstance(args, dict) else __import__("json").loads(args)
            return HintLLM.model_validate(data)
        content = msg.content or ""
        return HintLLM.model_validate_json(content)

    async def _rag_knowledge(self, node, transcript, script) -> List[Dict[str, Any]]:
        if self._rag is None or node is None or not node.knowledge_categories:
            return []
        query = " ".join(s.text for s in transcript[-4:]) if transcript else node.body
        try:
            return await self._rag.retrieve(
                query, node.knowledge_categories, script.version
            )
        except Exception as exc:
            print(f"[giga-sdk] rag lookup failed: {exc!r}")
            return []

    # -- validation (strict; on failure NO second LLM call) --

    def _validate(
        self, parsed: Any, script: CompiledScript, revision: int
    ) -> Optional[HintPayload]:
        data = parsed if isinstance(parsed, HintLLM) else HintLLM.model_validate(parsed)
        node_id = data.script_node_id
        if node_id not in script.nodes:
            return None  # wrong id -> caller falls back deterministically

        # enforce output budgets
        exact = " ".join(data.exact_phrase.split())
        words = exact.split()
        if len(words) > EXACT_MAX_WORDS:
            exact = " ".join(words[:EXACT_MAX_WORDS])

        bullets = [
            b.strip() for b in (data.bullets or [])[:BULLETS_DEFAULT] if b.strip()
        ]

        body = f"Следующий шаг: {exact}"
        if bullets:
            body += "\n" + "\n".join(f"- {b}" for b in bullets)

        node = script.nodes.get(node_id)
        return HintPayload(
            hint_id=str(uuid.uuid4()),
            revision=revision,
            status=HintStatus.FINAL,
            title=(
                f"[{node_type_ru_upper(node.type)}] {node.title}"
                if node
                else "Подсказка"
            ),
            body=body,
            script_node_id=node_id,
            confidence=float(min(1.0, max(0.0, data.confidence))),
        )

    def _fallback_hint(
        self, revision: int, transcript, script: CompiledScript
    ) -> HintPayload:
        """Deterministic fallback from the worker's prebuilt draft (no LLM)."""
        if self._fallback is not None:
            d = self._fallback
            return d.model_copy(
                update={
                    "hint_id": str(uuid.uuid4()),
                    "revision": revision,
                    "status": HintStatus.FINAL,
                }
            )
        internal = getattr(self, "_mock_fallback", None)
        if internal is not None:
            hints = internal(revision, transcript, script)
            if hints:
                return hints
        node_ids = list(script.nodes.keys())
        idx = min(len(transcript) // 3, len(node_ids) - 1) if node_ids else 0
        node = script.nodes[node_ids[idx]] if node_ids else None
        return HintPayload(
            hint_id=str(uuid.uuid4()),
            revision=revision,
            status=HintStatus.FINAL,
            title=(
                f"[{node_type_ru_upper(node.type)}] {node.title}"
                if node
                else "Подсказка"
            ),
            body=f"Следующий шаг: {node.body}" if node else "Продолжайте по скрипту",
            script_node_id=node.id if node else None,
            confidence=0.5,
        )
