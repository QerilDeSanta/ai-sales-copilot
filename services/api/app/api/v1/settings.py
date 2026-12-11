"""Settings + secrets endpoints.

Non-secret settings are persisted into secrets/settings.json.
Secrets go to Windows Credential Manager (keyring) -- values are never
returned back to the client, only "set" flags.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import settings
from app.core import keyring_store

router = APIRouter()

_SETTINGS_FILE = Path(__file__).resolve().parents[3] / "secrets" / "settings.json"

_ALLOWED_PROVIDERS = {"mock", "giga", "groq"}
_ALLOWED_STT_PROVIDERS = {"mock", "whisper", "salute", "groq"}
_ALLOWED_STT_ENGINES = {"groq", "salute", "local"}


class SettingsPatch(BaseModel):
    hint_provider: Optional[str] = None
    stt_provider: Optional[str] = None
    stt_engine: Optional[str] = None
    proxy_url: Optional[str] = None
    audio_input_device_id: Optional[str] = None
    audio_loopback_device_id: Optional[str] = None


class SecretPut(BaseModel):
    key: str  # "groq:api_key" | "gigachat:client_id" | "gigachat:client_secret"
    value: str


def _load_persisted() -> dict:
    if _SETTINGS_FILE.exists():
        try:
            return json.loads(_SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _persist(patch: dict) -> None:
    data = _load_persisted()
    data.update(patch)
    try:
        _SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _SETTINGS_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError as exc:
        print(f"[settings] persist failed: {exc!r}")


def apply_persisted() -> None:
    """At startup: re-apply saved settings over defaults."""
    saved = _load_persisted()
    if saved.get("hint_provider") in _ALLOWED_PROVIDERS:
        settings.hint_provider = saved["hint_provider"]
    if saved.get("stt_provider") in _ALLOWED_STT_PROVIDERS:
        settings.stt_provider = saved["stt_provider"]
    if saved.get("stt_engine") in _ALLOWED_STT_ENGINES:
        settings.stt_engine = saved["stt_engine"]
    if saved.get("proxy_url") is not None:
        settings.proxy_url = saved["proxy_url"]
    # Device choice MUST survive a restart: without it the app silently falls
    # back to the system default and captures the wrong sound on a real call.
    if saved.get("audio_input_device_id") is not None:
        settings.audio_input_device_id = saved["audio_input_device_id"]
    if saved.get("audio_loopback_device_id") is not None:
        settings.audio_loopback_device_id = saved["audio_loopback_device_id"]


@router.get("/settings")
async def get_settings() -> dict:
    return {
        "hint_provider": settings.hint_provider,
        "stt_provider": settings.stt_provider,
        "stt_engine": settings.stt_engine,
        "available_stt_providers": sorted(_ALLOWED_STT_PROVIDERS),
        "available_stt_engines": sorted(_ALLOWED_STT_ENGINES),
        "proxy_url": settings.proxy_url,
        "audio_input_device_id": settings.audio_input_device_id,
        "audio_loopback_device_id": settings.audio_loopback_device_id,
        "keyring_available": keyring_store.is_available(),
        "secrets_set": {
            "groq_api_key": bool(keyring_store.get_secret("groq:api_key")),
            "gigachat_client_id": bool(keyring_store.get_secret("gigachat:client_id")),
            "gigachat_client_secret": bool(
                keyring_store.get_secret("gigachat:client_secret")
            ),
        },
    }


@router.get("/audio/devices")
async def audio_devices() -> dict:
    """List capture devices so the UI can offer an explicit choice.

    `mics`  -- physical inputs (the manager's microphone).
    `loops` -- WASAPI loopback devices (the client's voice from the system).
    Never raises: a machine without an audio backend returns empty lists.
    """

    def _scan() -> dict:
        try:
            import pyaudiowpatch as pw
        except Exception as exc:  # missing backend -> empty lists
            print(f"[audio] device scan skipped: {exc!r}")
            return {"mics": [], "loops": [], "error": repr(exc)}

        api = None
        try:
            cls = getattr(pw, "PyAudioWPatch", None) or pw.PyAudio
            audio = cls()
            api = audio.get_host_api_info_by_type(pw.paWASAPI)
            default_out = audio.get_device_info_by_index(api["defaultOutputDevice"])
        except Exception as exc:
            return {"mics": [], "loops": [], "error": repr(exc)}

        mics, loops = [], []
        for info in audio.get_device_info_generator():
            if int(info.get("maxInputChannels", 0)) > 0:
                mics.append({"index": int(info["index"]), "name": info["name"]})
        for info in audio.get_loopback_device_info_generator():
            loops.append(
                {
                    "index": int(info["index"]),
                    "name": info["name"],
                    "is_default": info["name"].startswith(default_out["name"]),
                }
            )
        return {
            "mics": mics,
            "loops": loops,
            "default_output": default_out["name"],
            "default_input": (
                audio.get_default_input_device_info()["name"] if mics else ""
            ),
        }

    return await asyncio.to_thread(_scan)


@router.post("/settings")
async def post_settings(patch: SettingsPatch) -> dict:
    if patch.hint_provider and patch.hint_provider not in _ALLOWED_PROVIDERS:
        return {"ok": False, "error": f"unknown provider: {patch.hint_provider}"}
    if patch.stt_provider and patch.stt_provider not in _ALLOWED_STT_PROVIDERS:
        return {"ok": False, "error": f"unknown stt provider: {patch.stt_provider}"}
    if patch.stt_engine and patch.stt_engine not in _ALLOWED_STT_ENGINES:
        return {"ok": False, "error": f"unknown stt engine: {patch.stt_engine}"}
    persisted: dict = {}
    if patch.hint_provider:
        settings.hint_provider = patch.hint_provider
        persisted["hint_provider"] = patch.hint_provider
    if patch.stt_provider:
        settings.stt_provider = patch.stt_provider
        persisted["stt_provider"] = patch.stt_provider
    if patch.stt_engine:
        settings.stt_engine = patch.stt_engine
        persisted["stt_engine"] = patch.stt_engine
    if patch.proxy_url is not None:
        settings.proxy_url = patch.proxy_url
        persisted["proxy_url"] = patch.proxy_url
    if patch.audio_input_device_id is not None:
        settings.audio_input_device_id = patch.audio_input_device_id
        persisted["audio_input_device_id"] = patch.audio_input_device_id
    if patch.audio_loopback_device_id is not None:
        settings.audio_loopback_device_id = patch.audio_loopback_device_id
        persisted["audio_loopback_device_id"] = patch.audio_loopback_device_id
    _persist(persisted)
    return {"ok": True, **persisted}


@router.post("/secret")
async def put_secret(body: SecretPut) -> dict:
    ok = keyring_store.set_secret(body.key, body.value)
    if not ok and body.key == "groq:api_key":
        # fallback: keep groq key in keys.json is NOT allowed (security); report only
        return {"ok": False, "error": "keyring unavailable"}
    return {"ok": ok}


@router.get("/secret/{key}/exists")
async def secret_exists(key: str) -> dict:
    return {"key": key, "set": bool(keyring_store.get_secret(key))}
