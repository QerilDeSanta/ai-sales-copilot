"""Sber SaluteSpeech ASR client (real Russian speech-to-text).

- same Sber developer account as GigaChat (SALUTE_SPEECH_PERS scope);
- OAuth: Basic base64(client_id:client_secret) + RqUID header -> Bearer token.
  Token is cached and refreshed 30 s before expiry;
- Recognition: raw PCM (int16 LE, 16 kHz, mono, no container) posted with
  Content-Type "audio/pcm;rate=16000";
- reuses the shared RateLimited exception and AdaptiveRPMLimiter from
  groq_client.py (acquire() before request, on_429(retry_after), on_success()).
"""

from __future__ import annotations

import base64
import ssl
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

import httpx
import numpy as np

from app.core.config import settings
from app.core.keys import salute_config, auth_credentials_b64
from app.stt.groq_client import (
    AdaptiveRPMLimiter,
    RateLimited,
    _parse_retry_after,
)

# refresh the token this long before it actually expires
_TOKEN_REFRESH_MARGIN_S = 30.0
# fallback validity when the API does not report an expiry
_TOKEN_DEFAULT_TTL_S = 600.0


def encode_pcm16k_int16(pcm: np.ndarray) -> bytes:
    """Any numeric PCM float/int array -> int16 little-endian bytes.

    Float input is assumed [-1..1]; int16 input passes through unchanged;
    other int dtypes are rescaled to their full int16 range.
    """
    x = np.asarray(pcm)
    if x.dtype == np.int16:
        return x.astype("<i2", copy=False).tobytes()
    if x.dtype.kind == "f":
        x = np.clip(x, -1.0, 1.0)
        x = np.round(x * float(np.iinfo(np.int16).max))
    else:
        x = x.astype(np.float64) / float(np.iinfo(x.dtype).max) * float(
            np.iinfo(np.int16).max
        )
        x = np.round(x)
    return x.astype("<i2").tobytes()


def _parse_expires_at(data: Dict[str, Any]) -> float:
    """SaluteSpeech reports 'expires_at' as an inline datetime string
    (e.g. '20260101T120000Z'); tolerate numeric seconds too."""
    val = data.get("expires_at")
    if val is None:
        return time.time() + _TOKEN_DEFAULT_TTL_S
    try:
        return time.time() + float(val)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.strptime(str(val), "%Y%m%dT%H%M%SZ")
        return dt.replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return time.time() + _TOKEN_DEFAULT_TTL_S


class SaluteAsrClient:
    """Async Sber SaluteSpeech transcriber, drop-in for STTScheduler."""

    def __init__(
        self,
        cfg: Dict[str, Any] | None = None,
        limiter: AdaptiveRPMLimiter | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._cfg = cfg or salute_config()
        self._limiter = limiter or AdaptiveRPMLimiter()
        self._client: httpx.AsyncClient | None = None
        self._transport = transport  # test hook (httpx.MockTransport)
        self._token: str = ""
        self._token_expires_at: float = 0.0
        self.last_429_count = 0

    # -- HTTP client --

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            if self._transport is not None:
                self._client = httpx.AsyncClient(
                    transport=self._transport,
                    timeout=httpx.Timeout(60.0),
                )
            else:
                proxy = settings.proxy_url or None
                self._client = httpx.AsyncClient(
                    proxy=proxy,
                    verify=self._verify(),
                    timeout=httpx.Timeout(60.0),
                )
        return self._client

    def _verify(self) -> Any:
        ca = self._cfg.get("ca_cert_path")
        if ca:
            return ssl.create_default_context(
                purpose=ssl.Purpose.SERVER_AUTH, cafile=str(ca)
            )
        return bool(self._cfg.get("verify_ssl", False))

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    # -- OAuth --

    async def _get_token(self) -> str:
        """Cached Bearer token, refreshed 30 s before expiry."""
        if self._token and time.time() < self._token_expires_at - _TOKEN_REFRESH_MARGIN_S:
            return self._token
        client_id: str = self._cfg.get("client_id", "")
        client_secret: str = self._cfg.get("client_secret", "")
        if not (client_id and client_secret):
            raise RuntimeError(
                "SaluteSpeech is not configured: set salute_speech client_id/client_secret"
            )
        basic = auth_credentials_b64(client_id, client_secret)
        resp = await self._get_client().post(
            self._cfg.get(
                "oauth_url", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
            ),
            headers={
                "Authorization": f"Basic {basic}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={"scope": self._cfg.get("scope", "SALUTE_SPEECH_PERS")},
        )
        resp.raise_for_status()
        data = resp.json()
        token = str(data.get("access_token", ""))
        if not token:
            raise RuntimeError(f"[salute] oauth response has no access_token: {data!r}")
        self._token = token
        self._token_expires_at = _parse_expires_at(data)
        print(f"[salute] oauth token obtained, expires_at={data.get('expires_at')!r}")
        return self._token

    # -- Recognition --

    async def transcribe_pcm16k(self, pcm16k: np.ndarray) -> str:
        """16 kHz mono PCM -> transcript text. Raises RateLimited on 429."""
        raw = encode_pcm16k_int16(pcm16k)
        token = await self._get_token()

        await self._limiter.acquire()
        client = self._get_client()
        resp = await client.post(
            self._cfg.get(
                "recognize_url",
                "https://smartspeech.sber.ru/rest/v1/speech:recognize",
            ),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "audio/pcm;rate=16000",
            },
            content=raw,
        )

        if resp.status_code == 429:
            self.last_429_count += 1
            retry_after = _parse_retry_after(resp)
            self._limiter.on_429(retry_after)
            print(f"[salute] 429 rate limited, retry_after={retry_after:.1f}s")
            raise RateLimited(retry_after)

        resp.raise_for_status()
        self._limiter.on_success()
        result = resp.json().get("result") or []
        text = " ".join(
            str(seg.get("transcript", "")) for seg in result
        ).strip()
        print(f"[salute] transcript: {text[:80]!r}")
        return text

    # scheduler-compatible alias: STTScheduler calls transcribe(pcm)
    async def transcribe(self, pcm16k: np.ndarray) -> str:
        return await self.transcribe_pcm16k(pcm16k)

