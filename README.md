# AI Sales Copilot

Monorepo: Tauri 2 desktop + React TypeScript + Vite frontend, Python 3.11 FastAPI backend, shared Pydantic/TypeScript contracts.

## Architecture

```
```
apps/desktop/          Tauri 2 + React + Vite
  src-tauri/           Rust shell (Tauri 2)
  src/                 React frontend
    lib/api.ts         typed client for the local REST API
    hooks/             useCopilotWebSocket, useTranscript, useHints
    components/        TranscriptView, HintPanel, LatencyPanel, QueueStatusBar
    pages/             Home, Clients, Notes, Prep, Training, Analytics, Progress
packages/contracts/    Shared TypeScript contracts (mirrors Pydantic schemas)
services/api/          FastAPI backend
  app/
    core/              Config (portable paths), security (loopback auth)
    models/            Pydantic domain models
    engines/           TranscriptReducer, CompiledScript, ScriptEngine,
                       scripts registry, call_scorer (deterministic scoring)
    providers/         MockStt, MockHintProvider, HintProvider protocol
    queue/             HintQueueClient, HintQueueManager, SingleFlightHintWorker
    store/             SQLite: clients, notes, call history (+ aggregates)
    api/v1/            REST + WebSocket routes, CRM, settings
    schemas/           Wire schemas (shared contract mirrors)
```

## Features

| Раздел | Что делает |
|---|---|
| Помощник звонка | Live-транскрипт, подсказки ИИ, прогрессивная карта скрипта |
| Клиенты | CRUD-база клиентов, звонок и заметки из карточки |
| Заметки | CRUD-заметки с привязкой к клиенту |
| Подготовка | Бриф перед звонком: контекст клиента + выдержки из RAG |
| Тренировки | Короткие сценарии (`training_*`) → звонок с этим скриптом |
| Анализ разговоров | История звонков, детали, скор по навыкам, транскрипт |
| Прогресс | Агрегаты: средняя/лучшая оценка, навыки, динамика |
| Настройки | Провайдеры STT/подсказок, статус RAG, секреты в keyring |

Call history, clients and notes live in a local SQLite DB
(`%LOCALAPPDATA%/ai-sales-copilot/copilot.db`, override with `COPILOT_DB_PATH`).
Every finished call is scored deterministically (no LLM) and stored, so the
Analytics/Progress screens work fully offline.
```

## Quick Start

```bash
# Backend
cd services/api
pip install -e ".[dev]"
python scripts/seed_data.py
uvicorn app.main:app --reload --port 8420

# Frontend
npm install
npm run dev:desktop
```

## WebSocket Protocol

Authenticated loopback WebSocket at `ws://127.0.0.1:8420/ws/copilot?token=<jwt>`.

### Server to Client events

| Event | Description |
|-------|-------------|
| `session.snapshot` | Full session state on connect / revision bump |
| `transcript.append` | New transcript segment(s) |
| `hint.draft` | Intermediate hint (may be superseded) |
| `hint.final` | Final hint for a revision |
| `hint.stale` | Hint invalidated by newer revision |
| `queue.status` | Queue depth, active task, coalescing stats |

Every event carries `call_id`, `seq`, `revision`.

When the STT stream ends (mock dialog finished or disconnect) the backend scores
the call and persists it exactly once; the socket is then closed by the server.

## Acceptance Criteria

- Max 1 concurrent hint generation (SingleFlight)
- Late results from old revisions are discarded
- Latency report: queue / provider / render tracked separately
- Finished call → score → saved to history (offline, deterministic)
