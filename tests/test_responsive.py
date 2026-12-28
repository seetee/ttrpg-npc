"""Barge-in and warm-up: the NPC is ready when the table is."""

import threading

import numpy as np
from test_app_pipeline import FakeLLM, FakeRecorder, FakeSpeaker, FakeTranscriber
from test_robustness import make_app, make_speaker, of_type

from npc.app import State
from npc.events import Busy, ErrorOccurred, PlayerSpoke


def test_barge_in_while_speech_is_prepared_plays_nothing():
    played = []

    class Player:
        def play(self, samples, sample_rate):
            played.append(samples)

        def stop(self):
            pass

    speaker = make_speaker(Player())

    def synthesize(_text):
        speaker.stop()  # the key goes down while Piper is still working
        return np.ones(10, dtype=np.int16), 22_050

    speaker.synthesize = synthesize
    speaker.say("A long reply.")
    assert played == []


def test_no_new_recording_while_a_barge_in_is_transcribed(config):
    speaking, transcribing, go_on = (threading.Event() for _ in range(3))

    class SlowSpeaker(FakeSpeaker):
        def say(self, text):
            speaking.set()
            interrupted.wait(5)

    class SlowTranscriber(FakeTranscriber):
        def transcribe(self, clip, hotwords=""):
            transcribing.set()
            go_on.wait(5)
            return ""

    interrupted = threading.Event()
    app = make_app(config, speaker=SlowSpeaker(), recorder=FakeRecorder(),
                   transcriber=SlowTranscriber())
    app.start()
    app.handle_line("/say hello")
    assert speaking.wait(5)
    app.on_ptt_press()
    app.on_ptt_release()
    interrupted.set()
    assert transcribing.wait(5)
    assert app.state is State.PROCESSING
    app.on_ptt_press()
    assert of_type(app, Busy)
    go_on.set()
    app._queue.join()
    assert app.state is State.IDLE


def test_typed_player_lines_reach_the_overlay(config):
    app = make_app(config)
    app.start()
    app.handle_line("/say Have you seen the raiders?")
    app._queue.join()
    assert of_type(app, PlayerSpoke) == [PlayerSpoke("Have you seen the raiders?")]


def test_warm_up_reads_the_prompt_and_never_blocks_play(config):
    llm = FakeLLM()
    prompts = []

    def warm_up(system):
        prompts.append(system)
        raise RuntimeError("server is still starting")

    llm.warm_up = warm_up
    app = make_app(config, llm=llm)
    app.start()
    app.handle_line("/say hello")
    app._queue.join()
    assert app.npc_name in prompts[0]
    assert of_type(app, ErrorOccurred) and len(llm.calls) == 1
