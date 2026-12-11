"""Deterministic call scoring from a transcript + visited script nodes.

No LLM required: every metric is computed from observable signals so the
Progress/Analytics screens work offline and reproducibly.

Metrics:
  talk_ratio        share of characters spoken by the agent (ideal 35-55%)
  questions         open questions asked by the agent (count + '?' density)
  discovery_depth   how many discovery nodes were reached
  objection_handling objection nodes reached and recovered from
  closing           reached a close node
  engagement        average customer reply length (proxy for interest)

Each skill is 0..100; `overall` is a weighted average.
"""

from __future__ import annotations

import re
from typing import Iterable

from app.models.domain import CompiledScript, Speaker, TranscriptSegment

_QUESTION_WORDS = (
    "как", "что", "почему", "зачем", "когда", "сколько", "какой", "какая",
    "какие", "где", "кто", "расскажите", "опишите", "уточните",
)


def _chars(text: str) -> int:
    return len(re.sub(r"\s+", "", text or ""))


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _agent_text(transcript: list[TranscriptSegment]) -> str:
    return " ".join(s.text for s in transcript if s.speaker == Speaker.AGENT)


def _customer_segments(transcript: list[TranscriptSegment]) -> list[TranscriptSegment]:
    return [s for s in transcript if s.speaker == Speaker.CUSTOMER]


def count_questions(transcript: list[TranscriptSegment]) -> int:
    """Count questions asked by the agent (a '?' or a question word at start)."""
    n = 0
    for s in transcript:
        if s.speaker != Speaker.AGENT:
            continue
        text = s.text.strip().lower()
        if not text:
            continue
        if "?" in text:
            n += 1
            continue
        first = text.split()[0] if text.split() else ""
        if first in _QUESTION_WORDS:
            n += 1
    return n


def score_call(
    transcript: list[TranscriptSegment],
    script: CompiledScript,
    visited_nodes: Iterable[str] | None = None,
) -> dict:
    """Return {'overall', 'skills', 'metrics', 'summary'}."""
    visited = list(visited_nodes or [])
    visited_set = set(visited)

    agent_chars = sum(_chars(s.text) for s in transcript if s.speaker == Speaker.AGENT)
    customer_chars = sum(_chars(s.text) for s in transcript if s.speaker == Speaker.CUSTOMER)
    total_chars = agent_chars + customer_chars
    talk_ratio = (agent_chars / total_chars) if total_chars else 0.0

    # talk ratio: peak at 45%, full marks 35-55%, linear falloff outside
    if 0.35 <= talk_ratio <= 0.55:
        talk_score = 100.0
    elif talk_ratio < 0.35:
        talk_score = _clamp(talk_ratio / 0.35 * 100)
    else:
        talk_score = _clamp((1.0 - talk_ratio) / 0.45 * 100)

    questions = count_questions(transcript)
    # 6+ questions across a call = full marks
    questions_score = _clamp(questions / 6 * 100)

    discovery_nodes = {nid for nid, n in script.nodes.items() if n.type.value == "discovery"}
    discovery_reached = len(discovery_nodes & visited_set)
    discovery_score = _clamp(
        (discovery_reached / max(1, min(len(discovery_nodes), 4))) * 100
    )

    objection_nodes = {nid for nid, n in script.nodes.items() if n.type.value == "objection"}
    objection_reached = len(objection_nodes & visited_set)
    objection_score = _clamp((objection_reached / max(1, min(len(objection_nodes), 3))) * 100)

    close_nodes = {nid for nid, n in script.nodes.items() if n.type.value == "close"}
    close_reached = bool(close_nodes & visited_set)
    closing_score = 100.0 if close_reached else 30.0 if objection_reached else 0.0

    cust = _customer_segments(transcript)
    avg_cust_len = (sum(_chars(s.text) for s in cust) / len(cust)) if cust else 0.0
    # engaged customer replies are >= ~40 chars on average
    engagement_score = _clamp(avg_cust_len / 40 * 100)

    skills = {
        "talk_balance": round(talk_score, 1),
        "questions": round(questions_score, 1),
        "discovery": round(discovery_score, 1),
        "objections": round(objection_score, 1),
        "closing": round(closing_score, 1),
        "engagement": round(engagement_score, 1),
    }

    weights = {
        "talk_balance": 0.15,
        "questions": 0.20,
        "discovery": 0.20,
        "objections": 0.15,
        "closing": 0.20,
        "engagement": 0.10,
    }
    overall = round(sum(skills[k] * weights[k] for k in weights), 1)

    metrics = {
        "talk_ratio": round(talk_ratio, 3),
        "agent_chars": agent_chars,
        "customer_chars": customer_chars,
        "questions": questions,
        "segments": len(transcript),
        "discovery_nodes": discovery_reached,
        "objection_nodes": objection_reached,
        "reached_close": close_reached,
        "avg_customer_reply_chars": round(avg_cust_len, 1),
    }

    return {
        "overall": overall,
        "skills": skills,
        "metrics": metrics,
        "summary": _summary(overall, skills, metrics),
    }


def _summary(overall: float, skills: dict, metrics: dict) -> str:
    parts: list[str] = []
    if overall >= 80:
        parts.append("Сильный разговор.")
    elif overall >= 60:
        parts.append("Уверенный разговор с точками роста.")
    else:
        parts.append("Есть заметные зоны для развития.")

    if skills["questions"] < 50:
        parts.append("Мало открытых вопросов — задавайте больше.")
    if skills["discovery"] < 50:
        parts.append("Discovery прошёл поверхностно.")
    if skills["objections"] < 50 and metrics["objection_nodes"] == 0:
        parts.append("Возражения почти не отрабатывались.")
    if not metrics["reached_close"]:
        parts.append("Разговор не дошёл до закрытия.")
    if metrics["talk_ratio"] > 0.6:
        parts.append("Слишком много говорил менеджер — дайте клиенту слово.")
    if metrics["talk_ratio"] < 0.25 and metrics["segments"] > 4:
        parts.append("Менеджер почти не говорил — ведите разговор активнее.")
    return " ".join(parts)
