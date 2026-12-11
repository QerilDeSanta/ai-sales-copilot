# Архитектура — AI Sales Copilot

Документ отражает фактическое состояние кода (проверено по исходникам, декабрь 2025).
Монорепо: `apps/desktop` (Tauri 2 + React/Vite), `packages/contracts` (общие TS-типы),
`services/api` (Python FastAPI, локальный бэкенд на `127.0.0.1:8420`).

## 1. Общая картина

```
```
[Tauri-окно always-on-top]          [FastAPI @ 127.0.0.1:8420]
 React UI (Vite, :5173)  ← ws://…/ws/copilot?token&call_id → APIRouter(ws)
  ├─ Zustand copilotStore          ├─ /api/v1  rest: /health,/auth/token,/call/start,/rag/stats
  ├─ React Flow ScriptGraph        ├─ /api/v1  settings: /settings,/secret,/secret/{k}/exists
  └─ WebSocket хук                 ├─ /api/v1  crm: /clients,/notes,/calls,/calls-stats,
  ├─ lib/api.ts (REST-клиент)      │           /scripts,/prep-brief,/providers
  └─ pages/ (CRM, история)         ├─ STT-конвейер (capture/VAD/scheduler → провайдер)
                                   ├─ HintQueue (single-flight) → LLM-провайдер (GigaChat/Groq/mock)
                                   ├─ SQLite store (клиенты/заметки/звонки)
                                   └─ RAG (Qdrant Local + fastembed e5-small-384)
```

Конфигурация путей портативна: `app/core/config.py` резолвит относительные пути
от `services/api` и откатывает несуществующие абсолютные (чужой профиль) к дефолтам.
```

## 2. Сервер: приложение и startup (`services/api/app/main.py`)

- `FastAPI(title, version)` + CORS только для loopback (`localhost:5173`, `tauri://localhost`).
- Роутеры: `rest` → `/api/v1`, `ws` → `/ws/copilot` (без префикса), `settings` → `/api/v1`.
- `@app.on_event("startup")`: 1) `apply_persisted()` — восстанавливает сохранённые UI-настройки
  (`hint_provider`, `proxy_url` и др.) из `services/api/secrets/settings.json`;
  2) RAG warm-up `get_rag_service().ensure_ready()`: при первом старте загружает предвычисленные
  демо-векторы (`demo/prebuilt`) в Qdrant **без эмбеддинга**, затем «греет» embedding одним
  запросом. Любая ошибка RAG деградирует молча (`[rag] startup skipped/degraded`).

