"""MicRecorder and SpeechEnd: when a recording ends, no audio hardware."""

import sys
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from npc.audio.recorder import SAMPLE_RATE, VAD_BLOCK, AudioClip, MicRecorder, SpeechEnd

SPEECH, MUSIC, SILENCE = 8000, 3000, 0


def fake_probability(audio):
    """Stands in for Silero: only the SPEECH level is speech, music is not."""
    level = np.abs(audio.reshape(-1, VAD_BLOCK)).max(axis=1) * 32768
    return np.where(level > 5000, 0.9, 0.1)


def sound(level, seconds):
    return np.full(int(seconds * SAMPLE_RATE), level, dtype=np.int16)


def ends(*parts, silence_seconds=0.5):
    return SpeechEnd(silence_seconds, fake_probability).check(np.concatenate(parts))


def test_silence_after_speech_ends_it():
    assert ends(sound(SPEECH, 1), sound(SILENCE, 0.6))


def test_music_after_speech_ends_it_too():
    assert ends(sound(SPEECH, 1), sound(MUSIC, 0.6))


def test_a_short_pause_does_not_end_it():
    assert not ends(sound(SPEECH, 1), sound(SILENCE, 0.2))


def test_waiting_before_the_first_word_does_not_end_it():
    assert not ends(sound(MUSIC, 3))


def test_nothing_recorded_yet():
    assert not ends(sound(SPEECH, 0))


def test_speech_that_left_the_window_still_counts():
    speech_end = SpeechEnd(0.5, fake_probability)
    assert not speech_end.check(sound(SPEECH, 1))
    assert speech_end.check(np.concatenate([sound(SPEECH, 1), sound(MUSIC, 9)]))


# ---------- MicRecorder with a fake sounddevice ----------

class FakeStream:
    def __init__(self, callback, **_kwargs):
        self.callback = callback
        self.closed = False

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        self.closed = True

    def hear(self, samples):
        self.callback(samples.reshape(-1, 1), len(samples), None, None)


@pytest.fixture
def streams(monkeypatch):
    opened = []

    def input_stream(**kwargs):
        opened.append(FakeStream(**kwargs))
        return opened[-1]

    monkeypatch.setitem(sys.modules, "sounddevice",
                        SimpleNamespace(InputStream=input_stream))
    return opened


def make_recorder(max_seconds=30.0):
    recorder = MicRecorder(silence_seconds=0.5, max_seconds=max_seconds,
                           speech_probability=fake_probability)
    clips, fired = [], threading.Event()

    def on_auto_stop(clip):
        clips.append(clip)
        fired.set()

    recorder.on_auto_stop = on_auto_stop
    return recorder, clips, fired


def join_watchers():
    for thread in threading.enumerate():
        if thread.name == "speech-end":
            thread.join(timeout=2)


def test_auto_stop_fires_exactly_once(streams):
    recorder, clips, fired = make_recorder()
    recorder.start(auto_stop=True)
    streams[0].hear(sound(SPEECH, 1))
    streams[0].hear(sound(MUSIC, 1))

    assert fired.wait(timeout=2)
    assert clips[0].duration == pytest.approx(2)
    assert streams[0].closed
    # a manual stop afterwards returns an empty clip and never fires again
    assert recorder.stop().duration == 0
    assert len(clips) == 1


def test_max_seconds_ends_a_recording_without_a_pause(streams):
    recorder, clips, fired = make_recorder(max_seconds=2)
    recorder.start(auto_stop=True)
    streams[0].hear(sound(SPEECH, 2))
    assert fired.wait(timeout=2)


def test_manual_stop_wins_over_auto_stop(streams):
    recorder, clips, _ = make_recorder()
    recorder.start(auto_stop=True)
    streams[0].hear(sound(SPEECH, 1))

    clip = recorder.stop()
    assert isinstance(clip, AudioClip)
    assert clip.duration == pytest.approx(1)
    join_watchers()
    assert clips == []


def test_a_held_key_never_stops_by_itself(streams):
    recorder, clips, fired = make_recorder(max_seconds=1)
    recorder.start()
    streams[0].hear(sound(SPEECH, 1))
    streams[0].hear(sound(SILENCE, 5))
    assert not fired.wait(timeout=0.5)
    assert recorder.stop().duration == pytest.approx(6)


def test_an_old_watcher_cannot_end_the_next_recording(streams):
    recorder, clips, _ = make_recorder()
    recorder.start(auto_stop=True)
    recorder.stop()
    recorder.start()
    streams[1].hear(sound(SPEECH, 1))
    streams[1].hear(sound(SILENCE, 1))
    join_watchers()
    assert clips == []
    assert recorder.stop().duration == pytest.approx(2)


def test_a_second_press_while_the_microphone_opens_still_closes_it(streams, monkeypatch):
    """A double-click in the panel: two requests, two threads."""
    opening, go_on = threading.Event(), threading.Event()

    class SlowStream(FakeStream):
        def __init__(self, **kwargs):
            opening.set()
            go_on.wait(2)
            super().__init__(**kwargs)

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(
        InputStream=lambda **kwargs: streams.append(SlowStream(**kwargs)) or streams[-1]))
    recorder, _, _ = make_recorder()
    first = threading.Thread(target=recorder.start, args=(True,))
    first.start()
    assert opening.wait(2)
    second = threading.Thread(target=recorder.stop)
    second.start()
    second.join(0.1)
    go_on.set()
    first.join(2)
    second.join(2)
    join_watchers()
    assert streams[0].closed and recorder._stream is None
