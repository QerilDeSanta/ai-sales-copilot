"""E2E: полный звонок через WebSocket — знания RAG появляются в подсказках."""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import websockets

BASE = "http://127.0.0.1:8420/api/v1"


async def main() -> int:
    import urllib.request

    call = json.loads(urllib.request.urlopen(
        urllib.request.Request(f"{BASE}/call/start", method="POST")).read())
    print(f"call {call['call_id'][:8]}")

    seen_knowledge = False
    hint_states = []
    async with websockets.connect(call["ws_url"]) as ws:
        events = 0
        non_draft = 0
        while events < 40 and non_draft < 20:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=25)
            except (asyncio.TimeoutError, Exception) as e:
                print("ws closed:", repr(e))
                break
            events += 1
            evt = json.loads(raw)
            t = evt["type"]
            if t == "hint.draft":
                continue  # drafts don't count toward progress
            non_draft += 1
            if t == "hint.final":
                p = evt["payload"]
                has_rag = "Knowledge (RAG)" in p["body"]
                hint_states.append((evt["revision"], p["script_node_id"], has_rag))
                if has_rag:
                    seen_knowledge = True
            if t == "transcript.append" and evt["revision"] > 12:
                break
        print(f"events received: {events}")

    node_ids = [n for _, n, _ in hint_states]
    rag_flags = [r for _, _, r in hint_states]
    with_rag = sum(rag_flags)
    without = len(rag_flags) - with_rag
    print(f"hints: {len(hint_states)} | nodes: {node_ids}")
    print(f"hints with knowledge: {with_rag} | without (opening/close/no-node): {without}")

    # Expectations: nodes with categories got knowledge; nodes w/o did not.
    node_cats = {
        "opening_1": False,
        "disc_smb": True, "disc_ent": True, "disc_qual": True,
        "pains_price": True, "pains_process": True, "pains_tools": True,
        "pitch_smb": True, "pitch_ent": True, "demo_20": True,
        "obj_price": True, "obj_authority": True, "obj_timing": True, "obj_need": True,
        "resp_price": True, "resp_timing": True, "resp_need": True,
        "close_demo": False, "close_trial": False, "close_quote": False,
    }
    ok = all((r == node_cats.get(n, False)) or (n is None and not r) for _, n, r in hint_states)
    assert seen_knowledge, "RAG knowledge never reached a hint"
    assert ok, f"RAG must appear only for nodes with knowledge_categories: {hint_states}"
    print("E2E PASSED: knowledge flows only for RAG-enabled nodes")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
