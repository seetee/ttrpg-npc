"""Moods: one press changes how the NPC answers."""

import pytest
from test_app_pipeline import (
    FakeLLM,
    FakeRecorder,
    FakeSpeaker,
    FakeTranscriber,
    drain,
    of_type,
)

from npc.app import NPCApp
from npc.events import Info
from npc.session.prompt import MOODS, WRAP_UP


@pytest.fixture
def app(config):
    events = []
    app = NPCApp(config, llm=FakeLLM(), transcriber=FakeTranscriber(),
                 recorder=FakeRecorder(), speaker=FakeSpeaker(),
                 on_event=events.append)
    app.events = events
    app.start()
    yield app
    app._queue.put(None)


def last_messages(app):
    return "\n".join(m["content"] for m in app.llm.calls[-1][1])


def test_a_new_mood_replaces_the_old_and_the_same_again_clears_it(app):
    app.handle_line("/mood friendlier")
    app.handle_line("/mood colder")
    app.handle_line("/say hello")
    drain(app)
    assert MOODS["colder"] in last_messages(app)
    assert MOODS["friendlier"] not in last_messages(app)
    assert app.ooc_notes == []  # a mood is not a standing note

    app.handle_line("/mood colder")
    app.handle_line("/say hello again")
    drain(app)
    assert MOODS["colder"] not in last_messages(app)


def test_wrap_up_lasts_for_one_reply(app):
    app.handle_line("/mood wrap-up")
    app.handle_line("/say goodbye then")
    drain(app)
    assert WRAP_UP in last_messages(app)
    app.handle_line("/say wait")
    drain(app)
    assert WRAP_UP not in last_messages(app)


def test_unknown_mood_explains_itself(app):
    app.handle_line("/mood sleepy")
    drain(app)
    assert "friendlier" in of_type(app, Info)[-1].message
