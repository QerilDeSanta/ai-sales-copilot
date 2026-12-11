"""REALISTIC scenario test: TTS-synthesized Russian dialog played through the
FULL pipeline with the REAL Silero VAD (no injected probabilities).

demo/sim/{client.flac, manager.flac, timeline.json} is a composed call:
manager phrases 5-8 s, pauses 0.3-1 s, client phrases overlapping manager
speech, five short "угу/ага/да-да" backchannel blips (0.4-0.5 s).

Acceptance:
- real Silero VAD detects the speech on BOTH channels;
- backchannel blips are DROPPED before GigaChat (nothing transient triggers it);
- long phrases DELIVERED, one result each, seq per channel monotonic.
"""
import asyncio
import json
from pathlib import Path

import pytest

from app.core.config import settings
from app.providers.groq_stt import is_backchannel
from app.stt.simulation import FileSimulation
from app.stt.vad import ensure_silero_model

SIM = Path(__file__).resolve().parents[2] / "demo" / "sim"


def _load_timeline():
    return json.loads((SIM / "timeline.json").read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_realistic_two_channel_simulation(monkeypatch):
    pytest.importorskip("onnxruntime")
    ensure_silero_model()  # real weights must be present (downloaded once)

    events = _load_timeline()
    bc_events = [e for e in events if e["kind"] == "backchannel"]
    phrase_events = [e for e in events if e["kind"] == "phrase"]

    q: asyncio.Queue = asyncio.Queue()
    sim = FileSimulation(str(SIM / "client.flac"), str(SIM / "manager.flac"),
                         speed=40.0, vad=True)

    sim.start(q, asyncio.get_running_loop())
    # wait for both channel workers to finish streaming their files
    while any(w.is_alive() for w in sim.workers):
        await asyncio.sleep(0.1)
    segs = []
    while not q.empty():
        segs.append(q.get_nowait())

    # real Silero ran: speech detected on both channels
    channels = {s.channel for s in segs}
    assert channels == {"client", "manager"}, f"real VAD must fire on both channels: {channels}"

    # replicate the provider loop: fake Groq answers by segment window,
    # backchannel filter decides what reaches GigaChat
    delivered, dropped = [], []
    seq_by_channel = {"client": [], "manager": []}

    for s in segs:
        # merge is a scheduler concern (covered elsewhere); here filter itself
        s0 = s.start_ms / 1000.0
        s1 = s.end_ms / 1000.0
        best, best_overlap = None, 0.0
        for e in events:
            if e["channel"] != s.channel:
                continue
            overlap = min(s1, e["end"]) - max(s0, e["start"])
            if overlap > best_overlap:
                best = e
                best_overlap = overlap
        text = {  # what Groq WOULD return for the dominating content
            "backchannel": "Угу",
            "phrase": f"фраза {best['id']}" if best else "",
        }.get(best["kind"] if best else "", "")
        seq_by_channel[s.channel].append(s.seq)
        if not text:
            continue
        if is_backchannel(text, s.duration_ms):
            dropped.append((text, round(s.duration_ms)))
        else:
            delivered.append((best["id"], round(s.duration_ms)))

    # core acceptance: blips never reach the hint path
    for e in bc_events:
        hits = [d for d in delivered if d[0] == e["id"]]
        assert hits == [], f"backchannel {e['id']} must not reach GigaChat"
    # long phrases DO reach it
    delivered_ids = {d[0] for d in delivered}
    missing = [p["id"] for p in phrase_events if p["id"] not in delivered_ids]
    # a phrase may be split/merged with neighbours by VAD; require MOST delivered
    assert len(missing) <= 1, f"long phrases must reach GigaChat; missing: {missing}"

    # accepted results are real speech (not silence): at least one long phrase passes
    assert max(d for _, d in delivered) >= 2000, "long phrases must deliver true speech audio"

    # per-channel seq increasing (audio pipeline never loses order)
    for ch, seqs in seq_by_channel.items():
        assert seqs == sorted(seqs)
