"""Microphone capture. 16 kHz mono int16 — feeds faster-whisper directly.

One recorder for both ways to talk: hold a key (start and stop), or press once
and let the end of speech stop it (`auto_stop`, for tap mode and buttons).
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable, Protocol

import numpy as np

SAMPLE_RATE = 16_000


@dataclass
class AudioClip:
    samples: np.ndarray  # int16 mono
    sample_rate: int = SAMPLE_RATE

    @property
    def duration(self) -> float:
        return len(self.samples) / self.sample_rate

    def to_float32(self) -> np.ndarray:
        return self.samples.astype(np.float32) / 32768.0

    def dbfs(self) -> float:
        """RMS level in dB relative to int16 full scale (0 = max, -inf = silence)."""
        if len(self.samples) == 0:
            return float("-inf")
        rms = float(np.sqrt(np.mean(self.to_float32() ** 2)))
        return 20 * float(np.log10(rms)) if rms > 0 else float("-inf")


def sound_server_microphones() -> dict[str, str]:
    """{source name: description} from PipeWire/PulseAudio, {} without one."""
    try:
        out = subprocess.run(["pactl", "-f", "json", "list", "sources"],
                             capture_output=True, check=True, timeout=5).stdout
        return {s["name"]: s["description"] for s in json.loads(out)
                if not s["name"].endswith(".monitor")}  # monitors record the speakers
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return {}


def select_microphone(wanted: str) -> str | None:
    """The device to record from, for a part of a microphone's name. A desktop's
    sound server holds the hardware, so opening it directly fails; the server
    takes the choice from PULSE_SOURCE instead (this process only)."""
    if not wanted:
        return None
    matches = [name for name, description in sound_server_microphones().items()
               if wanted.lower() in f"{name} {description}".lower()]
    if not matches:
        return wanted
    if len(matches) > 1:
        raise ValueError(f"{wanted!r} matches more than one microphone")
    os.environ["PULSE_SOURCE"] = matches[0]
    return "pulse"


class Recorder(Protocol):
    on_auto_stop: Callable[[AudioClip], None] | None

    def start(self, auto_stop: bool = False) -> None: ...
    def stop(self) -> AudioClip: ...


# Silero's own limits: speech starts at the first value, and has ended when it
# stays below the second
SPEECH_STARTS = 0.5
SPEECH_ENDS = 0.35
VAD_BLOCK = 512  # samples per probability; fixed by the model


class SpeechEnd:
    """Decides when someone has finished talking. It asks the Silero model
    bundled with faster-whisper what is speech, because loudness cannot tell:
    with music in the room, it never gets quiet.
    shortcut: singing counts as speech; press again to send, or wait for the cap."""

    def __init__(self, silence_seconds: float, speech_probability):
        self.quiet_blocks = max(1, round(silence_seconds * SAMPLE_RATE / VAD_BLOCK))
        self._speech_probability = speech_probability
        self._heard_speech = False

    def check(self, samples: np.ndarray) -> bool:
        """`samples` is everything recorded so far; only the last seconds count."""
        blocks = min(len(samples) // VAD_BLOCK,
                     self.quiet_blocks + 3 * SAMPLE_RATE // VAD_BLOCK)
        if blocks == 0:
            return False
        tail = AudioClip(samples[-blocks * VAD_BLOCK:]).to_float32()
        speech = np.asarray(self._speech_probability(tail)).reshape(-1)
        self._heard_speech |= bool((speech >= SPEECH_STARTS).any())
        return (self._heard_speech and blocks >= self.quiet_blocks
                and bool((speech[-self.quiet_blocks:] < SPEECH_ENDS).all()))


class MicRecorder:
    """Records from start() to stop(). With auto_stop it also ends by itself,
    when the speaker falls silent or max_seconds is reached, and hands the clip
    to on_auto_stop.

    Thread story: the sounddevice callback only appends blocks. A watcher thread
    looks at them five times a second and closes the stream under the lock;
    stop() does the same. Guarantees: on_auto_stop fires at most once, never
    after stop() has returned the clip, and always outside the lock."""

    def __init__(self, *, silence_seconds: float = 1.2, max_seconds: float = 30.0,
                 device: int | str | None = None, speech_probability=None):
        if speech_probability is None:
            from faster_whisper.vad import get_vad_model

            speech_probability = get_vad_model()
        self.device = device
        self.silence_seconds = silence_seconds
        self.max_seconds = max_seconds
        self.on_auto_stop: Callable[[AudioClip], None] | None = None
        self._speech_probability = speech_probability
        self._blocks: list[np.ndarray] = []
        self._stream = None
        self._lock = threading.Lock()
        self._stopped = threading.Event()  # a new one per recording

    def start(self, auto_stop: bool = False) -> None:
        import sounddevice as sd

        self._blocks = blocks = []
        self._stopped = stopped = threading.Event()

        def callback(indata, frames, time_info, status):
            blocks.append(indata.copy())

        with self._lock:  # a stop() meanwhile waits, or the microphone stays open
            self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                          dtype="int16", device=self.device,
                                          callback=callback)
            self._stream.start()
        if auto_stop:
            threading.Thread(target=self._watch, args=(stopped,), daemon=True,
                             name="speech-end").start()

    def _watch(self, stopped: threading.Event) -> None:
        speech_end = SpeechEnd(self.silence_seconds, self._speech_probability)
        while not stopped.wait(0.2):
            samples = self._samples()
            if (len(samples) >= self.max_seconds * SAMPLE_RATE
                    or speech_end.check(samples)):
                break
        with self._lock:
            if stopped.is_set():
                return  # a manual stop() got there first
            clip = self._finalize()
        if self.on_auto_stop is not None:
            self.on_auto_stop(clip)

    def _samples(self) -> np.ndarray:
        blocks = list(self._blocks)
        return (np.concatenate(blocks).reshape(-1) if blocks
                else np.zeros(0, dtype=np.int16))

    def _finalize(self) -> AudioClip:
        """Close the stream and build the clip. Call with self._lock held."""
        self._stopped.set()
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        clip = AudioClip(self._samples())
        self._blocks = []
        return clip

    def stop(self) -> AudioClip:
        """The clip; empty if the recording already ended by itself."""
        with self._lock:
            return self._finalize()
