# Ключи для финальной реалистичности (Speech API / Groq)

## Вариант A — SaluteSpeech (тот же аккаунт Сбера, что и GigaChat) — РЕКОМЕНДУЮ

> ⚠️ **Доступность:** SaluteSpeech / Speech API выдаётся только **ИП и юрлицам**
> (аккаунт Сбер ID организации). **Физлицу** раздел Speech API недоступен —
> если аккаунт физлица, сразу переходите к Варианту Б (Groq) или В (локальный Whisper).

**Диагноз сейчас:** API отвечает `scope from db not fully includes consumed scope` —

учётная запись выпускает ключи только с GigaChat-скоупом; Speech API не активирован.

1. Откройте кабинет: **https://developers.sber.ru** → войдите (тот же аккаунт Сбер ID,
   в котором выпущены client_id/client_secret из `secrets/keys.json`).
2. В кабинете GigaChat API откройте ваш проект.
3. Найдите раздел **Speech API** (может называться «SaluteSpeech»/«Распознавание речи»)
   и нажмите **«Подключить» / «Активировать»** — на freemium-тарифе (PERS) активация
   бесплатна и не требует карты.
4. После активации **того же проекта**:
   - если доступ появился у текущего ключа — ничего вписывать не нужно
     (код уже подхватывает GigaChat-креды как fallback: `app/core/keys.py → salute_config()`);
   - если в кабинете Speech выдаётся **отдельный ключ** — скопируйте его
     client_id/client_secret в `secrets/keys.json`, секцию `"salute_speech"`
     (поля client_id, client_secret; scope уже стоит `SALUTE_SPEECH_PERS`).
5. Проверка из консоли (backend не нужен):
   ```powershell
   cd C:\Users\vadim.DESKTOP-GM3TMTI\Desktop\DH\ai-sales-copilot\services\api
   .venv\Scripts\python.exe scripts\debug_salute_oauth.py
   ```
   Ожидаем:`status: 200` и токен в теле. Ошибка `scope from db` — шаг 3 не выполнен.
6. Живой прогон транскрипции (3-секундный кусок manager-дорожки):
   ```powershell
   .venv\Scripts\python.exe -c "import sys, asyncio; sys.path.insert(0,'.'); import soundfile as sf
   from app.stt.salute_asr import SaluteAsrClient
   async def main():
       y, r = sf.read(r'demo\sim\manager.flac', dtype='float32')
       if y.ndim > 1: y = y.mean(axis=1)
       c = SaluteAsrClient(); print('SALUTE:', repr(await c.transcribe_pcm16k(y[int(14*16000):int(20*16000)])))
   asyncio.run(main())"
   ```
7. Полный демо-звонок с реальным распознаванием в UI:
   - `services/api/.env`:
     ```
     COPILOT_STT_PROVIDER=groq
     COPILOT_STT_ENGINE=salute
     COPILOT_STT_SIM_CLIENT=..\demo\sim\client.flac
     COPILOT_STT_SIM_MANAGER=..\demo\sim\manager.flac
     COPILOT_HINT_PROVIDER=giga
     ```
   - путь к sim-файлам указывайте абсолютный или от `services/api`.

**Квоты freemium Speech API:** ограничение на аудио/сутки — нашей 40-секундной
симуляции хватает с запасом; 429 обрабатывается автоматически (Retry-After).

## Вариант Б — Groq (если SaluteSpeech недоступен)

1. **https://console.groq.com** → войти (GitHub/Google) → **API Keys → Create API Key**
   (ключ `gsk_...`, показывается один раз).
2. В приложении: `http://localhost:5173` → **⚙ Настройки** → поле «Groq API key» →
   «Сохранить» (ключ уйдёт в Windows Credential Manager, в JSON его нет).
3. `services/api/.env`:
   ```
   COPILOT_STT_PROVIDER=groq
   COPILOT_STT_ENGINE=groq
   COPILOT_STT_SIM_CLIENT=<абс. путь>\demo\sim\client.flac
   COPILOT_STT_SIM_MANAGER=<абс. путь>\demo\sim\manager.flac
   ```
4. Перезапустить backend → «Начать звонок» → транскрипт пойдёт из Whisper-large-v3-turbo.

## Вариант В — локальный Whisper (offline, без ключей)

Полностью офлайн-движок распознавания на faster-whisper: **никаких API-ключей и
сети не нужно** (однократная загрузка весов модели с HuggingFace при первом
запуске; дальше — всё локально).

1. Установка (один раз, в venv сервиса):
   ```powershell
   cd C:\Users\vadim.DESKTOP-GM3TMTI\Desktop\DH\ai-sales-copilot\services\api
   & ".venv\Scripts\python.exe" -m pip install faster-whisper -i https://mirrors.aliyun.com/pypi/simple/
   ```
2. `services/api/.env`:
   ```
   COPILOT_STT_PROVIDER=groq
   COPILOT_STT_ENGINE=local          # синонимы: offline, faster-whisper
   COPILOT_STT_OFFLINE_MODEL=tiny    # tiny (умолчание) | base | small
   COPILOT_STT_OFFLINE_DEVICE=cpu
   COPILOT_STT_OFFLINE_COMPUTE=int8
   COPILOT_STT_SIM_CLIENT=<абс. путь>\demo\sim\client.flac
   COPILOT_STT_SIM_MANAGER=<абс. путь>\demo\sim\manager.flac
   ```
3. Перезапустить backend → «Начать звонок». В логе появится
   `[offline-whisper] model 'tiny' ready ...` — модель загружена.

**Размер модели vs память (RAM на CPU, int8):**

| Модель | RAM | Качество |
|---|---|---|
| `tiny` (по умолчанию) | ~300 МБ | минимальное, подойдёт для демо |
| `base` | ~500 МБ | терпимое |
| `small` | ~1 ГБ | заметно лучше, медленнее |

Первый запуск скачивает весы модели (~75 МБ для `tiny`) в кэш HuggingFace;
если сети нет — движок упадёт с ошибкой загрузки (тесты в этом случае
пропускаются, а не падают).

## Что ГДЕ хранится

| Секрет | Где должен жить |
|---|---|
| GigaChat id/secret | Credential Manager (UI ⚙) или `secrets/keys.json` (fallback) |
| salute_speech id/secret | `secrets/keys.json` → секция `salute_speech` (или пусто → fallback на GigaChat) |
| Groq api_key | **только** Credential Manager (через UI), в JSON его нет |

## Безопасность (по итогам аудита)

- `verify_ssl: false` — только локально; для прода установите сертификат НУЦ
  и укажите путь в `ca_cert_path` секции `gigachat`.
- Если репо когда-нибудь уедет в git/облако — пересоздайте GigaChat-ключи
  (они сейчас лежат в keys.json в открытом виде).
