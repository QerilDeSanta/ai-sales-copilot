# Runbook — AI Sales Copilot

Все команды для Windows (PowerShell). Корень репо: `ai-sales-copilot/`.

Пути в `.env` (`COPILOT_QDRANT_PATH`, `COPILOT_RAG_MODEL_DIR`, `COPILOT_RAG_HF_CACHE`,
`COPILOT_STT_SIM_*`) можно задавать относительными — они резолвятся от `services/api`.
Устаревшие абсолютные пути (например, профиль другого пользователя) автоматически
откатываются к дефолтам, чтобы RAG не падал с `PermissionError`.

## 1. Бэкенд

```powershell
cd services/api
# первый раз: создать .env (шаблон .env.example) и при необходимости venv
Copy-Item .env.example .env   # затем отредактируйте провайдеров
.venv\Scripts\python.exe -m uvicorn app.main:app --port 8420
```

- Сервер биндится на `127.0.0.1:8420` (loopback). Swagger: `http://127.0.0.1:8420/docs`.
- **Переключение провайдеров** — через `.env` (перезапуск):
  - `COPILOT_STT_PROVIDER=mock|whisper|salute|groq`
  - `COPILOT_HINT_PROVIDER=mock|giga|groq` (mock по умолчанию — ноль внешних зависимостей и ключей)
- Hint-провайдер можно менять и на живом сервере из UI (панель настроек → сохраняется
  в `services/api/secrets/settings.json` и подхватывается новой CallSession).
  STT-провайдер из UI НЕ переключается — только `.env`.
- Ключи: см. ниже «Креды»; без `keys.json`/keyring выбирайте провайдеров `mock`.
- Альтернативный запуск: `python run.py` (без `--reload`, для IDE-отладки);
  для хот-релоада: `uvicorn app.main:app --reload --port 8420`.

## 2. Фронтенд (UI)

```powershell
# из корня репо (npm workspaces)
npm install
npm run dev:desktop          # только Vite на :5173 (браузер)
# полноценное Tauri-окно (surface всегда поверх — alwaysOnTop):
cd apps/desktop
npm run tauri dev
```

- UI ожидает API на `http://127.0.0.1:8420`; базовый URL и все вызовы — в
  `apps/desktop/src/lib/api.ts` (`API_BASE`).
- «Начать звонок» → `POST /api/v1/call/start` → WS-подключение → snapshot скрипта.
  Параметры `script_id` / `client_id` / `client_name` передаются из страниц
  «Тренировки», «Клиенты» и «Подготовка».

## 3. Тесты

```powershell
# бэкенд (pytest, asyncio_mode=auto):
cd services/api
.venv\Scripts\python.exe -m pytest tests -q

# фронтенд (vitest; скрипта "test" в package.json нет — запуск напрямую):
cd apps/desktop
npx vitest run
```

Покрытие фронтенда: `src/test/acceptance.test.tsx` (100 WS-событий, мемоизация),
`src/test/components.test.tsx` (HintView/TranscriptView), `src/test/pages.test.tsx`
(Клиенты, Заметки, Подготовка, Тренировки, Анализ, Прогресс, Home — с замоканным fetch).

Сборка фронтенда: `cd apps/desktop; npm run build` (tsc + vite build).

E2E без сети и ключей (mock-звонок → подсказки → скоринг → история):

```powershell
cd services/api
.venv\Scripts\python.exe scripts\e2e_mock_call.py
```

Скрипт поднимает приложение через `TestClient` с временной БД, прогоняет полный mock-диалог,
проверяет `session.snapshot` / `transcript.append` / `hint.final` / `queue.status`,
сохранение звонка со скором, `calls-stats`, CRUD клиентов/заметок и `/providers`.

## 3.1 CRM, история и аналитика

- `GET/POST/PATCH/DELETE /api/v1/clients`, `/api/v1/notes` — локальная SQLite-база.
- `GET /api/v1/calls`, `/calls/{id}`, `/calls-stats` — история и агрегаты для UI.
- `POST /api/v1/prep-brief` — бриф клиента + RAG-выдержки (деградирует без RAG).
- `GET /api/v1/scripts` — реестр сценариев (`default` + `training_*`).
- UI: страницы «Клиенты», «Заметки», «Подготовка», «Тренировки», «Анализ разговоров»,
  «Прогресс». Главная показывает реальные последние звонки и прогресс.
