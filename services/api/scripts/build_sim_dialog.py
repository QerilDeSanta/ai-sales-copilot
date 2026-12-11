"""Builds a REALISTIC two-track call simulation:

- real Russian speech via Windows SAPI (Microsoft Irina)
- call rhythm: manager phrases 2-6 s, pauses 0.3-1 s, client phrases that
  OVERLAP manager speech, short backchannel blips ("угу", "ага", "да-да")
- output: demo/sim/{client.flac, manager.flac, timeline.json}

timeline.json maps [start_s, end_s, kind, text] so tests can verify that
backchannel blips are DROPPED before GigaChat while long phrases pass.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parents[1]
SIM_DIR = HERE / "demo" / "sim"
FRAG_DIR = SIM_DIR / "fragments"
POWERSHELL_TTS = HERE / "scripts" / "tts_sapi.ps1"

MANAGER_PHRASES = [
    ("m_ok", "Здравствуйте, меня зовут Анна, компания CloudFlow, приятно познакомиться. Скажите, пожалуйста, удобно вам уделить пару минут?"),
    ("m_disc", "Расскажите, пожалуйста, как сейчас устроен процесс продаж в вашей команде, или какие инструменты вы используете для работы с клиентами?"),
    ("m_process", "Понял вас. А сколько времени обычно занимает у вас цикл сделки от первого контакта до подписания договора?"),
    ("m_pain", "И на каком этапе чаще всего сделка застревает, где теряется больше всего времени и усилий ваших менеджеров?"),
    ("m_pitch", "Мы помогаем командам сократить цикл сделки почти на сорок процентов за счёт автоматических брифов и подсказок во время звонка."),
    ("m_close", "Давайте я покажу двадцатиминутную демонстрацию именно на вашем сценарии, например в четверг, в три часа дня."),
]

CLIENT_PHRASES = [
    ("c_ok", "Да, здравствуйте, минутку, я как раз свободен сейчас, давайте поговорим."),
    ("c_process", "В основном мы работаем в CRM и в таблицах, менеджеры сами обзванивают базу и всё фиксируют руками."),
    ("c_cycle", "Цикл сделки занимает примерно два, иногда три месяца, потому что всё согласуется с финансовым директором."),
    ("c_pitch", "Интересно, а как именно это выглядит на практике, можно посмотреть на нашем примере?"),
]

BACKCHANNEL = [
    ("bc1", "Угу"),
    ("bc2", "Ага"),
    ("bc3", "Да-да"),
    ("bc4", "Угу"),
    ("bc5", "Ага"),
]


def timeline(fragment_dur: dict) -> tuple[dict, list]:
    manager, client = {}, {}
    events = []

    t = 0.0
    for fid, _text in MANAGER_PHRASES:
        d = fragment_dur[fid]
        manager[fid] = (t, d)
        events.append({"id": fid, "channel": "manager", "start": round(t, 3),
                       "end": round(t + d, 3), "kind": "phrase"})
        t += d + 0.35 + (0.25 if fid in ("m_disc", "m_pain") else 0.0)

    placements = [
        ("c_ok", 1.0), ("bc1", 2.6), ("c_process", 4.7), ("bc2", 6.2),
        ("c_cycle", 9.4), ("bc3", 12.4), ("c_pitch", 13.1), ("bc4", 16.3),
        ("bc5", 19.5),
    ]
    for fid, start in placements:
        d = fragment_dur[fid]
        client[fid] = (start, d)
        kind = "backchannel" if fid.startswith("bc") else "phrase"
        events.append({"id": fid, "channel": "client", "start": round(start, 3),
                       "end": round(start + d, 3), "kind": kind})
    return {"manager": manager, "client": client}, events


def _trim_silence(y: np.ndarray, thresh: float = 0.008, keep_ms: int = 40) -> np.ndarray:
    """Cut leading/trailing near-silence (SAPI pads fragments)."""
    if y.size == 0:
        return y
    energy = np.abs(y)
    active = np.where(energy > thresh)[0]
    if active.size == 0:
        return y
    pad = int(keep_ms * 16000 / 1000) if 16000 else 0
    lo, hi = max(0, active[0] - pad), min(y.size, active[-1] + 1 + pad)
    # NOTE: pad computed at fragment rate; scale below place anyway
    return y[max(0, lo - pad):min(y.size, hi + pad)]


def compose(track: dict, frags: dict, frag_rate: int) -> np.ndarray:
    total = max(st + d for st, d in track.values()) + 0.8
    out = np.zeros(int(total * 16000), dtype=np.float32)
    for fid, (start, _dur) in track.items():
        y = frags[fid]
        if y.ndim > 1:
            y = y.mean(axis=1)
        y = _trim_silence(y)
        if frag_rate != 16000:
            import soxr
            y = soxr.resample(y, frag_rate, 16000)
        i0 = int(start * 16000)
        n = min(len(y), len(out) - i0)
        out[i0:i0 + n] += y[:n] * 0.9
    return np.clip(out, -1.0, 1.0)


def main() -> None:
    FRAG_DIR.mkdir(parents=True, exist_ok=True)
    SIM_DIR.mkdir(parents=True, exist_ok=True)

    manifest = [{"id": fid, "text": text} for fid, text in MANAGER_PHRASES + CLIENT_PHRASES + BACKCHANNEL]
    manifest_path = FRAG_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    if "--compose-only" not in sys.argv:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(POWERSHELL_TTS), str(manifest_path), str(FRAG_DIR)],
            check=True, capture_output=True, text=True,
        )

    frags, rates, dur = {}, {}, {}
    for item in manifest:
        fid = item["id"]
        p = FRAG_DIR / f"{fid}.wav"
        y, r = sf.read(str(p), dtype="float32", always_2d=True)
        if y.shape[1] > 1:
            y = y.mean(axis=1)
        y = _trim_silence(y.flatten())
        frags[fid], rates[fid], dur[fid] = y, r, len(y) / r

    track, events = timeline(dur)
    client_pcm = compose(track["client"], frags, rates["c_ok"])
    manager_pcm = compose(track["manager"], frags, rates["m_ok"])
    sf.write(SIM_DIR / "client.flac", client_pcm, 16000, format="FLAC")
    sf.write(SIM_DIR / "manager.flac", manager_pcm, 16000, format="FLAC")
    (SIM_DIR / "timeline.json").write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"timeline: {len(events)} events; "
          f"client {len(client_pcm)/16000:.1f}s, manager {len(manager_pcm)/16000:.1f}s")
    print(f"backchannels: {sum(1 for e in events if e['kind']=='backchannel')}")


if __name__ == "__main__":
    main()