## 3. REST-эндпоинты (`app/api/v1/rest.py`, `settings.py`)

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/v1/health` | статус + версия |
| POST | `/api/v1/auth/token` | loopback-JWT (HS256, TTL 3600 c) для WS |
| POST | `/api/v1/call/start` | `call_id` + готовый `ws_url` с токеном |
| GET | `/api/v1/rag/stats` | коллекция, точки, embedder, счётчики LRU |
| GET/POST | `/api/v1/settings` | чтение/патч не-секретных настроек (persisted) |
| POST | `/api/v1/secret` | запись секрета в Windows Credential Manager (`keyring`) |
| GET | `/api/v1/secret/{key}/exists` | флаг «секрет установлен» (значение не возвращается) |
| GET | `/api/v1/providers` | активные STT/hint провайдеры, доступность STT, статус RAG |

Настройки STT теперь runtime-переключаемые (`stt_provider`, `stt_engine`) и персистятся
в `secrets/settings.json`; новый провайдер подхватывается следующей CallSession.

## 3.1 CRM, история и аналитика (`app/api/v1/crm.py`, `app/store/db.py`)

| Метод | Путь | Назначение |
|---|---|---|
| GET/POST | `/api/v1/clients` | список (поиск по имени/компании) и создание |
| PATCH/DELETE | `/api/v1/clients/{id}` | редактирование/удаление клиента |
| GET/POST | `/api/v1/notes` | заметки (фильтр `client_id`), создание |
| PATCH/DELETE | `/api/v1/notes/{id}` | редактирование/удаление заметки |
| GET | `/api/v1/calls` | история (`limit`/`offset`/`client_id`), без транскрипта |
| GET | `/api/v1/calls/{id}` | детали звонка + полный транскрипт |
| DELETE | `/api/v1/calls/{id}` | удаление из истории |
| GET | `/api/v1/calls-stats` | агрегаты для «Прогресса» |
| GET | `/api/v1/scripts`, `/scripts/{id}` | реестр сценариев и узлы сценария |
| POST | `/api/v1/prep-brief` | бриф клиента + RAG-выдержки (best-effort) |

- Хранилище — SQLite (`%LOCALAPPDATA%/ai-sales-copilot/copilot.db`, override `COPILOT_DB_PATH`),
  схема создаётся идемпотентно; одно соединение + `threading.Lock`.
- `app/engines/scripts.py` — реестр: `default` (SaaS Discovery) и три `training_*`
  (возражение «дорого», discovery, закрытие); неизвестный id → `default`.
- `app/engines/call_scorer.py` — детерминированный скоринг без LLM: баланс речи,
  вопросы, глубина discovery, возражения, закрытие, вовлечённость; `overall` — взвешенная
  сумма, плюс текстовое summary. Метрики/навыки отдаются в `score` звонка.
- Завершение звонка: `CallSession.persist()` вызывается ровно один раз (`_persisted`)
  при завершении STT-потока или разрыве WS; сервер явно закрывает сокет.

Секреты пишутся **только** в keyring (сервис `ai-sales-copilot`, ключи `groq:api_key`,
`gigachat:client_id`, `gigachat:client_secret`); ключ не работает через `keys.json` fallback
(`settings.py`: для `groq:api_key` без keyring возвращается `ok:false`).

## 4. WebSocket-сессия (`app/api/v1/ws.py`)

- Аутентификация: `token` в query, `verify_token()`, иначе `close(4401)`.
- Сессии — in-memory словарь `_sessions` (single-process dev; сессии не удаляются).
- `DEFAULT_SCRIPT_RAW v2.0.0` «SaaS Discovery Call»: **20 узлов** (opening 1, discovery 3,
  pains 3, pitch 3 (SMB/Enterprise/Демо-20), objections 4, responses 3, closes 3),
  **43 ребра** с текстовыми условиями (`team <= 5`, `hard no` и т.п.). Компиляция —
  `compile_script()` (`app/engines/script_engine.py`).
- `CallSession`: `TranscriptReducer` (дедуп по `segment_seq`), `revision`, счётчик `seq`,
  каллбэки очереди → события.
- Поток: `stt.stream(call_id)` → батчи `ingest_segments()`:
  1) reducer принимает батч → `revision += 1`;
  2) событие `transcript.append` (payload вложен в `payload` — см. контракты);
  3) **детерминированный DRAFT сразу после STT**: `deterministic_hint()` строит подсказку
     из текущего узла (индекс `len(transcript)//3`) без LLM; граф активного узла draft
     **не меняет** — активный узел в UI переходит только по `hint.final`;
  4) `HintRequest` (transcript, script, revision, draft-как-fallback) → в очередь.
- Подключение отправляет `session.snapshot` (transcript, latest_hint, queue, script);
  копирование `revision`-геттера в воркер — перед каждым батчем.
- Замечание: у draft/final/queue событий payload передаётся «как есть»; `transcript.append`
  и `session.snapshot` заворачиваются в `payload` вручную (`_nested_payload`).

## 5. Очередь подсказок (`app/queue/hint_queue.py`)

- `HintQueueClient` — продюсер; `HintQueueManager` — владелец единственного слота
  на перекомпиляцию pending-запроса (`_pending`).
- **Coalescing**: если соваший ревизия N в очереди и приходит N+1 — N заменяется
  (счётчик `_coalesced`); старые/равные — отбрасываются (`_discarded`).
- **Single-flight**: `SingleFlightHintWorker` гарантирует ровно одну генерацию; следующая
  стартует только после фактического завершения/отброса предыдущей (`_on_worker_complete`).
- Воркер: замер latency по стадиям `queue` → `provider` → `render`;
  перед вызовом провайдера передаёт предсобранный draft через `set_fallback()` —
  детерминированный fallback **без второго LLM-вызова**;
  после генерации сверяет `current_rev > req.revision` → `hint.stale` + discard;
  иначе повторный draft (`status=DRAFT`) и `hint.final` c `LatencyReport(total_ms)`.
- События `queue.status` (pending/active/active_revision/coalesced/completed/discarded)
  эмитятся при каждом изменении очереди.

## 6. Провайдеры (`app/providers/factory.py`)

- STT: `mock` (скриптованный диалог, чанк 1200 мс) | `whisper` (faster-whisper, локально)
  | `salute` (SaluteSpeech, облако) | `groq`. Импорты ленивые — mock без доп-зависимостей.
- Hints: `mock` (`MockHintProvider`) | `giga` (`GigaChatSdkHintProvider`) | `groq`
  (`GroqHintProvider` — тот же пайплайн, что giga_hint, но Bearer-транспорт Groq,
  модель `llama-3.3-70b-versatile`). RAG инжектится всем, если `COPILOT_RAG_ENABLED`.

