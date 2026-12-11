"""SQLite persistence for clients, notes and call history.

Schema is created on first use (idempotent). All functions are synchronous and
cheap; call them from sync endpoints or via run_in_threadpool where needed.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

_LOCK = threading.Lock()
_CONN: Optional[sqlite3.Connection] = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    company     TEXT DEFAULT '',
    role        TEXT DEFAULT '',
    phone       TEXT DEFAULT '',
    email       TEXT DEFAULT '',
    notes       TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id          TEXT PRIMARY KEY,
    client_id   TEXT,
    title       TEXT NOT NULL,
    body        TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calls (
    id              TEXT PRIMARY KEY,
    script_id       TEXT DEFAULT 'default',
    script_name     TEXT DEFAULT '',
    client_id       TEXT,
    client_name     TEXT DEFAULT '',
    is_training     INTEGER DEFAULT 0,
    started_at      TEXT NOT NULL,
    ended_at        TEXT,
    duration_ms     INTEGER DEFAULT 0,
    transcript_json TEXT DEFAULT '[]',
    hint_count      INTEGER DEFAULT 0,
    score_json      TEXT DEFAULT '{}',
    summary         TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_calls_started ON calls(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_notes_client ON notes(client_id);
"""


def _db_path() -> Path:
    override = os.environ.get("COPILOT_DB_PATH", "").strip()
    if override:
        p = Path(override)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        p = Path(base) / "ai-sales-copilot" / "copilot.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_db() -> sqlite3.Connection:
    """Process-wide connection (check_same_thread=False + lock)."""
    global _CONN
    if _CONN is None:
        with _LOCK:
            if _CONN is None:
                conn = sqlite3.connect(str(_db_path()), check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.executescript(_SCHEMA)
                conn.commit()
                _CONN = conn
    return _CONN


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uid() -> str:
    return str(uuid.uuid4())


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in row.keys()}


# -- clients --

