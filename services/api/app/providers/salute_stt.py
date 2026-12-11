"""SaluteStt -- cloud speech-to-text via Sber SaluteSpeech API.

Zero local model footprint: audio is captured with sounddevice (same channels
as WhisperStt -- mic -> agent, WASAPI loopback -> customer) and every
`chunk_seconds` the accumulated PCM is POSTed to
https://smartspeech.sberbank.ru/rest/v1/speech:recognize

OAuth reuses the same Sber developer account as GigaChat, but with the
SALUTE_SPEECH_PERS scope. Keys come from secrets/keys.json -> "salute_speech".

Implements the same protocol as MockStt / WhisperStt:
`async def stream(call_id)` yielding batches of TranscriptSegment.
"""

from __future__ import annotations

import asyncio
import base64
import time
import uuid
from typing import AsyncIterator, Optional

import numpy as np

from app.models.domain import TranscriptSegment, Speaker
from app.core.keys import salute_config
from app.providers.whisper_stt import _ChannelCapture, SAMPLE_RATE


class SaluteStt:
    """Cloud STT provider. Mic -> agent, system loopback -> customer."""

    RECOGNIZE_URL = "https://smartspeech.sber.ru/rest/v1/speech:recognize"
    OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"

    def __init__(self) -> None:
        cfg = salute_config()
        self._client_id = cfg["client_id"]
        self._client_secret = cfg["client_secret"]
        self._scope = cfg["scope"]
        self._language = cfg["language"]
        self._chunk_s = max(2.0, cfg["chunk_seconds"])
        self._silence_rms = cfg["silence_rms_threshold"]
        self._recognize_url = cfg["recognize_url"]
        self._oauth_url = cfg["oauth_url"]

        verify: object
        verify = cfg["ca_cert_path"] if cfg["ca_cert_path"] else cfg["verify_ssl"]
        self._verify = verify

        self._client = None  # httpx.AsyncClient, lazily created
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0

    # -- HTTP plumbing --

    def _get_client(self):
        import httpx

        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(verify=self._verify)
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
            self._oauth_url,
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
        # tokens live ~10 min; refresh a bit early
        self._token_expires_at = time.monotonic() + max(60, int(data.get("expires_at", 600)) - 30)
        return self._token

    # -- recognition --

    @staticmethod
    def _pcm_bytes(audio: np.ndarray) -> bytes:
        """float32 [-1..1] -> 16-bit little-endian PCM (SaluteSpeech native)."""
        pcm = np.clip(audio, -1.0, 1.0)
        return (pcm * 32767.0).astype("<i2").tobytes()

    async def _recognize(self, pcm: bytes) -> list[str]:
        token = await self._get_token()
        resp = await self._get_client().post(
            self._recognize_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": f"audio/pcm;rate={SAMPLE_RATE}",
                "Accept": "application/json",
                "X-Request-ID": str(uuid.uuid4()),
            },
            content=pcm,
        )
        resp.raise_for_status()
        data = resp.json()
        results = data.get("result") or []
        return [seg["transcript"].strip() for seg in results if seg.get("transcript", "").strip()]

    # -- provider protocol --

    async def stream(self, call_id: str) -> AsyncIterator[list[TranscriptSegment]]:
        try:
            import sounddevice  # noqa: F401  (presence check)
        except ImportError as exc:
            raise RuntimeError(
                "SaluteStt requires audio capture: pip install sounddevice numpy"
            ) from exc

        mic = _ChannelCapture("mic")
        mic.start()

        sys_cap: Optional[_ChannelCapture] = None
        try:
            sys_cap = _ChannelCapture("system", loopback=True)
            sys_cap.start()
            print(f"[salute] capturing: mic + system loopback ({sys_cap.label})")
        except Exception as exc:
            sys_cap = None
            print(f"[salute] system loopback unavailable ({exc}); mic only")

        seq = 0
        base = time.monotonic()
        min_samples = int(SAMPLE_RATE * 0.4)

        try:
            while True:
                await asyncio.sleep(self._chunk_s)

                channels = [(Speaker.AGENT, mic.drain())]
                if sys_cap is not None:
                    channels.append((Speaker.CUSTOMER, sys_cap.drain()))

                segments: list[TranscriptSegment] = []
                for speaker, audio in channels:
                    if audio.size < min_samples:
                        continue
                    if float(np.sqrt(np.mean(np.square(audio)))) < self._silence_rms:
                        continue  # silence -- do not spend API quota

                    try:
                        texts = await self._recognize(self._pcm_bytes(audio))
                    except Exception as exc:
                        print(f"[salute] recognition failed: {exc!r}; chunk dropped")
                        continue

                    now_ms = int((time.monotonic() - base) * 1000)
                    dur_ms = int(audio.size / SAMPLE_RATE * 1000)
                    for text in texts:
                        seq += 1
                        segments.append(TranscriptSegment(
                            segment_seq=seq,
                            speaker=speaker,
                            text=text,
                            start_ms=max(0, now_ms - dur_ms),
                            end_ms=now_ms,
                            confidence=0.9,
                        ))

                if segments:
                    yield segments
        finally:
            mic.stop()
            if sys_cap is not None:
                sys_cap.stop()
            await self.aclose()
