"""Failures and long sessions: nothing is lost, nothing leaks, nothing hangs."""

import threading

import numpy as np
import pytest
from test_app_pipeline import FakeLLM, FakeSpeaker

from npc.app import NPCApp
from npc.audio.player import AudioPlayer, PlaybackError
from npc.cli import end_session
from npc.config import ConfigError, load_config
from npc.events import ErrorOccurred, LogbookWritten, NpcReplied, SecretNote, SecretResolved
from npc.overlay import origin_allowed
from npc.session.logbook import Logbook
from npc.session.prompt import strip_decoration
from npc.session.secrets import MarkerScrubber, find_markers, strip_markers
from npc.tts import PiperSpeaker

SECRET = "## {id}\nhint: about the {id}\n\nThe body.\n"


def make_app(config, **kwargs):
    events = []
    app = NPCApp(config, llm=kwargs.pop("llm", FakeLLM()), on_event=events.append, **kwargs)
    app.events = events
    return app


def of_type(app, kind):
    return [e for e in app.events if isinstance(e, kind)]


# ---------- summaries ----------

def test_long_session_is_summarized_in_pieces_that_fit(config):
    app = make_app(config)
    slot = app.active
    lines = [f"line {i} " + "x" * 200 for i in range(300)]
    slot.turns = [("PLAYER", line) for line in lines]
    slot.player_turns, slot.dirty = 300, True
    seen = []

    def summarize(transcript, background, so_far="", stop=None):
        seen.append((transcript, so_far))
        return f"summary {len(seen)}"

    app.llm.summarize_session = summarize
    assert app._write_logbook_entries("save")
    assert len(seen) > 1
    assert all(len(text) < 4096 * 3 for text, _ in seen)
    everything = "\n".join(text for text, _ in seen)
    assert all(line in everything for line in lines)  # not one turn dropped
    assert [so_far for _, so_far in seen[1:3]] == ["summary 1", "summary 2"]
    assert slot.logbook.entry(app.session_no) == f"summary {len(seen)}"


def test_large_context_window_drops_no_turns(config):
    config.llm.num_ctx = 16384
    app = make_app(config)
    lines = [f"line {i} " + "x" * 200 for i in range(300)]
    app.active.turns = [("PLAYER", line) for line in lines]
    app.active.player_turns, app.active.dirty = 300, True
    app._write_logbook_entries("save")
    everything = "\n".join(text for text, _ in app.llm.summarize_calls)
    assert all(line in everything for line in lines)


def test_failed_summary_keeps_turns_for_a_retry(config):
    app = make_app(config)
    app.start()
    app.handle_line("/say hello")
    app._queue.join()
    works = app.llm.summarize_session

    def down(*_args):
        raise RuntimeError("server is down")

    app.llm.summarize_session = down
    questions = []

    def answer(question):
        questions.append(question)
        app.llm.summarize_session = works
        return ""

    end_session(app, "end", ask=answer)
    assert len(questions) == 1
    assert any("server is down" in e.message for e in of_type(app, ErrorOccurred))
    assert len(of_type(app, LogbookWritten)) == 1


@pytest.mark.parametrize("answer,written", [("", 1), ("n", 0)])
def test_ctrl_c_asks_before_dropping_the_summary(config, answer, written):
    app = make_app(config)
    app.start()
    app.handle_line("/say hello")
    app._queue.join()
    end_session(app, "interrupt", ask=lambda _q: answer)
    assert len(of_type(app, LogbookWritten)) == written


def test_logbook_entry_and_tail_before(tmp_path):
    book = Logbook(tmp_path / "logbook.md")
    book.upsert_entry(1, "2026-01-01", "first")
    book.upsert_entry(2, "2026-01-08", "second")
    assert book.entry(2) == "second"
    assert book.entry(3) == ""
    assert "second" not in book.tail(3, before=2)


# ---------- files edited mid-session ----------

def test_reveal_keeps_edits_made_since_loading(config):
    path = config.campaign_dir / "secrets.md"
    path.write_text(SECRET.format(id="tomb"))
    app = make_app(config)
    path.write_text(SECRET.format(id="tomb") + "\n" + SECRET.format(id="new-clue"))
    app._unlock_secret(app.active, "tomb")
    text = path.read_text()
    assert "new-clue" in text
    assert "revealed: session" in text


def test_reveal_never_overwrites_a_file_it_cannot_parse(config):
    path = config.campaign_dir / "secrets.md"
    path.write_text(SECRET.format(id="tomb"))
    app = make_app(config)
    path.write_text("## tomb\nhalf-written")
    app._unlock_secret(app.active, "tomb")
    assert path.read_text() == "## tomb\nhalf-written"
    assert any("left untouched" in e.message for e in of_type(app, SecretNote))


def test_reload_survives_a_file_that_is_not_utf8(config):
    app = make_app(config)
    before = app.character
    config.character_file.write_bytes("# Åsa".encode("latin-1"))
    assert app.handle_line("/reload") == "ok"
    assert app.character == before
    assert any("not UTF-8" in e.message for e in of_type(app, ErrorOccurred))


