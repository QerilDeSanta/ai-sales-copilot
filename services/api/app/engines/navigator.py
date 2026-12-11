"""Deterministic script navigation.

The hint engine must know WHERE in the sales script the conversation is.
Relying on "how many lines were said" is meaningless: a call can jump from
discovery straight to an objection. This navigator walks the compiled graph
using the customer's own words against each edge's Russian condition text,
which keeps the hint anchored to the current stage instead of guessing.
"""

from __future__ import annotations

import re

from app.models.domain import CompiledScript, TranscriptSegment

_STOP = {
    "если",
    "или",
    "что",
    "как",
    "для",
    "при",
    "над",
    "под",
    "без",
    "уже",
    "есть",
    "нет",
    "это",
    "его",
    "она",
    "они",
    "все",
    "всё",
    "так",
    "тоже",
    "очень",
    "более",
    "менее",
    "когда",
    "чтобы",
    "потому",
    "тогда",
    "также",
    "клиент",
    "клиента",
    "команда",
    "команды",
}
_WORD = re.compile(r"[а-яёa-z0-9]+", re.I)

# Customer signals -> script node. Ordered: the most specific first, because
# these are the moments a sales copilot must react to immediately.
SIGNALS: list[tuple[re.Pattern[str], str]] = [
    # money objections
    (re.compile(r"\bдорог|дороже|переплат|не окуп|слишком мног"), "obj_price"),
    (re.compile(r"\bбюджет|денег нет|нет средств|финансирован"), "obj_price"),
    # timing
    (
        re.compile(r"\bне сейчас|позже|потом|в следующем (году|квартале)|не до этого"),
        "obj_timing",
    ),
    # authority (specific words only: "согласуют" alone is not an LPR signal)
    (
        re.compile(
            r"\bруководств|директор|утвержд|решени[ея] принима|принимает решени"
        ),
        "obj_authority",
    ),
    # "we already have it"
    (
        re.compile(
            r"\bи так работает|уже есть|уже используем|справляемся сами|не нужно"
        ),
        "obj_need",
    ),
    # pains
    (
        re.compile(r"\bцикл|месяц(а|ев)?\b.*(сделк|соглас)|долго соглас|затягива"),
        "pains_process",
    ),
    (
        re.compile(r"\bтаблиц|excel|crm|интеграц|разрознен|вручную|руками"),
        "pains_tools",
    ),
    (re.compile(r"\bдорого.*лид|потерян|теряем лид|не доходит до"), "pains_price"),
]


def _stems(text: str) -> set[str]:
    """Crude Russian stemming: first 5 letters of significant words."""
    out = set()
    for raw in _WORD.findall(text.lower()):
        if len(raw) < 4 or raw in _STOP:
            continue
        out.add(raw[:5])
    return out


def match_score(condition: str | None, text_stems: set[str]) -> int:
    """How many significant stems of the edge condition the speech contains."""
    if not condition:
        return 0
    return len(_stems(condition) & text_stems)


def next_node_id(
    script: CompiledScript,
    current_id: str | None,
    transcript: list[TranscriptSegment],
    min_score: int = 1,
) -> str:
    """Pick the script node the conversation has moved to.

    Priority:
    1. a clear signal in what the customer just said (price, timing,
       authority, need, tools, process) -- that is what a sales copilot must
       react to;
    2. otherwise the edge-condition overlap from the current node;
    3. otherwise stay put.
    """
    if current_id not in script.nodes:
        return script.entry_node

    customer_text = " ".join(
        s.text for s in transcript[-3:] if s.speaker.value == "customer"
    ).lower()

    if customer_text:
        for pattern, target in SIGNALS:
            if target in script.nodes and pattern.search(customer_text):
                # never jump backwards to a node already left behind
                if target != current_id:
                    return target

    node = script.nodes[current_id]
    if not node.outgoing_edges:
        return current_id

    stems = _stems(customer_text)
    if not stems:
        return current_id

    best_id, best_score = current_id, 0
    for edge_id in node.outgoing_edges:
        edge = script.edges.get(edge_id)
        if edge is None or edge.to_node not in script.nodes:
            continue
        score = match_score(edge.condition, stems)
        if score > best_score:
            best_id, best_score = edge.to_node, score

    return best_id if best_score >= min_score else current_id


def walk(
    script: CompiledScript,
    visited: list[str],
    transcript: list[TranscriptSegment],
) -> str:
    """Follow the conversation from the last visited node (may advance once)."""
    current = visited[-1] if visited else script.entry_node
    return next_node_id(script, current, transcript)
