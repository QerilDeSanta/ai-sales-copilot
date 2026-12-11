"""Script compilation: build immutable CompiledScript from raw dict."""

from __future__ import annotations

from app.engines.labels import node_type_ru
from app.models.domain import CompiledScript, ScriptNode, ScriptEdge, ScriptNodeType


def _build_node_schema(node_type: ScriptNodeType, node_id: str) -> dict:
    """Prebuilt JSON Schema for each node -- validates node-local runtime data."""
    base = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://copilot.local/schema/node/{node_id}",
        "title": f"Узел: {node_type_ru(node_type)}",
        "type": "object",
    }
    if node_type == ScriptNodeType.DISCOVERY:
        base["properties"] = {
            "discovery_questions": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            },
            "pain_signals": {"type": "array", "items": {"type": "string"}},
        }
        base["required"] = ["discovery_questions"]
    elif node_type == ScriptNodeType.PITCH:
        base["properties"] = {
            "value_props": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            },
            "proof_points": {"type": "array", "items": {"type": "string"}},
        }
        base["required"] = ["value_props"]
    elif node_type == ScriptNodeType.OBJECTION:
        base["properties"] = {
            "objection_type": {
                "type": "string",
                "enum": ["price", "timing", "authority", "need"],
            },
            "responses": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        }
        base["required"] = ["objection_type", "responses"]
    elif node_type == ScriptNodeType.CLOSE:
        base["properties"] = {
            "closing_question": {"type": "string"},
            "fallback_action": {"type": "string"},
        }
        base["required"] = ["closing_question"]
    else:  # opening
        base["properties"] = {
            "greeting": {"type": "string"},
            "agenda": {"type": "string"},
        }
        base["required"] = ["greeting"]
    return base


def compile_script(raw: dict) -> CompiledScript:
    """Compile raw script dict into immutable CompiledScript with prebuilt schemas."""
    nodes: dict[str, ScriptNode] = {}
    for n in raw["nodes"]:
        node_type = ScriptNodeType(n["type"])
        nodes[n["id"]] = ScriptNode(
            id=n["id"],
            type=node_type,
            title=n["title"],
            body=n["body"],
            outgoing_edges=n.get("outgoing_edges", []),
            input_schema=_build_node_schema(node_type, n["id"]),
            knowledge_categories=n.get("knowledge_categories", []),
        )

    edges: dict[str, ScriptEdge] = {}
    for e in raw.get("edges", []):
        edges[e["id"]] = ScriptEdge(
            id=e["id"],
            from_node=e["from_node"],
            to_node=e["to_node"],
            condition=e.get("condition"),
        )

    return CompiledScript(
        script_id=raw["script_id"],
        name=raw["name"],
        version=raw["version"],
        nodes=nodes,
        edges=edges,
        entry_node=raw["entry_node"],
    )
