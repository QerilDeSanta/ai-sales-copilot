"""Loading of model credentials from the secrets/ directory.

Single place where API keys live. Never log or commit the contents.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from app.core import keyring_store

# services/api/app/core/keys.py -> repo root is 4 levels up
_REPO_ROOT = Path(__file__).resolve().parents[4]
SECRETS_DIR = _REPO_ROOT / "secrets"
KEYS_FILE = SECRETS_DIR / "keys.json"

# keyring keys -- Windows Credential Manager entries override keys.json
KR_GIGA_ID = "gigachat:client_id"
KR_GIGA_SECRET = "gigachat:client_secret"
KR_GROQ = "groq:api_key"

_CACHE: Dict[str, Any] | None = None


def _cred(keyring_key: str, json_fallback: Any) -> Any:
    """Keyring-first credential resolution."""
    value = keyring_store.get_secret(keyring_key)
    if value:
        return value
    return json_fallback


def _read_keys() -> Dict[str, Any]:
    global _CACHE
    if _CACHE is None:
        if not KEYS_FILE.exists():
            _CACHE = {}
        else:
            try:
                _CACHE = json.loads(KEYS_FILE.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"[keys] WARNING: failed to read {KEYS_FILE}: {exc}")
                _CACHE = {}
    return _CACHE


def gigachat_config() -> Dict[str, Any]:
    """GigaChat section: keyring (Credential Manager) overrides keys.json."""
    cfg = _read_keys().get("gigachat", {}) or {}
    return {
        "client_id": _cred(KR_GIGA_ID, cfg.get("client_id", "")),
        "client_secret": _cred(KR_GIGA_SECRET, cfg.get("client_secret", "")),
        "scope": cfg.get("scope", "GIGACHAT_API_PERS"),
        "model": cfg.get("model", "GigaChat-2"),
        "auth_url": cfg.get("auth_url", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"),
        "base_url": cfg.get("base_url", "https://gigachat.devices.sberbank.ru/api/v1"),
        "verify_ssl": bool(cfg.get("verify_ssl", False)),
        "ca_cert_path": cfg.get("ca_cert_path", "") or None,
        "timeout_seconds": float(cfg.get("timeout_seconds", 30)),
        "max_transcript_segments": int(cfg.get("max_transcript_segments", 12)),
    }


def salute_config() -> Dict[str, Any]:
    """SaluteSpeech section; credentials fall back to the GigaChat account
    (same Sber developer account -- SaluteSpeech needs to be activated there)."""
    root = _read_keys()
    cfg = root.get("salute_speech", {}) or {}
    giga = root.get("gigachat", {}) or {}
    return {
        "client_id": cfg.get("client_id", "") or giga.get("client_id", ""),
        "client_secret": cfg.get("client_secret", "") or giga.get("client_secret", ""),
        "scope": cfg.get("scope", "SALUTE_SPEECH_PERS"),
        "language": cfg.get("language", "ru-RU"),
        "oauth_url": cfg.get("oauth_url", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"),
        "recognize_url": cfg.get("recognize_url", "https://smartspeech.sber.ru/rest/v1/speech:recognize"),
        "verify_ssl": bool(cfg.get("verify_ssl", False)),
        "ca_cert_path": cfg.get("ca_cert_path", "") or None,
        "chunk_seconds": float(cfg.get("chunk_seconds", 3.0)),
        "silence_rms_threshold": float(cfg.get("silence_rms_threshold", 0.004)),
    }


def whisper_config() -> Dict[str, Any]:
    """Whisper section of secrets/keys.json (with sane defaults)."""
    cfg = _read_keys().get("whisper", {}) or {}
    return {
        "model_size": cfg.get("model_size", "small"),
        "device": cfg.get("device", "cpu"),
        "compute_type": cfg.get("compute_type", "int8"),
        "language": cfg.get("language", "ru"),
        "chunk_seconds": float(cfg.get("chunk_seconds", 2.0)),
        "silence_rms_threshold": float(cfg.get("silence_rms_threshold", 0.004)),
    }


def gigachat_configured() -> bool:
    cfg = gigachat_config()
    return bool(cfg["client_id"] and cfg["client_secret"])


def auth_credentials_b64(client_id: str, client_secret: str) -> str:
    """Sber authorization key = base64(id:secret). If client_secret already IS
    that key (decodes to "<client_id>:..."), return it as-is; else encode."""
    import base64 as _b64

    try:
        decoded = _b64.b64decode(client_secret, validate=False).decode("utf-8", "ignore")
        if decoded.startswith(f"{client_id}:"):
            return client_secret  # already the authorization key
    except Exception:
        pass
    return _b64.b64encode(f"{client_id}:{client_secret}".encode()).decode()


def groq_api_key() -> str:
    return _cred(KR_GROQ, "") or ""
