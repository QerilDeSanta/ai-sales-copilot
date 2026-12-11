"""MockStt -- deterministic mock speech-to-text provider."""

from __future__ import annotations

import asyncio
import time
from typing import AsyncIterator

from app.models.domain import TranscriptSegment, Speaker
from app.core.config import settings


class MockStt:
    """Emits a scripted conversation in chunks, simulating real-time STT."""

    MOCK_CONVERSATION: list[tuple[Speaker, str]] = [
        (Speaker.AGENT, "Здравствуйте, меня зовут Анна, я представляю CloudFlow."),
        (Speaker.CUSTOMER, "Да, слушаю вас."),
        (Speaker.AGENT, "Мы помогаем командам продаж сокращать цикл сделки. Подскажите, сколько сейчас занимает у вас закрытие?"),
        (Speaker.CUSTOMER, "Около трёх месяцев, иногда дольше."),
        (Speaker.AGENT, "Понимаю. А что сейчас больше всего тормозит процесс на этапе переговоров?"),
        (Speaker.CUSTOMER, "Согласование с финансовым директором, он очень занятой."),
        (Speaker.AGENT, "Знакомая ситуация. Наши клиенты сократили этот этап на 40% за счёт автоматических брифов для ЛПР."),
        (Speaker.CUSTOMER, "Интересно. А сколько это стоит?"),
        (Speaker.AGENT, "Зависит от размера команды. Давайте я покажу расчёт на вашем примере -- у вас сколько менеджеров?"),
        (Speaker.CUSTOMER, "Пять человек в отделе."),
        (Speaker.AGENT, "Отлично, для пяти человек это 12 тысяч в месяц. Готовы посмотреть демо на этой неделе?"),
        (Speaker.CUSTOMER, "Да, давайте в четверг."),
        (Speaker.AGENT, "Договорились, четверг в 15:00. Пришлю приглашение. Хорошего дня!"),
    ]

    def __init__(self) -> None:
        self._chunk_ms = settings.mock_stt_chunk_ms

    async def stream(self, call_id: str) -> AsyncIterator[list[TranscriptSegment]]:
        base = time.monotonic()
        for i, (speaker, text) in enumerate(self.MOCK_CONVERSATION):
            await asyncio.sleep(self._chunk_ms / 1000.0)
            now_ms = int((time.monotonic() - base) * 1000)
            seg = TranscriptSegment(
                segment_seq=i,
                speaker=speaker,
                text=text,
                start_ms=max(0, now_ms - self._chunk_ms),
                end_ms=now_ms,
                confidence=0.92 + (i % 3) * 0.02,
            )
            yield [seg]
