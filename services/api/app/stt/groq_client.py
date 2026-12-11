"""Async Groq Whisper client (whisper-large-v3-turbo, FLAC uploads).

- HTTP proxy from settings.proxy_url
- shared adaptive RPM limiter (throttles on 429 + Retry-After)
- RateLimited exception carries retry_after so the scheduler backs off
  WITHOUT hammering (no retry storm).
"""

from __future__ import annotations

import asyncio
import time

import httpx
import numpy as np

from app.core.config import settings
from app.core.keys import groq_api_key
from app.stt.flac import encode_flac16k_mono

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


class RateLimited(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__(f"rate limited, retry after {retry_after:.1f}s")
        self.retry_after = retry_after


class AdaptiveRPMLimiter:
    """Token bucket whose rate adapts: 429 halves it (floor min), success
    recovers slowly. Honors Retry-After as a hard cooldown."""

    def __init__(self, initial_rpm: int | None = None) -> None:
        s = settings
        self.rpm = float(initial_rpm or s.stt_rpm_initial)
        self._min = float(s.stt_rpm_min)
        self._max = float(s.stt_rpm_max)
        self._cooldown_until = 0.0
        self._tokens = float(self.rpm)
        self._last = time.monotonic()

    def _refill(self) -> None:
        now = time.monotonic()
        self._tokens = min(self.rpm, self._tokens + (now - self._last) * (self.rpm / 60.0))
        self._last = now

    def on_429(self, retry_after: float) -> None:
        self.rpm = max(self._min, self.rpm * 0.5)
        self._cooldown_until = time.monotonic() + retry_after
        self._tokens = 0.0

    def on_success(self) -> None:
        self.rpm = min(self._max, self.rpm * 1.05)

    async def acquire(self) -> None:
        while True:
            self._refill()
            now = time.monotonic()
            if now < self._cooldown_until:
                await asyncio.sleep(self._cooldown_until - now)
                continue
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return
            # wait for one token at current rate
            need = (1.0 - self._tokens) / max(self.rpm, 0.1) * 60.0
            await asyncio.sleep(min(need, 2.0))


class AsyncGroqTranscriber:
    def __init__(self, limiter: AdaptiveRPMLimiter | None = None) -> None:
        self._limiter = limiter or AdaptiveRPMLimiter()
        self._client: httpx.AsyncClient | None = None
        self._api_key = groq_api_key()
        self.last_429_count = 0

    @property
    def rpm(self) -> float:
        return self._limiter.rpm

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            proxy = settings.proxy_url or None
            self._client = httpx.AsyncClient(proxy=proxy, timeout=httpx.Timeout(60.0))
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def transcribe(self, pcm16k: np.ndarray) -> str:
        """pcm 16k mono -> transcript text. Raises RateLimited on 429."""
        if not self._api_key:
            raise RuntimeError("Groq is not configured: save groq:api_key in Credential Manager")

        flac = encode_flac16k_mono(pcm16k)
        await self._limiter.acquire()

        files = {"file": ("audio.flac", flac, "audio/flac")}
        data = {
            "model": settings.stt_groq_model,
            "language": "ru",
            "response_format": "json",
            "temperature": "0",
        }
        resp = await self._get_client().post(
            GROQ_STT_URL,
            headers={"Authorization": f"Bearer {self._api_key}"},
            files=files,
            data=data,
        )

        if resp.status_code == 429:
            self.last_429_count += 1
            retry_after = _parse_retry_after(resp)
            self._limiter.on_429(retry_after)
            raise RateLimited(retry_after)

        resp.raise_for_status()
        self._limiter.on_success()
        return str(resp.json().get("text", "")).strip()


def _parse_retry_after(resp: httpx.Response) -> float:
    val = resp.headers.get("Retry-After")
    if not val:
        return 2.0
    try:
        return max(0.5, min(float(val), 30.0))
    except ValueError:
        return 2.0