### GigaChat SDK (`giga_sdk_hint.py`)
- Официальный SDK `gigachat`; singleton-клиент с сигнатурой конфига (OAuth под SDK).
- Модель `GigaChat-2`, scope `GIGACHAT_API_PERS` (freemium), temperature 0.2,
  `max_tokens=ctx.max_tokens`.
- **Один LLM-вызов**: основной формат — `achat_parse(payload, response_format=HintLLM)`
  (structured output, Pydantic-валидация); Function Calling только как альтернативный
  формат (флаг `COPILOT_GIGACHAT_USE_FUNCTION_CALLING`), всё равно один вызов.
- Валидация строгая: неизвестный `script_node_id`/плохой JSON/таймаут → **детерминированный
  fallback из prebuilt draft, никакого второго вызова** (тест `tests/stage5/test_giga_sdk.py`).
- Обрезка бюджета: exact ≤ 25 слов, ≤ 2 буллета, confidence в [0..1].

### Компактный контекст (`compact_context.py`)
- Бюджеты константами: `MAX_TRANSCRIPT_LINES=4` (последние реплики), `MAX_RAG_CHUNKS=3`,
  `RAG_CHUNK_CHARS=(500,600)` (обрезка сверху, без добивки), `MAX_TOKENS=170`,
  `BULLETS_DEFAULT=2`, `EXACT_MAX_WORDS=25`.
- Разрешённые id узлов прекомпилируются один раз на версию скрипта (`CompactContextBuilder`).
- Системный промпт требует строгий JSON без markdown, язык — русский.

## 7. RAG (`app/rag/`)

- **Хранилище**: Qdrant Local (встроенный движок, файловая БД) в
  `%LOCALAPPDATA%/ai-sales-copilot/qdrant` (переопределяется `COPILOT_QDRANT_PATH`).
- **Коллекция версионирована**: `kb_{kb_revision}` (`kb_v1`); ребилд = бампаешь ревизию.
- **Эмбеддер**: fastembed `intfloat/multilingual-e5-small`, 384 dim, `Distance.COSINE`;
  работает в общем CPU-executor (`run_cpu`, 2 воркера), чтобы не блокировать loop.
- **LRU-кэш** (`cache.py`, maxsize 128): ключ = sha256(нормализованный запрос + отсортированные
  категории + script_version + kb_revision). Попадание = **ни ONNX, ни Qdrant IO**.
- Поиск: фильтр `categories` (MatchAny) + жёсткий пин `kb_revision`; overfetch 12 →
  дедуп по `content_hash` → top_k ≤ 3.
- Первый запуск: `load_demo_bundle_sync()` грузит `demo/prebuilt/demo_vectors.npz` +
  `demo_payload.jsonl` (векторы посчитаны заранее `scripts/build_demo_vectors.py`).
- Retrieval best-effort: ошибка не роняет подсказку, пустые категории = мгновенный [].

## 8. STT-конвейер (`app/stt/`)

- `capture.py` — `PyAudioWPatch`, **два отдельных worker-потока**: `manager` = микрофон
  (default input), `client` = WASAPI loopback выхода (кольцо: default output или по
  `audio_loopback_device_id`). Блок 60 мс → mono → soxr ресемпл в 16k → Silero VAD →
  сегментер → `SpeechSegment` в asyncio-очередь через `call_soon_threadsafe`.
- `vad.py` — Silero ONNX (автозагрузка в `services/api/.hf-cache/silero`); поддержка v4 (h/c)
  и **v5 (state) с 64-сэмпловым контекстом** (512+64 = 576 вход). Состояние на канал своё.
  `VADSegmenter`: старт ≥ 0.5, конец ≥ 0.42; тишину/лимиты берёт из настроек:
  client 320 мс тишины / кап 4 с; manager 500 мс / кап 7 с; хвостовая тишина обрезается.
- `scheduler.py` — **два слота** (`client`/`manager`), по одному активному запросу на канал;
  клиент имеет приоритет (manager-батч ждёт антаголодный гейт `stt_manager_max_wait_ms=1200`
  и никогда не занимает клиентский слот). **Backlog merge**: при освобождении слота все
  ожидающие сегменты канала склеиваются в один запрос (80 мс тишины между, seq сохранён).
  429 → `RateLimited(retry_after)`: cooldown перед повтором, максимум `stt_max_attempts=4`,
  затем сегменты дропаются — **без retry-storm**.
