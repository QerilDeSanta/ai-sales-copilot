# Конфигурация — AI Sales Copilot

Все переменные окружения имеют префикс `COPILOT_` (pydantic-settings, `core/config.py`,
`.env` читается из каталога `services/api`). Пример готового файла — `services/api/.env.example`.
Секреты (ключи моделей) через переменные окружения **не передаются** — только
Windows Credential Manager (приоритет) или `secrets/keys.json`.

Обозначения: **prod** — подходит для продакшена; **local** — только локальная разработка/демо.

## Переменные окружения (COPILOT_*)

| Переменная | По умолчанию | Назначение | Режим |
|---|---|---|---|
| `APP_NAME` | `ai-sales-copilot` | имя сервиса (заголовок FastAPI) | local |
| `VERSION` | `0.1.0` | версия сервиса | local |
| `API_PORT` | `8420` | порт HTTP/WS | both |
| `HOST` | `127.0.0.1` | привязка (только loopback) | both |
| `JWT_SECRET` | `dev-secret-change-me` | секрет подписи JWT — **сменить в проде** | prod (обяз.) |
| `JWT_ALGORITHM` | `HS256` | алгоритм JWT | prod |
| `JWT_EXPIRE_SECONDS` | `3600` | время жизни токена WS | prod |
| `STT_PROVIDER` | `mock` | `mock` \| `whisper` \| `salute` \| `groq` | both |
| `HINT_PROVIDER` | `mock` | `mock` \| `giga` \| `groq` (переопределяется UI-настройками) | both |
| `RAG_ENABLED` | `true` | вкл/выкл RAG-инъекции в подсказки | both |
| `RAG_BACKEND` | `local` | `local` \| `disabled` | local |
| `QDRANT_PATH` | `""` → `%LOCALAPPDATA%/ai-sales-copilot/qdrant` | путь файловой БД Qdrant Local | local |
| `KB_REVISION` | `v1` | суффикс коллекции `kb_{revision}`; ребилд = бамп | both |
| `RAG_COLLECTION_PREFIX` | `kb` | префикс коллекции | local |
| `FASTEMBED_MODEL` | `intfloat/multilingual-e5-small` | модель эмбеддингов | both |
| `FASTEMBED_DIM` | `384` | размерность векторов | both |
| `FASTEMBED_PINNED_VERSION` | `0.7.3` | пин версии fastembed | local |
| `RAG_HF_ENDPOINT` | `""` | зеркало HuggingFace (напр. `https://hf-mirror.com`) | local |
| `RAG_HF_CACHE` | `""` | свой `HF_HOME` для весов модели | local |
| `RAG_MODEL_DIR` | `""` | локальная копия ONNX-модели (без сети) | local |
| `RAG_CHUNK_TARGET_CHARS` | `900` | целевой размер чанка (индексация) | both |
| `RAG_CHUNK_OVERLAP_CHARS` | `150` | перекрытие чанков | both |
| `RAG_TOP_K` | `3` | максимум чанков в контексте (жёсткое требование ≤ 3) | both |
| `RAG_OVERFETCH` | `12` | сколько тянем из Qdrant до дедупа | both |
| `RAG_CACHE_MAXSIZE` | `128` | размер LRU-кэша retrieval | both |
| `RAG_WARMUP` | `true` | прогрев embedding одним запросом на старте | both |
| `RAG_EXECUTOR_WORKERS` | `2` | CPU-executor для ONNX/Qdrant | local |
| `RAG_BENCH_BUDGET_MS` | `250` | целевой бюджет тёплого retrieval (бенчмарк) | local |
| `DEMO_DIR` | `""` → `<repo>/services/api/demo` | каталог demo/prebuilt | local |
| `PROXY_URL` | `""` | HTTP(S)-прокси внешних API (GigaChat/Groq/HF) | both (редакт. в UI) |
| `AUDIO_INPUT_DEVICE_ID` | `""` | микрофон (можно задать через UI-настройки) | local |
| `AUDIO_LOOPBACK_DEVICE_ID` | `""` | выходной устройство WASAPI-loopback (клиент) | local |
| `STT_GROQ_MODEL` | `whisper-large-v3-turbo` | модель Groq-транскрипции | both |
| `STT_CLIENT_SILENCE_MS` | `320` | тишина для сегментации клиента (loopback) | both |
| `STT_CLIENT_MAX_SEG_MS` | `4000` | макс. сегмент клиента (4 с) | both |
| `STT_MANAGER_SILENCE_MS` | `500` | тишина для сегментации менеджера (микрофон) | both |
| `STT_MANAGER_MAX_SEG_MS` | `7000` | макс. сегмент менеджера (7 с) | both |
| `STT_VAD_START_THRESH` | `0.5` | порог начала речи Silero | both |
| `STT_VAD_END_THRESH` | `0.42` | порог конца речи Silero | both |
| `STT_BACKCHANNEL_MIN_MS` | `900` | короткие междометия («угу») короче — дропаются | both |
| `STT_RPM_INITIAL` | `20` | стартовый RPM-лимит Groq STT | prod |
| `STT_RPM_MIN` | `2` | нижняя граница адаптивного RPM | prod |
| `STT_RPM_MAX` | `30` | верхняя граница адаптивного RPM | prod |
| `STT_MERGE_GAP_MS` | `80` | тишина между склеенными сегментами backlog | both |
| `STT_MANAGER_MAX_WAIT_MS` | `1200` | антаголодный гейт менеджер-батча | both |
| `STT_MAX_ATTEMPTS` | `4` | ретраев на 429 до дропа (без retry-storm) | prod |
| `STT_SIM_CLIENT` | `""` | путь к FLAC/WAV клиент-канала (симуляция) | local |
| `STT_SIM_MANAGER` | `""` | путь к FLAC/WAV менеджер-канала | local |
| `STT_SIM_SPEED` | `1.0` | множитель скорости симуляции | local |
| `GIGACHAT_USE_FUNCTION_CALLING` | `false` | Function Calling как альтернативный формат (всё равно 1 вызов) | local |
| `MOCK_STT_CHUNK_MS` | `1200` | темп mock-STT | local |
| `MOCK_HINT_DELAY_MS` | `600` | задержка mock-подсказок | local |
| `CORS_ORIGINS` | localhost:5173 ×2, `tauri://localhost` | permitted origins (loopback only) | both |

