"""FULL realistic call E2E: sim dialog (TTS) -> real Groq STT -> backchannel
filter -> real GigaChat-2 hints -> WS events. Prints transcript + hints."""
import asyncio
import json
import sys
import urllib.request

import websockets

BASE = "http://127.0.0.1:8420/api/v1"


async def main() -> int:
    call = json.loads(urllib.request.urlopen(
        urllib.request.Request(f"{BASE}/call/start", method="POST")).read())
    print(f"call {call['call_id'][:8]}")

    transcript, hints = [], []
    async with websockets.connect(call["ws_url"]) as ws:
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=180)
            except (asyncio.TimeoutError, Exception) as e:
                print("ws closed:", repr(e)[:80])
                break
            evt = json.loads(raw)
            t = evt["type"]
            if t == "transcript.append":
                for s in evt["payload"]["segments"]:
                    transcript.append((s["speaker"], s["text"]))
                    print(f"  [STT] {s['speaker']}: {s['text']}")
            elif t == "hint.final":
                p = evt["payload"]
                hints.append((p["script_node_id"], p["body"]))
                print(f"  [HINT] node={p['script_node_id']} :: {p['body'][:110]}")
                if p["script_node_id"] in ("close_demo", "close_trial", "close_quote", None):
                    break
            if t == "transcript.append" and evt["revision"] >= 13:
                break

    manager_lines = sum(1 for sp, _ in transcript if sp == "agent")
    client_lines = sum(1 for sp, _ in transcript if sp == "customer")
    bc_like = sum(1 for _, txt in transcript if txt.strip().lower() in ("угу", "ага", "да-да", "угу.", "ага."))
    print(f"\nSUMMARY: manager={manager_lines} client={client_lines} "
          f"backchannel_leaked={bc_like} hints_final={len(hints)}")
    if bc_like == 0:
        print("ACCEPTANCE: no backchannel reached GigaChat-completable transcript ✅")
    return 0


sys.exit(asyncio.run(main()))