def test_config_that_is_not_utf8_is_a_config_error(config):
    (config.campaign_dir / "config.toml").write_bytes("# å".encode("latin-1"))
    with pytest.raises(ConfigError, match="UTF-8"):
        load_config(config.campaign_dir)


# ---------- secrets ----------

def test_yes_decides_the_secret_it_was_typed_for(config):
    root = config.campaign_dir
    (root / "secrets.md").write_text(SECRET.format(id="tomb"))
    (root / "characters").mkdir()
    (root / "characters" / "korval.md").write_text("# Korval\n")
    (root / "secrets").mkdir()
    (root / "secrets" / "korval.md").write_text(SECRET.format(id="vault"))
    app = make_app(config, speaker=FakeSpeaker())
    app.roster["character"].pending_secret = "tomb"
    app.roster["korval"].pending_secret = "vault"
    app.handle_line("/npc korval")
    app.handle_line("/yes")
    app.start()
    app._queue.join()
    assert [e.secret_id for e in of_type(app, SecretResolved)] == ["tomb"]
    assert app.roster["korval"].pending_secret == "vault"
    assert app.speaker.spoken == []  # never delivered in Korval's voice


MALFORMED = ["Hm. Wait. [CHECK:duke-tomb", "Hm. Wait. (CHECK:duke-tomb)",
             "Hm. Wait. CHECK:duke-tomb", "Hm. Wait. [check: duke-tomb"]


@pytest.mark.parametrize("raw", MALFORMED)
def test_malformed_marker_never_reaches_the_table(raw):
    assert find_markers(raw) == ["duke-tomb"]
    assert strip_decoration(strip_markers(raw)) == "Hm. Wait."
    scrubber = MarkerScrubber()  # worst case: one character at a time
    shown = "".join(scrubber.feed(c) for c in raw) + scrubber.flush()
    assert shown.strip() == "Hm. Wait."


def test_ordinary_speech_is_not_a_marker():
    text = "Check: is the door locked? CHEERS, (check it) I say."
    assert find_markers(text) == []
    scrubber = MarkerScrubber()
    assert "".join(scrubber.feed(c) for c in text) + scrubber.flush() == text


# ---------- audio ----------

class BrokenPlayer:
    def play(self, samples, sample_rate):
        raise PlaybackError("cannot play audio: unplugged")

    def stop(self):
        pass


def make_speaker(player):
    speaker = PiperSpeaker.__new__(PiperSpeaker)
    speaker._player = player
    speaker._cancel = threading.Event()
    speaker.synthesize = lambda text: (np.ones(10, dtype=np.int16), 22_050)
    return speaker


def test_lost_audio_device_never_hangs_a_long_reply():
    speaker = make_speaker(BrokenPlayer())
    raised = []

    def run():
        try:
            speaker.say_stream(f"sentence {i}" for i in range(10))
        except PlaybackError as e:
            raised.append(e)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(5)
    assert not thread.is_alive()
    assert len(raised) == 1


def test_lost_audio_device_still_records_the_whole_reply(config):
    llm = FakeLLM()
    llm.chat_stream = lambda system, messages: iter(
        ["The first sentence is long enough. ", "And so is the second sentence."])
    app = make_app(config, llm=llm, speaker=make_speaker(BrokenPlayer()))
    app._respond_to_player("hello")
    assert of_type(app, NpcReplied)[0].text == (
        "The first sentence is long enough. And so is the second sentence.")
    assert any("unplugged" in e.message for e in of_type(app, ErrorOccurred))


def test_player_opens_a_fresh_stream_after_a_failure():
    class DeadStream:
        active = True

        def write(self, block):
            raise OSError("device gone")

    player = AudioPlayer()
    player._stream, player._rate = DeadStream(), 22_050
    with pytest.raises(PlaybackError):
        player.play(np.ones(10, dtype=np.int16), 22_050)
    assert player._stream is None


# ---------- overlay ----------

@pytest.mark.parametrize("origin,host,listen,ok", [
    (None, "127.0.0.1:8765", "127.0.0.1", True),                       # not a browser
    ("http://127.0.0.1:8765", "127.0.0.1:8765", "127.0.0.1", True),
    ("http://localhost:8765", "localhost:8765", "127.0.0.1", True),
    ("https://evil.example", "127.0.0.1:8765", "127.0.0.1", False),
    ("null", "127.0.0.1:8765", "127.0.0.1", False),
    ("http://evil.example:8765", "evil.example:8765", "127.0.0.1", False),  # DNS rebinding
    ("http://192.168.1.5:8765", "192.168.1.5:8765", "0.0.0.0", True),  # the tablet
    ("https://evil.example", "192.168.1.5:8765", "0.0.0.0", False),
])
def test_only_our_own_page_may_connect(origin, host, listen, ok):
    assert origin_allowed(origin, host, listen) is ok
