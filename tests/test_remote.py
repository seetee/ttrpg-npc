"""The control API and the Stream Deck page."""

import json
import re
from http.client import HTTPConnection

import pytest
from test_app_pipeline import (
    FakeLLM,
    FakeRecorder,
    FakeSpeaker,
    FakeTranscriber,
    drain,
)

from npc import deck
from npc.app import NPCApp
from npc.events import State
from npc.remote import BUTTONS, HOST, RemoteServer, setup_page, snapshot

SECRETS = "## harbor-ledger\nhint: who pays for the night shipments\n\nThe harbormaster.\n"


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


# ---------- the API ----------

@pytest.fixture
def server(app):
    server = RemoteServer(app, port=0)
    server.start()
    yield server
    server.stop()


def request(server, method, path, body=None, **headers):
    connection = HTTPConnection(HOST, server.port, timeout=5)
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


def press(server, button):
    return request(server, "POST", "/api/press", json.dumps({"button": button}))


def with_pending_secret(app):
    app.config.campaign_dir.joinpath("secrets.md").write_text(SECRETS)
    app.handle_line("/reload")
    app.active.pending_secret = "harbor-ledger"


def test_it_only_listens_on_this_computer(server):
    assert server._server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Host": "evil.example:8766"},  # DNS rebinding: a plain GET has no Origin
    {"Host": "127.evil.example"},
    {"Host": "[broken"},
])
def test_websites_can_neither_read_nor_press(app, server, headers):
    assert request(server, "GET", "/api/state", **headers)[0] == 403
    body = json.dumps({"button": "talk"})
    assert request(server, "POST", "/api/press", body, **headers)[0] == 403
    assert app.state is State.IDLE


@pytest.mark.parametrize("body", ["", "{", "[]", "{}", '{"button": "self-destruct"}',
                                  '{"button": ["talk"]}', "x" * 300_000])
def test_nonsense_is_refused_with_the_list_of_buttons(server, body):
    status, text = request(server, "POST", "/api/press", body)
    assert status == 400
    assert json.loads(text)["buttons"] == list(BUTTONS)


def test_talk_twice_records_and_sends(app, server):
    assert press(server, "talk")[0] == 200
    assert app.state is State.RECORDING
    press(server, "talk")
    drain(app)
    assert app.speaker.spoken == ["Greetings, traveler."]


def test_stop_drops_a_recording_made_by_mistake(app, server):
    while_closing = []
    close = app.recorder.stop
    app.recorder.stop = lambda: while_closing.append(app.state) or close()
    press(server, "talk")
    press(server, "stop")
    assert while_closing == [State.PROCESSING]  # a new press has to wait
    drain(app)
    assert app.state is State.IDLE
    assert app.llm.calls == []


def test_stop_silences_the_npc(app, server):
    app._state = State.SPEAKING
    press(server, "stop")
    assert app.speaker.stopped == 1
    app._state = State.IDLE


@pytest.mark.parametrize("button,revealed,denied", [
    ("reveal", True, False), ("refuse", False, True), ("later", False, False)])
def test_one_press_answers_a_secret_request(app, server, button, revealed, denied):
    with_pending_secret(app)
    state = json.loads(request(server, "GET", "/api/state")[1])
    assert state["secret"] == {"id": "harbor-ledger",
                               "hint": "who pays for the night shipments"}
    assert state["labels"]["reveal"] == "Reveal\nharbor-\nledger"

    press(server, button)
    drain(app)
    assert bool(app.active.secrets.get("harbor-ledger").revealed) is revealed
    assert ("harbor-ledger" in app.active.denied_secrets) is denied
    assert snapshot(app)["labels"]["reveal"] == ""


def test_next_goes_round_and_two_quick_presses_move_two_steps(app, server):
    characters = app.config.characters_dir
    characters.mkdir(exist_ok=True)
    for name in ("Korval", "Tokk"):
        (characters / f"{name.lower()}.md").write_text(f"# {name}\n")
    app.handle_line("/reload")
    first = app.active
    press(server, "next")
    press(server, "next")
    drain(app)
    assert app.npc_name == "Tokk"
    press(server, "next")
    drain(app)
    assert app.active is first


def test_the_active_mood_is_marked_with_a_sign_not_a_colour(app, server):
    press(server, "colder")
    drain(app)
    labels = snapshot(app)["labels"]
    assert labels["colder"] == "✓\nColder"
    assert labels["friendlier"] == "Friendlier"


def test_every_button_has_a_label(app):
    assert snapshot(app)["labels"].keys() == BUTTONS.keys()