Примечания:
- `STT_PROVIDER` в комментарии `config.py` перечислен как «mock|whisper|salute», но фабрика
  (`providers/factory.py`) реально поддерживает и `groq` — комментарий в коде устарел,
  актуальный список указан в таблице выше.
- `HINT_PROVIDER`, `PROXY_URL`, аудиоустройства можно менять на живом сервере через
  `POST /api/v1/settings` (панель настроек UI); они сохраняются в
  `services/api/secrets/settings.json` и восстанавливаются при старте (`apply_persisted`).

## Секреты: `secrets/keys.json`

Файл исключён из git (`.gitignore`); заполните по образцу (файл в репозитории уже
содержит тестовые значения или пустые поля). **Приоритет разрешения**: Windows Credential
Manager (keyring) → `keys.json`. Править ключи из UI тоже можно — они уходят в Credential
Manager, `keys.json` остаётся дев-фолбэком для машин без keyring.

### Секция `gigachat`
| Поле | По умолчанию | Комментарий |
|---|---|---|
| `client_id` / `client_secret` | `""` | ключи OAuth (или через Credential Manager `gigachat:client_id/secret`) |
| `scope` | `GIGACHAT_API_PERS` | персональный freemium |
| `model` | `GigaChat-2` | модель подсказок |
| `auth_url` | `https://ngw.devices.sberbank.ru:9443/api/v2/oauth` | OAuth-эндпоинт |
| `base_url` | `https://gigachat.devices.sberbank.ru/api/v1` | API |
| `verify_ssl` | `false` | ⚠ **LOCAL-ONLY**: выключенная проверка TLS допустима только локально |
| `ca_cert_path` | `""` | ⚠ **продакшн-путь**: CA-bundle для SDK (`ca_bundle_file`) вместо `verify_ssl:false` |
| `timeout_seconds` | `30` | таймаут вызова |
| `max_transcript_segments` | `12` | ограничение истории в контексте |

### Секция `salute_speech` (STT SaluteSpeech)
`client_id`, `client_secret`, `scope` (`SALUTE_SPEECH_PERS`), `language` (`ru-RU`),
`oauth_url`, `recognize_url` (`https://smartspeech.sber.ru/rest/v1/speech:recognize`),
`verify_ssl` (лок. `false`), `ca_cert_path` (прод), `chunk_seconds` (3.0),
`silence_rms_threshold` (0.004).

### Секция `whisper` (локальный STT)
`model_size` (`small` в коде; в локальном файле-примере `tiny`), `device` (`cpu`),
`compute_type` (`int8`), `language` (`ru`), `chunk_seconds` (2.0),
`silence_rms_threshold` (0.004).

### Groq
Отдельной секции в `keys.json` **нет и быть не должно по соображениям безопасности**:
ключ Groq хранится только в Credential Manager (`groq:api_key`, вводится в панели
настроек UI). При недоступном keyring сервер вернёт `ok:false` и ключ не сохранится.
