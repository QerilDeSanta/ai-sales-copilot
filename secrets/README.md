# secrets/ — ключи к моделям

Единственное место, куда вы вписываете ключи. Файл `keys.json` **не попадает в git** (см. `.gitignore`).

## Как заполнить

1. Откройте `keys.json` (или сначала скопируйте `keys.example.json` → `keys.json`).
2. Заполните секции ниже.

### GigaChat (подсказки для менеджера, модель `giga-chat-2`)

| Поле | Что вписать |
|---|---|
| `client_id` | ID клиента из личного кабинета [GigaChat API](https://developers.sber.ru/gigachat) |
| `client_secret` | Секрет клиента (вписывается только один раз, SDK сам получает токены) |
| `scope` | `GIGACHAT_API_PERS` (личный аккаунт) / `GIGACHAT_API_B2B` / `GIGACHAT_API_CORP` |
| `model` | `giga-chat-2` (можно `GigaChat-2-Max`, если подключены) |
| `verify_ssl` | `false` — если ошибка сертификата Минцифры (нужен РФ-сертификат НУЦ). Для прод лучше установить [сертификат НУЦ](https://gu-st.ru/) и поставить `true` |
| `ca_cert_path` | Путь к файлу цепочки сертификатов НУЦ (необязательно) |

### SaluteSpeech (облачное распознавание речи — без затрат ОЗУ)

Если whisper не помещается в память ПК — используйте облачный STT: аудио уходит в облако Сбера, локально работает только захват звука (~15 МБ).

| Поле | Что вписать |
|---|---|
| `client_id` | **Тот же** Client ID, что и в секции `gigachat` |
| `client_secret` | **Тот же** Client Secret |
| `scope` | `SALUTE_SPEECH_PERS` (личный тариф) |
| `verify_ssl` | `false` — если ошибка сертификата НУЦ |

Нюанс: доступ к Speech API (SaluteSpeech) включается в личном кабинете GigaChat/Salute отдельно от чат-модели. Если получаете ошибку 401/403 — проверьте, что в вашем тарифе доступен SaluteSpeech.

Включается так: `COPILOT_STT_PROVIDER=salute` (в `.env` или переменных VS/VS Code).

### Whisper (распознавание речи, локально)

Ключей не требует — модель скачивается с HuggingFace при первом запуске.

| Поле | Значение | Пояснение |
|---|---|---|
| `model_size` | `tiny` / `base` / `small` / `medium` / `large-v3` | Больше — точнее, но медленнее. `small` — разумный баланс для русского |
| `device` | `cpu` / `cuda` | `cuda` при наличии NVIDIA GPU |
| `compute_type` | `int8` / `float16` / `float32` | `int8` для CPU, `float16` для GPU |
| `language` | `ru` | Язык звонка |
| `chunk_seconds` | `2.0` | Как часто прогонять накопленное аудио через Whisper |
| `silence_rms_threshold` | `0.004` | Порог тишины: тише — не тратим время модели |

## Как включить реальные провайдеры

Переключение — переменными окружения (или через `.env` рядом с `services/api`):

```
COPILOT_STT_PROVIDER=whisper
COPILOT_HINT_PROVIDER=giga
```

Без них (по умолчанию) используются mock-провайдеры.

## Зависимости

```bash
cd services/api
pip install -e ".[whisper]"   # faster-whisper, sounddevice, numpy + базовые
```

`httpx` (для GigaChat) входит в базовые зависимости.