def test_setup_page(server):
    assert "The overlay is off" in request(server, "GET", "/setup")[1]
    assert 'href="http://127.0.0.1:8765/?tv&amp;layer-name=NPC' in setup_page(
        "http://127.0.0.1:8765")


# ---------- the panel ----------

def test_panel_has_every_button_and_only_local_files(server):
    page = request(server, "GET", "/")[1]
    assert sorted(re.findall(r'data-button="([^"]+)"', page)) == sorted(BUTTONS)
    for path in re.findall(r'(?:src|href)="([^"]+)"', page):
        assert path.startswith("/") and request(server, "GET", path)[0] == 200, path


def test_the_service_worker_never_stores_secrets(server):
    worker = request(server, "GET", "/sw.js")[1]
    shell = re.search(r"SHELL = \[(.*?)\]", worker)[1]
    assert "api" not in shell
    assert all(request(server, "GET", p)[0] == 200 for p in re.findall(r'"([^"]+)"', shell))


def test_the_panel_decides_the_secret_it_shows(app, server):
    with_pending_secret(app)
    old = json.dumps({"button": "reveal", "secret": "seen-a-moment-ago"})
    assert request(server, "POST", "/api/press", old)[0] == 409
    drain(app)
    assert app.active.pending_secret == "harbor-ledger"
    now = json.dumps({"button": "reveal", "secret": "harbor-ledger"})
    assert request(server, "POST", "/api/press", now)[0] == 200


def test_state_has_the_last_exchange_without_gm_notes(app, server):
    app.handle_line('/say He said "run" to me')
    app.handle_line("be more hostile")
    drain(app)
    state = snapshot(app)
    assert state["player"] == 'He said "run" to me'
    assert state["reply"] == "Greetings, traveler."


def save(server, card, text, **changes):
    body = json.dumps({"stem": card["stem"], "before": card["text"], "text": text} | changes)
    status, answer = request(server, "POST", "/api/card", body)
    return status, json.loads(answer)


def test_saving_a_card_applies_at_once(app, server):
    card = json.loads(request(server, "GET", "/api/card")[1])
    assert save(server, card, "# Vess the Åldrig\n\nA priest.\n")[0] == 200
    assert app.active.path.read_text(encoding="utf-8") == "# Vess the Åldrig\n\nA priest.\n"
    assert app.npc_name == "Vess the Åldrig"


def test_a_card_changed_elsewhere_is_never_overwritten(app, server):
    card = json.loads(request(server, "GET", "/api/card")[1])
    app.active.path.write_text("# Mine\n")
    status, answer = save(server, card, "# Theirs\n")
    assert status == 409 and "changed somewhere else" in answer["error"]
    assert app.active.path.read_text() == "# Mine\n"


@pytest.mark.parametrize("text,changes,status", [
    ("no name", {}, 409), ("", {}, 409), ("# A\n", {"stem": "../../evil"}, 409),
    (["# A"], {}, 400)])
def test_a_bad_card_changes_nothing(app, server, text, changes, status):
    before = app.active.path.read_text()
    card = json.loads(request(server, "GET", "/api/card")[1])
    assert save(server, card, text, **changes)[0] == status
    assert app.active.path.read_text() == before


def test_websites_cannot_touch_the_card(server):
    evil = {"Origin": "https://evil.example"}
    assert request(server, "GET", "/api/card", **evil)[0] == 403
    assert request(server, "POST", "/api/card", "{}", **evil)[0] == 403


# ---------- npc deck ----------

def test_deck_page_presses_every_button_once(tmp_path):
    page = json.loads(deck.write_page(tmp_path).read_text())
    pressed = []
    for key in page["keys"].values():
        show, push = key["states"]["0"]["actions"]
        button = json.loads(push["settings"]["json"])["button"]
        assert show["settings"]["keys"] == f"labels.{button}"
        pressed.append(button)
    assert sorted(pressed) == sorted(BUTTONS)


def test_deck_page_is_never_overwritten(tmp_path):
    (tmp_path / "NPC.json").write_text("mine")
    with pytest.raises(FileExistsError):
        deck.write_page(tmp_path)
    assert (tmp_path / "NPC.json").read_text() == "mine"


def test_deck_asks_first(tmp_path, monkeypatch):
    from npc.cli import cmd_deck

    monkeypatch.setattr(deck, "PAGES_DIR", tmp_path)
    assert cmd_deck(None, ask=lambda _q: "") == 0
    assert list(tmp_path.iterdir()) == []
