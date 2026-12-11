"""Seed script data into the compiled script store."""

import json
import sys
sys.path.insert(0, ".")

from app.engines.script_engine import compile_script

DEFAULT_SCRIPT_RAW = {
    "script_id": "default",
    "name": "SaaS Discovery Call",
    "version": "1.0.0",
    "entry_node": "opening_1",
    "nodes": [
        {"id": "opening_1", "type": "opening", "title": "Приветствие",
         "body": "Поприветствуйте и озвучьте повестку.",
         "outgoing_edges": ["e_open_disc"], "knowledge_categories": []},
        {"id": "discovery_1", "type": "discovery", "title": "Выявление потребностей",
         "body": "Задайте 3 открытых вопроса.",
         "outgoing_edges": ["e_disc_pitch"], "knowledge_categories": ["discovery", "playbook"]},
        {"id": "pitch_1", "type": "pitch", "title": "Презентация ценности",
         "body": "Свяжите ценности с болями.",
         "outgoing_edges": ["e_pitch_close"], "knowledge_categories": ["pricing", "faq"]},
        {"id": "close_1", "type": "close", "title": "Закрытие",
         "body": "Предложите следующий шаг.",
         "outgoing_edges": [], "knowledge_categories": []},
    ],
    "edges": [
        {"id": "e_open_disc", "from_node": "opening_1", "to_node": "discovery_1",
         "condition": "greeting_done"},
        {"id": "e_disc_pitch", "from_node": "discovery_1", "to_node": "pitch_1",
         "condition": "pains >= 2"},
        {"id": "e_pitch_close", "from_node": "pitch_1", "to_node": "close_1",
         "condition": "interest_confirmed"},
    ],
}

if __name__ == "__main__":
    compiled = compile_script(DEFAULT_SCRIPT_RAW)
    print(json.dumps(compiled.model_dump(mode="json"), indent=2, ensure_ascii=False))
    print(f"\n✅ Compiled script '{compiled.name}' v{compiled.version}: "
          f"{len(compiled.nodes)} nodes, {len(compiled.edges)} edges")
    for nid, node in compiled.nodes.items():
        keys = list(node.input_schema.get("properties", {}).keys())
        print(f"  Node {nid}: schema keys = {keys}")
