"""PyAudioWPatch capture: mic + WASAPI loopback, one worker THREAD per channel.

Worker thread: read block(int16) -> mono downmix -> streaming soxr 16k ->
per-channel Silero VAD state + VADSegmenter -> SpeechSegment -> asyncio queue
(via loop.call_soon_threadsafe).
"""

from __future__ import annotations

import asyncio
import threading
from typing import AsyncIterator

import numpy as np

from app.core.config import settings
from app.stt.pcm import SoxrResampler, int16_bytes_to_mono
from app.stt.segments import SpeechSegment
from app.stt.vad import SileroVad, VADSegmenter, fresh_silero_state

BLOCK_MS = 60

# PortAudio is a process-wide singleton inside the DLL. Creating and tearing it
# down once per call is what crashes the process: WASAPI releases its client
# while a worker thread is still blocked inside stream.read(), which is an
# access violation in AUDIOSES.DLL (0xc0000005) -- a native fault that cannot
# be caught in Python and takes the whole API down. So the instance is created
# once and reused; stopping a call only closes the streams.
_pa_instance = None
_pa_lock = threading.Lock()


def _get_pyaudio():
    global _pa_instance
    with _pa_lock:
        if _pa_instance is None:
            import pyaudiowpatch as pw

            # PyAudioWPatch renamed its class: releases up to 0.2.12.x expose
            # PyAudioWPatch, newer wheels expose the plain PyAudio name.
            cls = getattr(pw, "PyAudioWPatch", None) or pw.PyAudio
            _pa_instance = cls()
        return _pa_instance


