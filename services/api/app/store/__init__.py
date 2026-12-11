"""Local persistence: SQLite for clients, notes and call history.

Single-file DB under %LOCALAPPDATA%/ai-sales-copilot/copilot.db (override with
COPILOT_DB_PATH). No external service required; the desktop app is local-first.
"""

from app.store.db import (
    get_db, list_clients, create_client, update_client, delete_client,
    list_notes, create_note, update_note, delete_note,
    save_call, list_calls, get_call, delete_call, call_stats,
)

__all__ = [
    "get_db", "list_clients", "create_client", "update_client", "delete_client",
    "list_notes", "create_note", "update_note", "delete_note",
    "save_call", "list_calls", "get_call", "delete_call", "call_stats",
]
