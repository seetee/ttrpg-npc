"""A session that ends the wrong way still reaches the logbook."""

from datetime import datetime

import pytest

from npc.app import NPCApp
from npc.cli import end_session, rescue_sessions
from npc.events import ErrorOccurred
from npc.session.logbook import Transcript, Unsaved

from test_app_pipeline import FakeLLM, drain, of_type


class DeadLlm(FakeLLM):
    def summarize_session(self, *_args, **_kwargs):
        raise RuntimeError("server is down")


@pytest.fixture
def two_npcs(config):
    (config.campaign_dir / "characters").mkdir()
    (config.campaign_dir / "characters" / "tokk.md").write_text("# Tokk\n", encoding="utf-8")
    return config


def open_app(config, llm=None):
    events = []
    app = NPCApp(config, llm=llm or FakeLLM(), on_event=events.append)
    app.events = events
    return app


def play(config, *lines, llm=None):
    """A session that is still open; dropping it is a closed window."""
    app = open_app(config, llm)
    app.start()
    for line in lines:
        app.handle_line(line)
        drain(app)
    return app


def left(config):
    return Unsaved.left_behind(config.sessions_dir)


def never(_question):
    raise AssertionError("asked for no reason")


def test_a_closed_window_is_rescued_into_its_own_session(two_npcs):
    first = play(two_npcs, "/say I spit on your altar", "/npc tokk", "/say A cog for you")
    old, = left(two_npcs)
    old.date = "2026-01-02"
    old.write(old.npcs)

    questions = []
    app = open_app(two_npcs)
    assert app.session_no == first.session_no + 1  # never the number of the lost one
    rescue_sessions(app, ask=lambda q: questions.append(q) or "")
    assert "2026-01-02 (2 lines)" in questions[0] and "Tokk" in questions[0]
    for slot, own, other in ((app.roster["character"], "altar", "cog"),
                             (app.roster["tokk"], "cog", "altar")):
        assert f"## Session {first.session_no} — 2026-01-02" in slot.logbook.path.read_text()
        told, = [call[0] for call in app.llm.summarize_calls if own in call[0]]
        assert other not in told  # an NPC never learns what another was told
        assert not slot.turns and not app.has_unsaved_turns
    assert app.session_no == first.session_no + 1
    assert not left(two_npcs)
    rescue_sessions(open_app(two_npcs), ask=never)


def test_no_means_no_and_an_interrupted_question_is_asked_again(config):
    app = play(config, "/say hello")
    transcript = app.transcript.path.read_text()

    def interrupted(_question):
        raise KeyboardInterrupt

    rescue_sessions(open_app(config), ask=interrupted)
    assert left(config)
    later = open_app(config)
    rescue_sessions(later, ask=lambda _q: "n")
    assert not left(config) and not later.llm.summarize_calls
    assert app.transcript.path.read_text() == transcript


def test_a_failed_rescue_is_kept_and_never_mixed_with_the_new_session(config):
    play(config, "/say the lost line")
    app = open_app(config, DeadLlm())
    rescue_sessions(app, ask=lambda _q: "y")
    assert of_type(app, ErrorOccurred)
    app.start()
    app.handle_line("/say the new line")
    drain(app)
    lost, new = sorted(left(config), key=lambda old: old.session_no)
    assert "the lost line" in str(lost.npcs) and "the new line" not in str(lost.npcs)
    assert "the new line" in str(new.npcs) and new.session_no == lost.session_no + 1


@pytest.mark.parametrize("command", ["/quit", "/exit"])
@pytest.mark.parametrize("answer,written,kept", [("", 1, 0), ("n", 0, 0), (None, 0, 1)])
def test_leaving_asks_first(config, command, answer, written, kept):
    def ask(_question):
        if answer is None:
            raise EOFError
        return answer

    app = play(config, "/say hello")
    end_session(app, app.handle_line(command), ask=ask)
    assert len(app.llm.summarize_calls) == written
    assert len(left(config)) == kept


@pytest.mark.parametrize("lines", [(), ("be colder",), ("/say hello", "/save")])
def test_nothing_unsaved_means_no_question(config, lines):
    app = play(config, *lines)
    assert not left(config)
    end_session(app, app.handle_line("/quit"), ask=never)


def test_a_damaged_file_never_stops_the_game(config):
    config.sessions_dir.mkdir(exist_ok=True)
    for i, text in enumerate(("", "[]", '{"session_no": 1, "date": "x", "npcs": []}')):
        (config.sessions_dir / f"{i}-unsaved.json").write_text(text)
    rescue_sessions(open_app(config), ask=never)


def test_two_sessions_in_one_minute_keep_their_own_transcripts(tmp_path):
    now = datetime(2026, 12, 30, 17, 48)
    paths = []
    for _ in range(3):
        transcript = Transcript(tmp_path, now)
        transcript.append_turn("PLAYER", "hello")
        paths.append(transcript.path)
    assert len(set(paths)) == 3
