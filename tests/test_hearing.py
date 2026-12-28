"""Names whisper should expect, microphone choice, and sound cues."""

import os

import numpy as np
import pytest
from test_app_pipeline import FakeRecorder, FakeTranscriber
from test_robustness import make_app

from npc.audio.cues import FAILED, HEARD, LISTENING, cue_for, play_cue, tones
from npc.audio.recorder import select_microphone
from npc.config import AudioConfig, Config, ConfigError, load_config
from npc.doctor import microphone_check
from npc.events import Busy, HeardNothing, NpcReplied, PlayerSpoke, State, StateChanged
from npc.roster import MAX_NAMES, campaign_names


def test_campaign_names_finds_names_not_sentence_starts():
    text = ("The inn is old. Travellers meet Mera Vex by Bram's Crossing, and "
            "they ask Mera Vex about Dannic. The road to Ödsmål is long, the GM says.")
    names = campaign_names(text)
    assert names[0] == "Mera Vex"  # most frequent first
    assert {"Bram's Crossing", "Dannic", "Ödsmål"} <= set(names)
    assert not {"The", "Travellers", "GM"} & set(names)


def test_campaign_names_skips_ordinary_words_and_is_bounded():
    assert campaign_names("we call it the Night, for night is long") == []
    many = " ".join(f"and Name{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(200))
    assert len(campaign_names(many)) == MAX_NAMES


def test_whisper_hears_the_names_but_never_the_secrets(config):
    heard = []

    class Transcriber(FakeTranscriber):
        def transcribe(self, clip, hotwords=""):
            heard.append(hotwords)
            return "hello"

    (config.campaign_dir / "adventure.md").write_text("Travellers fear Korval of Aldermoor.")
    (config.campaign_dir / "secrets.md").write_text(
        "## tomb\nhint: the grave of Duke Orsino\n\nIt lies under Blackmere.\n")
    app = make_app(config, transcriber=Transcriber(), recorder=FakeRecorder())
    app.start()
    app.on_ptt_press()
    app.on_ptt_release()
    app._queue.join()
    assert app.npc_name in heard[0] and "Korval" in heard[0] and "Aldermoor" in heard[0]
    assert "Orsino" not in heard[0] and "Blackmere" not in heard[0]


@pytest.mark.parametrize("event,expected", [
    (StateChanged(State.RECORDING), LISTENING),
    (StateChanged(State.IDLE), None),
    (PlayerSpoke("hi"), HEARD),
    (Busy(), FAILED),
    (HeardNothing(), FAILED),
    (NpcReplied("Vess", "hi"), None),
])
def test_cue_for_event(event, expected):
    assert cue_for(event) == expected


def test_cue_uses_the_open_streams_rate_and_stays_quiet():
    played = []

    class Player:
        rate = 16_000

        def play(self, samples, rate):
            played.append((samples, rate))

    play_cue(Player(), Busy())
    play_cue(Player(), StateChanged(State.IDLE))
    [(samples, rate)] = played
    assert rate == 16_000 and samples.dtype == np.int16
    assert 0 < np.abs(samples).max() < 32767 * 0.15
    assert len(tones(LISTENING, 16_000)) / 16_000 < 0.1  # never delays the player


class FakeSoundDevice:
    devices = [{"name": "Raw Mic", "max_input_channels": 4},
               {"name": "HDMI", "max_input_channels": 0}]

    def query_devices(self, device=None, kind=None):
        return self.devices if kind is None else self.devices[0]

    def check_input_settings(self, device=None, samplerate=None, **_settings):
        assert samplerate == 16_000
        if device not in (None, "pulse", "Raw Mic"):
            raise ValueError(f"No input device matching {device!r}")


@pytest.fixture
def sources(monkeypatch):
    monkeypatch.setenv("PULSE_SOURCE", "")  # restored after the test
    found = {"alsa_input.usb-BEHRINGER": "UMC404HD 192k",
             "alsa_input.pci": "HD Audio Stereo"}
    monkeypatch.setattr("npc.audio.recorder.sound_server_microphones", lambda: found)
    return found


def test_select_microphone_goes_through_the_sound_server(sources):
    assert select_microphone("umc404") == "pulse"
    assert os.environ["PULSE_SOURCE"] == "alsa_input.usb-BEHRINGER"
    assert select_microphone("") is None
    with pytest.raises(ValueError, match="more than one"):
        select_microphone("alsa_input")
    sources.clear()  # no sound server: open the device itself
    assert select_microphone("Raw Mic") == "Raw Mic"


def test_microphone_check_names_the_choices(tmp_path, sources):
    good = Config(campaign_dir=tmp_path, audio=AudioConfig(microphone="UMC404HD"))
    assert microphone_check(good, FakeSoundDevice()).ok
    bad = Config(campaign_dir=tmp_path, audio=AudioConfig(microphone="Blue Yeti"))
    sources.clear()
    check = microphone_check(bad, FakeSoundDevice())
    assert not check.ok and check.name == "Audio input"  # cmd_run matches on it
    assert "remove it" in check.fix


def test_cues_must_be_a_bool(tmp_path):
    (tmp_path / "config.toml").write_text('[audio]\ncues = "loud"\n')
    with pytest.raises(ConfigError, match="cues"):
        load_config(tmp_path)
