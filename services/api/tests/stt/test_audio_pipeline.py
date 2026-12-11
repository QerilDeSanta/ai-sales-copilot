"""Tests: backchannel filter, FLAC round-trip, VAD state machine, 2-channel file sim."""
import asyncio
import io

import numpy as np
import pytest
import soundfile as sf

from app.core.config import settings
from app.providers.groq_stt import is_backchannel
from app.stt.flac import encode_flac16k_mono
from app.stt.vad import VADSegmenter


def monkey_channel_params(monkeypatch, client_silence=320, client_max=4000,
                          manager_silence=500, manager_max=7000):
    monkeypatch.setattr(settings, "stt_client_silence_ms", client_silence)
    monkeypatch.setattr(settings, "stt_client_max_seg_ms", client_max)
    monkeypatch.setattr(settings, "stt_manager_silence_ms", manager_silence)
    monkeypatch.setattr(settings, "stt_manager_max_seg_ms", manager_max)


# ---- backchannel filter ----

def test_exact_interjections_dropped_only_when_short():
    assert is_backchannel("Угу!", 600)
    assert is_backchannel("ага", 800)
    assert is_backchannel("м-м.", 500)
    # same interjections but LONG audio -> real speech, keep
    assert not is_backchannel("Угу!", 1500)
    # any non-exact phrase is never dropped
    assert not is_backchannel("ну давайте обсудим", 400)
    assert not is_backchannel("угу и кстати о заказе", 400)


# ---- FLAC round trip ----

def test_flac_roundtrip_16k_mono():
    t = np.arange(16000, dtype=np.float32) / 16000
    pcm = 0.2 * np.sin(2 * np.pi * 440 * t).astype(np.float32)
    blob = encode_flac16k_mono(pcm)
    assert blob[:3] == b"fLa", "FLAC magic"
    data, rate = sf.read(io.BytesIO(blob), dtype="float32")
    assert rate == 16000 and data.ndim == 1
    assert np.allclose(data, pcm, atol=1e-4), "lossless: samples survive round-trip"


# ---- VAD state machine (no ONNX: probabilities injected) ----

def frames(seg: VADSegmenter, n: int, prob: float) -> list:
    out = []
    frame = np.zeros(512, dtype=np.float32)
    for _ in range(n):
        s = seg.feed(frame, prob)
        if s:
            out.append(s)
    return out


def test_client_channel_short_silence_closes_segment(monkeypatch):
    monkey_channel_params(monkeypatch, client_silence=320)  # 10 frames
    seg = VADSegmenter("client")
    # speech ~10 frames, then silence
    seg.feed(np.zeros(512, np.float32), 0.9)
    got = frames(seg, 10, 0.05)
    # 320ms silence = 10 frames -> segment closes on the 10th silent frame
    assert len(got) == 1
    assert got[0].channel == "client"


def test_client_300ms_silence_not_enough_at_300(monkeypatch):
    monkey_channel_params(monkeypatch, client_silence=350)
    seg = VADSegmenter("client")
    seg.feed(np.zeros(512, np.float32), 0.9)
    got = frames(seg, 9, 0.3)  # 288ms of trailing silence < 350ms
    assert got == [], "below silence threshold -> segment stays open"


def test_manager_channel_keeps_talking_longer(monkeypatch):
    monkey_channel_params(monkeypatch, manager_silence=500, manager_max=7000)
    seg = VADSegmenter("manager")
    seg.feed(np.zeros(512, np.float32), 0.9)
    got = frames(seg, 15, 0.3)  # 480ms trailing silence < 500ms
    assert got == [], "manager 500ms silence keeps the segment open"


def test_max_segment_cap_forces_emit(monkeypatch):
    monkey_channel_params(monkeypatch, client_max=4000)  # 125 frames
    seg = VADSegmenter("client", seq_start=0)
    seg.feed(np.zeros(512, np.float32), 0.9)
    got = frames(seg, 130, 0.9)  # continuous loud speech > 4s
    assert got, "max segment cap forces an emit even without silence"
    assert got[0].seq == 0
    assert got[0].duration_ms >= 3800  # trailing-silence trimmed


def test_seq_counters_increase_never_reuse(monkeypatch):
    monkey_channel_params(monkeypatch, client_silence=320)
    seg = VADSegmenter("client")
    seqs = []
    for burst in range(3):
        seg.feed(np.zeros(512, np.float32), 0.9)
        for s in frames(seg, 12, 0.05):
            seqs.append(s.seq)
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)


# ---- two-channel file simulation (no audio devices) ----

@pytest.mark.asyncio
async def test_file_simulation_two_channels(tmp_path, monkeypatch):
    from app.stt.simulation import FileSimulation

    # "speech": loud noise bursts; "silence": zeros -> VAD (mocked off) emits all
    rng = np.random.default_rng(7)
    mono = (0.3 * rng.standard_normal(16000)).astype(np.float32)  # 1 s @16k
    c = tmp_path / "client.wav"
    m = tmp_path / "manager.wav"
    sf.write(c, mono, 16000)
    sf.write(m, mono, 16000)

    q: asyncio.Queue = asyncio.Queue()
    sim = FileSimulation(str(c), str(m), speed=50.0, vad=False)

    def fake_start(queue, loop):
        # reuse worker logic but synchronously feeding both channels
        pass

    sim.start = fake_start  # we drive workers manually for determinism

    # run the internal worker logic via threads started manually
    from app.stt.simulation import _FileWorker
    loop = asyncio.get_running_loop()
    workers = [
        _FileWorker("client", c, 50.0, None, loop, q),
        _FileWorker("manager", m, 50.0, None, loop, q),
    ]
    for w in workers:
        w.start()
    segs = []
    for _ in range(2):  # one flushed segment per channel (1 s speech, VAD off)
        segs.append(await asyncio.wait_for(q.get(), timeout=10))
    for w in workers:
        w.stop()

    channels = {s.channel for s in segs}
    assert channels == {"client", "manager"}, "two independent channels feed the queue"
    seqs = [(ch, s.seq) for s in segs for ch in [s.channel]]
    per_channel = {}
    for ch, s in [(segs[i].channel, segs[i].seq) for i in range(len(segs))]:
        per_channel.setdefault(ch, []).append(s)
    for ch, sqs in per_channel.items():
        assert sqs == sorted(sqs), "per-channel seq monotonic"
