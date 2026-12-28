"""Short tones, so nobody has to watch the terminal: rising means go on,
falling means try again. The terminal and the overlay say the same in words.

StateChanged(RECORDING) is emitted just BEFORE the microphone opens, and
playing blocks, so the listening tone stays (nearly) out of the recording."""

from __future__ import annotations

import numpy as np

from ..events import (
    Busy,
    ErrorOccurred,
    Event,
    HeardNothing,
    MicrophoneError,
    PlayerSpoke,
    RecordingDiscarded,
    State,
    StateChanged,
)
from .player import AudioPlayer

LISTENING = (660,)
HEARD = (660, 880)
FAILED = (440, 330)


def cue_for(event: Event) -> tuple[int, ...] | None:
    match event:
        case StateChanged(state=State.RECORDING):
            return LISTENING
        case PlayerSpoke():
            return HEARD
        case (Busy() | HeardNothing() | RecordingDiscarded() | MicrophoneError()
              | ErrorOccurred()):
            return FAILED
    return None


def tones(frequencies: tuple[int, ...], rate: int, seconds: float = 0.07) -> np.ndarray:
    t = np.arange(int(rate * seconds)) / rate
    # quiet, and faded at both ends so it does not click
    envelope = 0.12 * np.sin(np.pi * t / seconds) ** 0.5
    wave = np.concatenate([np.sin(2 * np.pi * f * t) * envelope for f in frequencies])
    return (wave * 32767).astype(np.int16)


def play_cue(player: AudioPlayer, event: Event) -> None:
    frequencies = cue_for(event)
    if frequencies:
        player.play(tones(frequencies, player.rate), player.rate)
