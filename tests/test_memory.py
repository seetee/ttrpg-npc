"""What the NPC forgets: only after it is in the logbook, and never while
somebody is waiting for an answer."""

import pytest

from npc.app import NPCApp, State
from npc.events import ErrorOccurred
from npc.llm import SummaryInterrupted

from test_app_pipeline import FakeLLM, FakeRecorder, FakeSpeaker, FakeTranscriber, drain, of_type


class Llm(FakeLLM):
    def __init__(self):
        super().__init__()
        self.warm = []
        self.during_summary = lambda: None

    def warm_up(self, system, messages=()):
        self.warm.append((system, list(messages)))

    def summarize_session(self, transcript, logbook_tail, so_far="", stop=None):
        self.during_summary()
        if stop is not None and stop():
            raise SummaryInterrupted
        return super().summarize_session(transcript, logbook_tail, so_far) + "\nThe blue key."


@pytest.fixture
def app(config):
    config.history_limit = 8
    config.checkpoint_every_turns = 0
    events = []
    app = NPCApp(config, llm=Llm(), transcriber=FakeTranscriber(), recorder=FakeRecorder(),
                 speaker=FakeSpeaker(), on_event=events.append)
    app.events = events
    app.start()
    drain(app)
    app.llm.warm.clear()
    yield app
    app._queue.put(None)


def say(app, *lines):
    for line in lines:
        app.handle_line(f"/say {line}")
        drain(app)


def test_old_lines_are_summarized_before_they_are_dropped(app):
    say(app, "one", "two", "three")
    assert not app.llm.summarize_calls
    say(app, "four")
    assert "one" in app.llm.summarize_calls[0][0]
    assert len(app.history) == 4
    system, messages = app.llm.warm[-1]  # read in advance, so the next reply is fast
    assert "The blue key." in system and messages == app.history.as_messages()
    say(app, "five")
    assert len(app.llm.summarize_calls) == 1  # not again until it is full


def test_a_player_who_starts_talking_goes_first(app):
    app.llm.during_summary = app.on_ptt_press
    say(app, "one", "two", "three", "four")
    assert app.state is State.RECORDING
    assert len(app.history) == 8 and not app.llm.summarize_calls
    assert not of_type(app, ErrorOccurred)
    app.llm.during_summary = lambda: None
    app.on_ptt_release()
    drain(app)
    assert "one" in app.llm.summarize_calls[0][0]  # nothing was lost
    assert len(app.history) == 4


def test_a_conversation_without_pauses_is_summarized_in_the_end(app):
    app.llm.during_summary = lambda: app.state is State.IDLE and app.on_ptt_press()
    say(app, "one", "two", "three", "four")
    for _ in range(2):
        app.on_ptt_release()
        drain(app)
    assert len(app.llm.summarize_calls) == 1 and len(app.history) == 4


def test_a_failed_summary_keeps_the_turns_for_the_next_one(app):
    def broken():
        raise RuntimeError("server is down")

    app.llm.during_summary = broken
    say(app, "one", "two", "three", "four")
    # not in the logbook, so not forgotten either...
    assert len(app.history) == 8 and of_type(app, ErrorOccurred)
    say(app, "five", "six")
    assert len(app.history) < 12  # ...unless the prompt would get too long
    app.llm.during_summary = lambda: None
    say(app, "seven", "eight")
    assert "one" in app.llm.summarize_calls[0][0]
