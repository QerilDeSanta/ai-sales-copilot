"""Unit tests for the Sber SaluteSpeech ASR client (NO network).

httpx.MockTransport simulates OAuth + recognize endpoints:
- token fetch, caching and refresh before expiry;
- 200 response decode (transcript joining, PCM int16 LE encoding);
- 429 -> RateLimited with parsed Retry-After;
- provider wiring via settings.stt_engine.
"""

from __future__ import annotations

import time

import httpx
import numpy as np
import pytest

from app.core.config import settings
from app.stt.groq_client import AdaptiveRPMLimiter, RateLimited
from app.stt.salute_asr import SaluteAsrClient, encode_pcm16k_int16

DUMMY_CFG = {
    "client_id": "dummy-id",
    "client_secret": "dummy-secret",
    "scope": "SALUTE_SPEECH_PERS",
    "oauth_url": "https://oauth.test/api/v2/oauth",
    "recognize_url": "https://asr.test/rest/v1/speech:recognize",
    "verify_ssl": False,
    "ca_cert_path": None,
}


def make_client(handler_calls: list[httpx.Request], state: dict) -> SaluteAsrClient:
    """SaluteAsrClient over a MockTransport; records every request."""

    async def handler(request: httpx.Request) -> httpx.Response:
        handler_calls.append(request)
        path = request.url.path
        if path.endswith("/oauth"):
            state["oauth"] += 1
            return httpx.Response(
                200,
                json={"access_token": f"tok-{state['oauth']}", "expires_at": "20990101T000000Z"},
            )
        if path.endswith("speech:recognize"):
            state["recognize"] += 1
            if state.get("fail_429"):
                return httpx.Response(429, headers={"Retry-After": "7"})
            return httpx.Response(
                200,
                json={"result": [{"transcript": "привет"}, {"transcript": "как дела"}]},
            )
        return httpx.Response(404)

    return SaluteAsrClient(
        cfg=dict(DUMMY_CFG),
        limiter=AdaptiveRPMLimiter(initial_rpm=1000),
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.asyncio
async def test_token_fetched_once_and_cached():
    calls: list[httpx.Request] = []
    state = {"oauth": 0, "recognize": 0}
    client = make_client(calls, state)

    text1 = await client.transcribe_pcm16k(np.zeros(160, dtype=np.float32))
    text2 = await client.transcribe_pcm16k(np.zeros(160, dtype=np.float32))

    assert state["oauth"] == 1, "second call must reuse the cached token"
    assert state["recognize"] == 2
    assert text1 == text2 == "привет как дела"


@pytest.mark.asyncio
async def test_oauth_request_shape():
    calls: list[httpx.Request] = []
    state = {"oauth": 0, "recognize": 0}
    client = make_client(calls, state)
    await client.transcribe_pcm16k(np.zeros(16, dtype=np.float32))

    oauth = calls[0]
    assert oauth.url == DUMMY_CFG["oauth_url"]
    auth = oauth.headers["Authorization"]
    assert auth.startswith("Basic ")
    import base64

    assert base64.b64decode(auth.split(" ", 1)[1]) == b"dummy-id:dummy-secret"
    assert oauth.headers["RqUID"]  # uuid4-ish
    assert "scope=SALUTE_SPEECH_PERS" in oauth.read().decode()

    req_call = calls[1]
    assert req_call.url == DUMMY_CFG["recognize_url"]
    assert req_call.headers["Authorization"] == f"Bearer {client._token}"
    assert req_call.headers["Content-Type"] == "audio/pcm;rate=16000"


@pytest.mark.asyncio
async def test_200_decode_and_pcm_encoding():
    calls: list[httpx.Request] = []
    state = {"oauth": 0, "recognize": 0}
    client = make_client(calls, state)

    text = await client.transcribe_pcm16k(np.array([0.0, 1.0, -1.0, 0.5], dtype=np.float32))

    assert text == "привет как дела"
    body = calls[1].read()
    samples = np.frombuffer(body, dtype="<i2")
    # 0.5 * 32767 -> round-half-even -> 16384
    assert np.array_equal(samples, np.array([0, 32767, -32767, 16384], dtype=np.int16))


def test_encode_passthrough_int16_little_endian():
    pcm = np.array([1, 2, -3], dtype=np.int16)
    raw = encode_pcm16k_int16(pcm)
    assert raw == b"\x01\x00\x02\x00\xfd\xff"


@pytest.mark.asyncio
async def test_token_refresh_before_expiry():
    calls: list[httpx.Request] = []
    state = {"oauth": 0, "recognize": 0}
    client = make_client(calls, state)

    await client.transcribe_pcm16k(np.zeros(16, dtype=np.float32))
    # expire within the refresh margin -> next call must re-authenticate
    client._token_expires_at = time.time() + 10.0
    await client.transcribe_pcm16k(np.zeros(16, dtype=np.float32))

    assert state["oauth"] == 2
    assert client._token == "tok-2"


@pytest.mark.asyncio
async def test_429_raises_rate_limited_with_retry_after():
    calls: list[httpx.Request] = []
    state = {"oauth": 0, "recognize": 0, "fail_429": True}
    client = make_client(calls, state)

    with pytest.raises(RateLimited) as exc_info:
        await client.transcribe_pcm16k(np.zeros(16, dtype=np.float32))

    assert exc_info.value.retry_after == 7.0
    assert client.last_429_count == 1
    assert [r.url.path for r in calls] == ["/api/v2/oauth", "/rest/v1/speech:recognize"]


def test_provider_wiring_selection(monkeypatch):
    from app.providers.groq_stt import GroqSttProvider
    from app.stt.groq_client import AsyncGroqTranscriber
    from app.stt.salute_asr import SaluteAsrClient

    monkeypatch.setattr(settings, "stt_engine", "groq")
    provider = GroqSttProvider()
    assert isinstance(provider._transcriber, AsyncGroqTranscriber)

    monkeypatch.setattr(settings, "stt_engine", "salute")
    provider = GroqSttProvider()
    assert isinstance(provider._transcriber, SaluteAsrClient)