- Звонок сохраняется и оценивается (`app/engines/call_scorer.py`) при завершении STT-потока
  или разрыве WebSocket — ровно один раз.

## 4. RAG: пересборка демо-векторов

```powershell
cd services/api
.venv\Scripts\python.exe scripts\build_demo_vectors.py
```

- Чанкует `services/api/demo/kb` (target 900 / overlap 150 символов) и пишет
  `demo/prebuilt/demo_vectors.npz` + `demo_payload.jsonl`.
- Скрипт сам ставит `HF_HOME=services/api/.hf-cache` и `HF_ENDPOINT=hf-mirror.com`;
  локальная модель обнаруживается в `.hf-cache/e5-small-manual` (тогда без сети).
- Применение: удачный билд подхватывается при следующем старте API (first-run загрузка
  в Qdrant без эмбеддинга). При смене содержимого базы бампайте `COPILOT_KB_REVISION`
  — коллекция версионирована `kb_{revision}`.
- Диагностика: `scripts/embedder_selftest.py`, `scripts/debug_retrieve.py`,
  `scripts/benchmark_rag.py`, REST `GET /api/v1/rag/stats`.

## 5. Реалистичная симуляция диалога

```powershell
cd services/api
.venv\Scripts\python.exe scripts\build_sim_dialog.py
```

- Синтез речи через Windows SAPI (`scripts/tts_sapi.ps1`, голос Microsoft Irina):
  ритм реального звонка (фразы менеджера 2–6 с, паузы, перекрытия, бэкканалы «угу/ага»).
- Выход: `demo/sim/{client.flac, manager.flac, timeline.json}`.
- Прогон через пайплайн (без аудиоустройств):
  ```powershell
  $env:COPILOT_STT_SIM_CLIENT="demo\sim\client.flac"
  $env:COPILOT_STT_SIM_MANAGER="demo\sim\manager.flac"
  $env:COPILOT_STT_SIM_SPEED="1.0"   # или меньше для отладки
  # поставить COPILOT_STT_PROVIDER=groq в .env и перезапустить API
  ```
- Тест `tests/stt/test_realistic_sim.py` использует те же файлы: проверяет, что
  бэкканалы отброшены до LLM, а длинные фразы доходят до транскрипта.

## 6. Реальный STT через Groq

1. В UI откройте «Настройки» → поле «Groq API key → Credential Manager» (формат `gsk_...`).
   Ключ уйдёт в Windows Credential Manager (сервис keyring `ai-sales-copilot`; keys.json для
   Groq не используется намеренно). Альтернатива из кода: `POST /api/v1/secret`
   с `{"key":"groq:api_key","value":"..."}`.
2. В `services/api/.env`: `COPILOT_STT_PROVIDER=groq`, перезапустить API.
3. Режим захвата: по умолчанию микрофон (менеджер) + WASAPI loopback выхода (клиент);
   устройство loopback выбирается по `audio_loopback_device_id` (панель настроек).
4. Ограничители уже включены: адаптивный RPM (429 → ×0.5, Retry-After как cooldown,
   макс. 4 попытки), merge backlog, бэкканал-фильтр ≥ 900 мс.
5. Hint-провайдер при этом любой (mock/giga/groq) — STT и hints независимы.

## 7. Типичные проблемы

- `gigachat is not configured` — нет client_id/secret ни в keyring, ни в keys.json
  (или UI-настройки ещё не сохраняли секреты).
- `[rag] startup skipped/degraded` — API работает без RAG: проверьте `demo/prebuilt`
  и/или запустите `build_demo_vectors.py`.
- VAD-модель: при первом запуске скачивается в `services/api/.hf-cache/silero`;
  медленная сеть — используйте зеркало (скрипты сами ставят hf-mirror).
- Порт 8420 занят — проверьте запущенный `uvicorn`; UI без API покажет «нет связи».
