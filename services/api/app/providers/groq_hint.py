"""GroqHintProvider -- Llama 3.3 70B via Groq's OpenAI-compatible API.

API key lives in Windows Credential Manager (keyring) via core.keys.
Proxy support comes from settings.proxy_url.
"""

from __future__ import annotations

from app.core.config import settings
from app.core.keys import groq_api_key
from app.providers.giga_hint import GigaHintProvider

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_MODEL = "llama-3.3-70b-versatile"


class GroqHintProvider(GigaHintProvider):
    """Reuses the Giga pipeline (prompts, JSON parsing, fallback), swaps transport:
    static Bearer key instead of OAuth."""

    def __init__(self, rag=None) -> None:
        super().__init__(rag=rag)
        self._api_key = groq_api_key()
        self._base_url = GROQ_BASE_URL
        self._model = GROQ_MODEL
        # groq.com is a public CA endpoint -- never inherit Sber's local
        # verify_ssl=False from the gigachat config section
        self._verify = True

    async def _get_token(self) -> str:
        if not self._api_key:
            raise RuntimeError(
                "Groq is not configured: save the API key in Settings (Credential Manager)"
            )
        return self._api_key

    def _get_client(self):
        proxy = getattr(settings, "proxy_url", "") or None
        if self._client is None or self._client.is_closed:
            import httpx

            self._client = httpx.AsyncClient(
                verify=self._verify,
                timeout=httpx.Timeout(self._timeout),
                proxy=proxy,
            )
        return self._client
