"""The prompt, the status bar, the decision keys and Tab completion."""

import pytest
from prompt_toolkit.document import Document
from test_app_pipeline import FakeLLM, FakeSpeaker, drain, of_type

from npc.app import COMMANDS, HELP, NPCApp
from npc.console import CommandCompleter, key_bindings, prompt_text, status_bar
from npc.events import SecretNote

SECRETS = """## harbor-ledger
hint: who pays for the night shipments

The harbormaster.

## old-well
hint: what is in the well

Bones.
"""


@pytest.fixture
def app(config):
    config.campaign_dir.joinpath("secrets.md").write_text(SECRETS)
    config.characters_dir.mkdir(exist_ok=True)
    config.characters_dir.joinpath("korval.md").write_text("# Korval\n")
    events = []
    app = NPCApp(config, llm=FakeLLM(), speaker=FakeSpeaker(), on_event=events.append)
    app.events = events
    app.start()
    yield app
    app._queue.put(None)


def revealed(app, secret_id):
    return bool(app.active.secrets.get(secret_id).revealed)


def complete(app, text):
    found = CommandCompleter(app).get_completions(Document(text), None)
    return [c.text for c in found]


def test_the_prompt_says_what_typing_does(app):
    assert prompt_text(app) == "note to Vess> "


def test_the_bar_offers_keys_only_while_a_secret_waits(app):
    assert "F2" not in status_bar(app)
    app.active.pending_secret = "harbor-ledger"
    assert "harbor-ledger:  F2 Reveal · F3 Not now · F4 Refuse" in status_bar(app)


def test_the_bar_remembers_a_decision_owed_to_someone_else(app):
    app.active.pending_secret = "harbor-ledger"
    app.next_npc()
    drain(app)
    assert "Vess waits for a decision" in status_bar(app)


def press(app, key):
    binding, = [b for b in key_bindings(app).bindings if b.keys[0].value == key]
    if binding.filter():
        binding.handler(None)
    drain(app)


@pytest.mark.parametrize("key,is_revealed,is_denied", [
    ("f2", True, False), ("f3", False, False), ("f4", False, True)])
def test_the_keys_decide(app, key, is_revealed, is_denied):
    press(app, key)
    assert of_type(app, SecretNote) == []  # nothing waits: the key does nothing
    app.active.pending_secret = "harbor-ledger"
    press(app, key)
    assert revealed(app, "harbor-ledger") is is_revealed
    assert ("harbor-ledger" in app.active.denied_secrets) is is_denied
    assert app.active.pending_secret is None


# ---------- /reveal: alone, with a note, with an id ----------

@pytest.mark.parametrize("line", ["/reveal", "/reveal but only vaguely", "/yes"])
def test_reveal_approves_what_is_pending(app, line):
    app.active.pending_secret = "harbor-ledger"
    app.handle_line(line)
    drain(app)
    assert revealed(app, "harbor-ledger")


def test_a_mistyped_id_never_reveals_the_pending_secret(app):
    app.active.pending_secret = "harbor-ledger"
    app.handle_line("/reveal old-wel")
    drain(app)
    assert not revealed(app, "harbor-ledger") and not revealed(app, "old-well")
    assert "unknown secret" in of_type(app, SecretNote)[-1].message


def test_reveal_with_an_id_unlocks_that_one(app):
    app.active.pending_secret = "harbor-ledger"
    app.handle_line("/reveal old-well")
    drain(app)
    assert revealed(app, "old-well") and not revealed(app, "harbor-ledger")


def test_reveal_with_nothing_pending_points_to_the_list(app):
    app.handle_line("/reveal")
    drain(app)
    assert "/secrets" in of_type(app, SecretNote)[-1].message


# ---------- Tab ----------

def test_tab_completes_commands_names_moods_and_ids(app):
    assert complete(app, "/re") == ["/reveal", "/refuse", "/reload"]
    assert complete(app, "/npc k") == ["Korval"]
    assert complete(app, "/mood w") == ["wrap-up"]
    assert complete(app, "/reveal o") == ["old-well"]


def test_a_note_is_never_completed(app):
    assert complete(app, "say") == []


def test_help_lists_every_command():
    assert all(command in HELP for command in COMMANDS)