- `groq_client.py` — whisper-large-v3-turbo, FLAC 16k mono (`flac.py`), прокси из
  `proxy_url`, **адаптивный RPM-лимитер** (429 → rpm×0.5, пол из `stt_rpm_min`, успех →
  ×1.05 до `stt_rpm_max`; Retry-After как жёсткий cooldown, кламп 0.5–30 с).
- `groq_stt.py` — сборка пайплайна: capture/симуляция → очередь → scheduler → текст;
  фильтр бэкканалов: короткие («угу», ≤ `stt_backchannel_min_ms=900` мс аудио) реплики
  не попадают в транскрипт и не триггерят LLM.
- `simulation.py` — файловая симуляция двух каналов (`COPILOT_STT_SIM_CLIENT/_MANAGER`),
  тот же пайплайн без аудиоустройств, скорость `COPILOT_STT_SIM_SPEED`.

## 9. Десктоп-UI (`apps/desktop`)

- **API-клиент** (`src/lib/api.ts`): единый `API_BASE`, типы клиентов/заметок/звонков/
  скоров/сценариев/брифа/провайдеров, все REST-вызовы и форматтеры.
- **Страницы** (`src/pages/`): `Home` (реальные последние звонки + прогресс из API),
  `Clients` (поиск, CRUD, «Позвонить», «Заметки»), `Notes` (CRUD + фильтр по клиенту),
  `Prep` (бриф с RAG), `Training` (сценарии → звонок с `script_id`), `Analytics`
  (история + детали: навыки, метрики, транскрипт), `Progress` (KPI, навыки, динамика).
  `App.tsx` хранит `CallParams` (`script_id`/`client_id`/`client_name`) и передаёт их
  в `POST /call/start`.
- **Tauri 2**: окно 1400×900, `alwaysOnTop: true` (заголовок поверх звонка), devUrl :5173.
- **Zustand** (`src/store/copilotStore.ts`): два слайса транскрипта (`recentSegments`
  ограничены `RECENT_LIMIT=40`, `fullHistory` растёт), hint-жизненный цикл `draft/final/stale`
  (+`staleCount`), очередь, `miniMode`, `connected`, зеркало настроек.
- **Прогрессивная карта скрипта** (`src/graph/ScriptGraph.tsx`, React Flow): пройденный
  trail не двигается; на текущем узле рисуются варианты-«опции» (edge рисует себя SVG-
  анимацией, карточки появляются, заголовок печатается посимвольно, 42 мс/символ);
  невыбранные опции прошлого шага растворяются (~900 мс) и уходят; камера «плывёт»
  (`setCenter`, 1400 мс) к фронтиру. Позиции назначаются один раз, Dagre не нужен.
  Активный узел: `session.snapshot` → entry_node; далее **только `hint.final`**.
- **Карточка подсказки** (`HintView.tsx`): бейдж черновик/финал/устарела, exact-фраза,
  буллеты, узел, уверенность, latency, счётчик stale; memo по идентичности объекта.
- **Настройки** (`SettingsPanel.tsx`): провайдер подсказок (mock/giga/groq), STT-провайдер
  и движок, прокси, аудиоустройства; секреты — отдельные поля «→ Credential Manager», уходят
  в `POST /api/v1/secret`; не-секретные — `POST /api/v1/settings`. Экран «Настройки» также
  показывает статус провайдеров и RAG (`GET /api/v1/providers`).
- **Мини-режим**: переключение класса `app--mini` (визуальная компактность поверх звонка).
- **Стили страниц**: `src/styles/pages.css` (таблицы, формы, KPI, бары, тренд).

## 10. Контракты (`packages/contracts`)

Общие TS-типы всех событий (`session.snapshot`, `transcript.append`, `hint.draft`,
`hint.final`, `hint.stale`, `queue.status`), `HintPayload`, `QueueStatus`, `LatencyReport`,
`CompiledScript`. Бэкенд раздаёт их из Pydantic-моделей (`app/models/domain.py`).
REST-типы CRM/истории живут в `apps/desktop/src/lib/api.ts` (зеркалят `crm.py`).

## 11. Известные границы реализации (осознанные упрощения)

- Сессии in-memory; ревизии, очередь и каллбэки живут в процессе API.
- `verify_ssl=false` в GigaChat/Salute — **явная локальная опция** (`secrets/keys.json`);
  продакшн — `verify_ssl: true` + `ca_cert_path` (CA-bundle вместо выключенной проверки).
- STT-провайдер и движок переключаются в UI/`/settings`, но применяются к **следующей**
  CallSession (текущий звонок не пересоздаётся); hint-провайдер ведёт себя так же.
- CRM/история — один процесс и один SQLite-файл; нет синхронизации между машинами.
- Скоринг детерминированный (эвристики), без LLM-разбора смысла реплик.