def list_clients(search: str = "") -> list[dict]:
    conn = get_db()
    if search.strip():
        like = f"%{search.strip()}%"
        rows = conn.execute(
            "SELECT * FROM clients WHERE name LIKE ? OR company LIKE ? "
            "ORDER BY updated_at DESC",
            (like, like),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM clients ORDER BY updated_at DESC").fetchall()
    return [_row_to_dict(r) for r in rows]


def create_client(data: dict) -> dict:
    conn = get_db()
    now = _now()
    cid = _uid()
    conn.execute(
        "INSERT INTO clients (id, name, company, role, phone, email, notes, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            cid,
            (data.get("name") or "").strip() or "Без имени",
            data.get("company") or "",
            data.get("role") or "",
            data.get("phone") or "",
            data.get("email") or "",
            data.get("notes") or "",
            now, now,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM clients WHERE id=?", (cid,)).fetchone()
    return _row_to_dict(row)


def update_client(cid: str, data: dict) -> Optional[dict]:
    conn = get_db()
    row = conn.execute("SELECT * FROM clients WHERE id=?", (cid,)).fetchone()
    if row is None:
        return None
    fields = ["name", "company", "role", "phone", "email", "notes"]
    sets, vals = [], []
    for f in fields:
        if f in data and data[f] is not None:
            sets.append(f"{f}=?")
            vals.append(data[f])
    if not sets:
        return _row_to_dict(row)
    sets.append("updated_at=?")
    vals.append(_now())
    vals.append(cid)
    conn.execute(f"UPDATE clients SET {', '.join(sets)} WHERE id=?", vals)
    conn.commit()
    row = conn.execute("SELECT * FROM clients WHERE id=?", (cid,)).fetchone()
    return _row_to_dict(row)


def delete_client(cid: str) -> bool:
    conn = get_db()
    cur = conn.execute("DELETE FROM clients WHERE id=?", (cid,))
    conn.commit()
    return cur.rowcount > 0


# -- notes --

def list_notes(client_id: str | None = None) -> list[dict]:
    conn = get_db()
    if client_id:
        rows = conn.execute(
            "SELECT * FROM notes WHERE client_id=? ORDER BY updated_at DESC",
            (client_id,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM notes ORDER BY updated_at DESC").fetchall()
    return [_row_to_dict(r) for r in rows]


def create_note(data: dict) -> dict:
    conn = get_db()
    now = _now()
    nid = _uid()
    conn.execute(
        "INSERT INTO notes (id, client_id, title, body, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?)",
        (
            nid,
            data.get("client_id") or None,
            (data.get("title") or "").strip() or "Заметка",
            data.get("body") or "",
            now, now,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM notes WHERE id=?", (nid,)).fetchone()
    return _row_to_dict(row)


def update_note(nid: str, data: dict) -> Optional[dict]:
    conn = get_db()
    row = conn.execute("SELECT * FROM notes WHERE id=?", (nid,)).fetchone()
    if row is None:
        return None
    sets, vals = [], []
    if "title" in data and data["title"] is not None:
        sets.append("title=?")
        vals.append(data["title"])
    if "body" in data and data["body"] is not None:
        sets.append("body=?")
        vals.append(data["body"])
    if "client_id" in data:
        sets.append("client_id=?")
        vals.append(data["client_id"] or None)
    if not sets:
        return _row_to_dict(row)
    sets.append("updated_at=?")
    vals.append(_now())
    vals.append(nid)
    conn.execute(f"UPDATE notes SET {', '.join(sets)} WHERE id=?", vals)
    conn.commit()
    row = conn.execute("SELECT * FROM notes WHERE id=?", (nid,)).fetchone()
    return _row_to_dict(row)


def delete_note(nid: str) -> bool:
    conn = get_db()
    cur = conn.execute("DELETE FROM notes WHERE id=?", (nid,))
    conn.commit()
    return cur.rowcount > 0


# -- calls --

def save_call(data: dict) -> dict:
    conn = get_db()
    cid = data.get("id") or _uid()
    transcript = data.get("transcript") or []
    score = data.get("score") or {}
    started = data.get("started_at") or _now()
    ended = data.get("ended_at")
    duration = int(data.get("duration_ms") or 0)
    conn.execute(
        "INSERT OR REPLACE INTO calls "
        "(id, script_id, script_name, client_id, client_name, is_training, "
        " started_at, ended_at, duration_ms, transcript_json, hint_count, score_json, summary) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            cid,
            data.get("script_id") or "default",
            data.get("script_name") or "",
            data.get("client_id") or None,
            data.get("client_name") or "",
            1 if data.get("is_training") else 0,
            started,
            ended,
            duration,
            json.dumps(transcript, ensure_ascii=False),
            int(data.get("hint_count") or 0),
            json.dumps(score, ensure_ascii=False),
            data.get("summary") or "",
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM calls WHERE id=?", (cid,)).fetchone()
    return _call_to_dict(row)


def _call_to_dict(row: sqlite3.Row, with_transcript: bool = False) -> dict:
    d = _row_to_dict(row)
    d["is_training"] = bool(d.get("is_training"))
    d["score"] = json.loads(d.pop("score_json") or "{}")
    transcript = json.loads(d.pop("transcript_json") or "[]")
    if with_transcript:
        d["transcript"] = transcript
    else:
        d["transcript_len"] = len(transcript)
    return d


def list_calls(limit: int = 50, offset: int = 0, client_id: str | None = None) -> list[dict]:
    conn = get_db()
    if client_id:
        rows = conn.execute(
            "SELECT * FROM calls WHERE client_id=? ORDER BY started_at DESC LIMIT ? OFFSET ?",
            (client_id, limit, offset),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM calls ORDER BY started_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return [_call_to_dict(r) for r in rows]


def get_call(cid: str) -> Optional[dict]:
    conn = get_db()
    row = conn.execute("SELECT * FROM calls WHERE id=?", (cid,)).fetchone()
    return _call_to_dict(row, with_transcript=True) if row else None


def delete_call(cid: str) -> bool:
    conn = get_db()
    cur = conn.execute("DELETE FROM calls WHERE id=?", (cid,))
    conn.commit()
    return cur.rowcount > 0


def call_stats() -> dict:
    """Aggregates for the Progress screen."""
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) AS n FROM calls").fetchone()["n"]
    if total == 0:
        return {
            "total_calls": 0, "avg_score": 0, "best_score": 0,
            "total_duration_ms": 0, "by_script": [], "recent_scores": [],
            "skill_breakdown": {},
        }
    rows = conn.execute("SELECT * FROM calls ORDER BY started_at DESC").fetchall()
    scores: list[float] = []
    durations = 0
    by_script: dict[str, dict] = {}
    skill_sums: dict[str, list[float]] = {}
    recent: list[dict] = []

    for r in rows:
        d = _call_to_dict(r)
        sc = d.get("score") or {}
        overall = float(sc.get("overall", 0))
        if overall:
            scores.append(overall)
        durations += int(d.get("duration_ms") or 0)
        key = d.get("script_name") or d.get("script_id") or "default"
        entry = by_script.setdefault(key, {"script": key, "count": 0, "score_sum": 0.0})
        entry["count"] += 1
        entry["score_sum"] += overall
        for skill, val in (sc.get("skills") or {}).items():
            skill_sums.setdefault(skill, []).append(float(val))
        if len(recent) < 20:
            recent.append({
                "id": d["id"],
                "started_at": d["started_at"],
                "script_name": d.get("script_name"),
                "overall": overall,
            })

    by_script_list = [
        {"script": k, "count": v["count"],
         "avg_score": round(v["score_sum"] / v["count"], 1) if v["count"] else 0}
        for k, v in by_script.items()
    ]
    skill_breakdown = {
        k: round(sum(v) / len(v), 1) for k, v in skill_sums.items() if v
    }
    return {
        "total_calls": total,
        "avg_score": round(sum(scores) / len(scores), 1) if scores else 0,
        "best_score": round(max(scores), 1) if scores else 0,
        "total_duration_ms": durations,
        "by_script": sorted(by_script_list, key=lambda x: -x["count"]),
        "recent_scores": recent,
        "skill_breakdown": skill_breakdown,
    }
