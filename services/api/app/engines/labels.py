"""Russian labels for enum values that reach the UI.

Node types and speakers are stored as English enum values ("discovery",
"agent", ...). Everywhere they are shown to the user -- hint titles, hint
bodies, schema titles -- they must be rendered in Russian.
"""

from __future__ import annotations

from app.models.domain import ScriptNodeType, Speaker

NODE_TYPE_RU: dict[ScriptNodeType, str] = {
    ScriptNodeType.OPENING: "открытие",
    ScriptNodeType.DISCOVERY: "выявление потребностей",
    ScriptNodeType.PITCH: "презентация",
    ScriptNodeType.OBJECTION: "возражение",
    ScriptNodeType.CLOSE: "закрытие",
}

SPEAKER_RU: dict[Speaker, str] = {
    Speaker.AGENT: "Менеджер",
    Speaker.CUSTOMER: "Клиент",
}


def node_type_ru(node_type: ScriptNodeType) -> str:
    return NODE_TYPE_RU.get(node_type, node_type.value)


def node_type_ru_upper(node_type: ScriptNodeType) -> str:
    return node_type_ru(node_type).upper()


def speaker_ru(speaker: Speaker) -> str:
    return SPEAKER_RU.get(speaker, speaker.value)