class _ChannelWorker(threading.Thread):
    def __init__(
        self,
        channel: str,
        stream,
        rate: int,
        frames: int,
        channels: int,
        vad: SileroVad,
        loop: asyncio.AbstractEventLoop,
        out_q: "asyncio.Queue[SpeechSegment]",
    ) -> None:
        super().__init__(daemon=True, name=f"stt-worker-{channel}")
        self.channel = channel
        self.stream = stream
        self.rate = rate
        self.frames = frames
        self.channels = channels
        self.vad = vad
        self.loop = loop
        self.out_q = out_q
        self._stop_flag = threading.Event()
        self.resampler = SoxrResampler(rate)
        self.segmenter = VADSegmenter(channel)
        self.state = fresh_silero_state()
        self._carry = np.zeros(0, dtype=np.float32)
        self.error: Exception | None = None

    def stop(self) -> None:
        self._stop_flag.set()

    def run(self) -> None:
        try:
            while not self._stop_flag.is_set():
                try:
                    data = self.stream.read(self.frames, exception_on_overflow=False)
                except Exception:
                    self._stop_flag.wait(0.02)
                    continue
                mono = int16_bytes_to_mono(data, self.channels)
                if mono.size == 0:
                    continue
                pcm16k = self.resampler.push(mono)
                if pcm16k.size == 0:
                    continue
                # A 60 ms block at 48 kHz is 960 samples at 16 kHz, while the VAD
                # consumes 512-sample frames: keep the tail instead of dropping
                # it, otherwise ~half of every block is lost and speech arrives
                # chopped (garbage transcription, false short segments).
                if self._carry.size:
                    pcm16k = np.concatenate((self._carry, pcm16k))
                usable = (pcm16k.size // 512) * 512
                self._carry = pcm16k[usable:].copy()
                for off in range(0, usable, 512):
                    frame = pcm16k[off : off + 512]
                    prob, self.state = self.vad.speech_prob(frame, self.state)
                    seg = self.segmenter.feed(frame, prob)
                    if seg:
                        self.loop.call_soon_threadsafe(self.out_q.put_nowait, seg)
        except Exception as exc:
            self.error = exc
            print(f"[stt] worker {self.channel} crashed: {exc!r}")


class PyAudioWpatchCapture:
    """Mic (manager) + WASAPI loopback (client), independent worker threads."""

    def __init__(self) -> None:
        self._pw = _get_pyaudio()
        self.workers: list[_ChannelWorker] = []
        self._stopped = False

    def _open_stream(self, info: dict):
        import pyaudiowpatch as pw

        rate = int(info["defaultSampleRate"])
        channels = max(1, min(int(info.get("maxInputChannels", 1)), 2))
        # frames_per_buffer is expressed in FRAMES (not samples), so it must
        # NOT be multiplied by the channel count -- otherwise every block is
        # channels-times longer and the pipeline gains ~60 ms of latency.
        frames = int(rate * BLOCK_MS / 1000)
        stream = self._pw.open(
            rate,
            channels,
            pw.paInt16,
            input=True,
            input_device_index=info["index"],
            frames_per_buffer=frames,
        )
        return stream, rate, frames, channels

    def _pick_input_device(self) -> dict:
        """Configured mic (index or name substring) with a safe default fallback."""
        wanted = (settings.audio_input_device_id or "").strip()
        if wanted:
            try:
                if wanted.isdigit():
                    info = self._pw.get_device_info_by_index(int(wanted))
                    if int(info.get("maxInputChannels", 0)) > 0:
                        return info
                else:
                    needle = wanted.lower()
                    for cand in self._pw.get_device_info_generator():
                        if (
                            int(cand.get("maxInputChannels", 0)) > 0
                            and needle in cand["name"].lower()
                        ):
                            return cand
            except Exception as exc:
                print(f"[stt] configured mic '{wanted}' unavailable: {exc!r}")
        return self._pw.get_default_input_device_info()

    def _pick_loopback(self):
        """WASAPI loopback of the output device carrying the client's voice.

        Priority: explicit setting -> loopback matching the default output ->
        any loopback. An explicit setting may be an index or a name fragment.
        """
        import pyaudiowpatch as pw

        wanted = (settings.audio_loopback_device_id or "").strip()
        if wanted:
            try:
                if wanted.isdigit():
                    cand = next(
                        (
                            c
                            for c in self._pw.get_loopback_device_info_generator()
                            if int(c["index"]) == int(wanted)
                        ),
                        None,
                    )
                    if cand is not None:
                        return cand
                else:
                    needle = wanted.lower()
                    cand = next(
                        (
                            c
                            for c in self._pw.get_loopback_device_info_generator()
                            if needle in c["name"].lower()
                        ),
                        None,
                    )
                    if cand is not None:
                        return cand
                print(
                    f"[stt] configured loopback '{wanted}' not found; "
                    "falling back to the default output device"
                )
            except Exception as exc:
                print(f"[stt] configured loopback '{wanted}' failed: {exc!r}")

        try:
            wasapi = self._pw.get_host_api_info_by_type(pw.paWASAPI)
            default_out = self._pw.get_device_info_by_index(
                wasapi["defaultOutputDevice"]
            )
            if default_out.get("isLoopbackDevice"):
                return default_out
            for cand in self._pw.get_loopback_device_info_generator():
                if default_out["name"] in cand["name"]:
                    return cand
        except Exception as exc:
            print(f"[stt] default output probe failed: {exc!r}")

        try:
            for cand in self._pw.get_loopback_device_info_generator():
                return cand
        except StopIteration:
            return None
        return None

    def start(
        self, out_q: "asyncio.Queue[SpeechSegment]", loop: asyncio.AbstractEventLoop
    ) -> None:
        lb = self._pick_loopback()
        if lb is None:
            raise RuntimeError(
                "no WASAPI loopback device found: enable speakers/headphones "
                "and set the output device in Settings"
            )

        mic = self._pick_input_device()

        for channel, info in (("manager", mic), ("client", lb)):
            stream, rate, frames, channels = self._open_stream(info)
            w = _ChannelWorker(
                channel, stream, rate, frames, channels, SileroVad(), loop, out_q
            )
            self.workers.append(w)

        for w in self.workers:
            w.start()
        print(
            f"[stt] capture started: manager='{mic['name']}' "
            f"(rate {rate}) + client='{lb['name']}'"
        )

    async def segments(self) -> AsyncIterator[SpeechSegment]:
        raise RuntimeError("start(out_q, loop) first; iterate the queue")

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True

        for w in self.workers:
            w.stop()

        # Ask PortAudio to stop feeding the stream first: this unblocks a
        # worker parked in stream.read(). Pa_StopStream is safe to call from
        # another thread, unlike Pa_Terminate (which frees the WASAPI client
        # under the reader and crashes natively).
        for w in self.workers:
            try:
                w.stream.stop_stream()
            except Exception:
                pass

        # Then let the threads actually finish before the streams are freed.
        for w in self.workers:
            w.join(timeout=3.0)

        if any(w.is_alive() for w in self.workers):
            # A wedged device driver can hold read() forever. Leaking the
            # stream is far better than an access violation that kills the API.
            print("[stt] WARNING: capture worker still alive; stream left open")
            return

        for w in self.workers:
            try:
                w.stream.close()
            except Exception:
                pass

        self.workers = []
