"""Windows Credential Manager storage via `keyring`.

Secrets (API keys) NEVER live in git-tracked files when this module works;
`secrets/keys.json` remains a fallback for dev machines without keyring.
"""

from __future__ import annotations

SERVICE = "ai-sales-copilot"

try:
    import keyring
    from keyring.errors import KeyringError
    _KEYRING = keyring
except Exception:  # ImportError or backend init failure
    _KEYRING = None


def is_available() -> bool:
    return _KEYRING is not None


def set_secret(key: str, value: str) -> bool:
    if not is_available():
        return False
    try:
        _KEYRING.set_password(SERVICE, key, value)
        return True
    except Exception as exc:
        print(f"[keyring] set failed for {key!r}: {exc!r}")
        return False


def get_secret(key: str) -> str | None:
    if not is_available():
        return None
    try:
        return _KEYRING.get_password(SERVICE, key)
    except Exception as exc:
        print(f"[keyring] get failed for {key!r}: {exc!r}")
        return None


def delete_secret(key: str) -> bool:
    if not is_available():
        return False
    try:
        _KEYRING.delete_password(SERVICE, key)
        return True
    except Exception:
        return False
