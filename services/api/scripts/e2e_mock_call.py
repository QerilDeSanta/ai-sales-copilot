"""Offline E2E: mock call -> WS events -> scored call saved to SQLite.

Runs entirely in-process (FastAPI TestClient), no network, no API keys.
Verifies the acceptance path used by the desktop UI:
  start call -> transcript/hints over WS -> disconnect -> call history + score.

Usage (from services/api):
    .venv\\Scripts\\python.exe scripts\\e2e_mock_call.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# Isolate the run: mock providers, no RAG, throwaway DB.
_TMP = Path(tempfile.mkdtemp(prefix="copilot-e2e-"))
os.environ["COPILOT_STT_PROVIDER"] = "mock"
os.environ["COPILOT_HINT_PROVIDER"] = "mock"
os.environ["COPILOT_RAG_ENABLED"] = "false"
os.environ["COPILOT_DB_PATH"] = str(_TMP / "e2e.db")
os.environ["COPILOT_MOCK_STT_CHUNK_MS"] = "60"
os.environ["COPILOT_MOCK_HINT_DELAY_MS"] = "30"

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app.main import app  # noqa: E402


def main() -> int:
    failures: list[str] = []
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        print(f"[health] {health['status']} v{health['version']}")

        started = client.post("/api/v1/call/start?script_id=default&client_name=E2E").json()
        call_id = started["call_id"]
        ws_url = started["ws_url"]
        ws_path = ws_url.split("127.0.0.1:8420", 1)[-1]
        print(f"[call] {call_id[:8]} script={started['script_id']}")

        events: dict[str, int] = {}
        segments: list[dict] = []
        finals: list[dict] = []

        try:
            with client.websocket_connect(ws_path) as ws:
                while True:
                    evt = ws.receive_json()
                    etype = evt["type"]
                    events[etype] = events.get(etype, 0) + 1
                    if etype == "transcript.append":
                        segments.extend(evt["payload"]["segments"])
                    elif etype == "hint.final":
                        finals.append(evt["payload"])
        except WebSocketDisconnect:
            pass

        print(f"[ws] events: {events}")
        if events.get("session.snapshot", 0) < 1:
            failures.append("no session.snapshot event")
        if not segments:
            failures.append("no transcript segments")
        if not finals:
            failures.append("no hint.final events")
        if events.get("queue.status", 0) < 1:
            failures.append("no queue.status events")

        # Disconnect already persisted the call.
        calls = client.get("/api/v1/calls").json()["calls"]
        saved = next((c for c in calls if c["id"] == call_id), None)
        if saved is None:
            failures.append("finished call was not persisted")
        else:
            print(
                f"[history] saved: segments={saved['transcript_len']} "
                f"score={saved['score'].get('overall')} hints={saved['hint_count']}"
            )
            if saved["transcript_len"] != len(segments):
                failures.append(
                    f"transcript_len mismatch: db={saved['transcript_len']} ws={len(segments)}"
                )
            if not saved["score"].get("overall"):
                failures.append("call score is empty")

        detail = client.get(f"/api/v1/calls/{call_id}")
        if detail.status_code != 200:
            failures.append(f"call detail unavailable: {detail.status_code}")
        else:
            body = detail.json()
            if len(body.get("transcript") or []) != len(segments):
                failures.append("call detail transcript mismatch")

        stats = client.get("/api/v1/calls-stats").json()
        print(
            f"[stats] calls={stats['total_calls']} avg={stats['avg_score']} "
            f"best={stats['best_score']} skills={list(stats['skill_breakdown'])}"
        )
        if stats["total_calls"] < 1:
            failures.append("stats.total_calls is zero")

        # CRM smoke: client + note round-trip
        created = client.post("/api/v1/clients", json={"name": "E2E Клиент"}).json()
        note = client.post(
            "/api/v1/notes",
            json={"title": "E2E заметка", "client_id": created["id"]},
        ).json()
        notes = client.get(f"/api/v1/notes?client_id={created['id']}").json()["notes"]
        if not any(n["id"] == note["id"] for n in notes):
            failures.append("note was not attached to the client")
        client.delete("/api/v1/notes/" + note["id"])
        client.delete("/api/v1/clients/" + created["id"])

        providers = client.get("/api/v1/providers").json()
        print(f"[providers] stt={providers['stt_provider']} hints={providers['hint_provider']}")

    if failures:
        print("\nFAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print("\nACCEPTANCE: mock call -> hints -> scored history ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
