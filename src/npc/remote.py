"""Local control API: what a Stream Deck, a script or a web panel talks to.

  GET  /api/state               who is active, what happens, what needs a decision
  POST /api/press {"button": …} press one of BUTTONS; with "secret": <id>, only
                                if that is still the one that waits
  GET  /api/card, POST          read and save the active NPC's character card
  GET  /                        the panel; /setup helps with OBS and Stream Deck

It carries secrets and takes commands, so it always binds loopback, on its own
port, and never the port the table's tablet can reach. Any website may send
requests to this machine, hence the Host and Origin checks on every request.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import urlsplit

from .config import ConfigError, read_text
from .events import State
from .overlay import is_loopback, origin_allowed
from .session.history import PLAYER_PREFIX
from .session.logbook import _atomic_write
from .session.prompt import MOODS

HOST = "127.0.0.1"
PORT = 8766
MAX_BODY = 256 * 1024  # a long character sheet
STATIC = {
    "/": ("panel.html", "text/html"),
    "/panel.css": ("panel.css", "text/css"),
    "/panel.js": ("panel.js", "text/javascript"),
    "/sw.js": ("sw.js", "text/javascript"),
    "/panel.webmanifest": ("panel.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}

BUTTONS: dict[str, Callable] = {
    "talk": lambda app: app.toggle_talk(),
    "stop": lambda app: app.stop_all(),
    "next": lambda app: app.next_npc(),
    "reveal": lambda app: app.handle_line("/reveal"),
    "later": lambda app: app.handle_line("/later"),
    "refuse": lambda app: app.handle_line("/refuse"),
    **{mood: lambda app, mood=mood: app.handle_line(f"/mood {mood}")
       for mood in (*MOODS, "wrap-up")},
}
STATE_WORDS = {State.IDLE: "Talk", State.RECORDING: "Listening",
               State.PROCESSING: "Thinking", State.SPEAKING: "Speaking"}


def snapshot(app) -> dict:
    """What a control surface shows. `labels` is the text for each button, ready
    to display; an empty label means that the button does nothing right now."""
    slot = app.active
    state = app.state
    secret = slot.secrets.get(slot.pending_secret) if slot.pending_secret else None
    slots = list(app.roster.values())
    following = slots[(slots.index(slot) + 1) % len(slots)]

    def short(name: str) -> str:
        return name.split()[0] if name.split() else name

    labels = {
        "talk": f"{short(slot.name)}\n{STATE_WORDS[state]}",
        "stop": "Stop" if state in (State.RECORDING, State.SPEAKING) else "",
        "next": f"Next\n{short(following.name)}" if len(slots) > 1 else "",
        "reveal": "Reveal\n" + secret.id.replace("-", "-\n") if secret else "",
        "later": "Not now" if secret else "",
        "refuse": "Refuse" if secret else "",
    }
    for mood in MOODS:
        labels[mood] = ("✓\n" if slot.mood == mood else "") + mood.capitalize()
    labels["wrap-up"] = ("✓\n" if slot.wrap_up else "") + "Wrap up"
    player, reply = _last_exchange(slot)
    return {
        "npc": slot.name, "state": str(state), "mood": slot.mood,
        "wrap_up": slot.wrap_up, "player": player, "reply": reply,
        "secret": {"id": secret.id, "hint": secret.hint} if secret else None,
        "labels": labels,
    }


def _last_exchange(slot) -> tuple[str, str]:
    player = reply = ""
    for message in slot.history.as_messages():
        if message["role"] == "assistant":
            reply = message["content"]
        elif message["content"].startswith(PLAYER_PREFIX):
            player, reply = message["content"].removeprefix(PLAYER_PREFIX)[:-1], ""
    return player, reply


def save_card(app, stem: str, before: str, text: str) -> str | None:
    """Returns why it was not saved. `before` is the text the editor started
    from: a card that was changed in another program is never overwritten."""
    slot = app.roster.get(stem)
    if slot is None:
        return "That NPC is no longer in the campaign."
    if not any(line.startswith("# ") and line[2:].strip() for line in text.splitlines()):
        return "Not saved: the card needs a name, on a line that starts with “# ”."
    if read_text(slot.path) != before:
        return ("Not saved: the file was changed somewhere else. Copy your text, "
                "then reload this page.")
    _atomic_write(slot.path, text)
    app.handle_line("/reload")
    return None


class RemoteServer:
    def __init__(self, app, overlay_url: str | None = None, port: int = PORT):
        class Handler(_Handler):
            pass

        Handler.app = app
        Handler.overlay_url = overlay_url
        self._server = ThreadingHTTPServer((HOST, port), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]

    def start(self) -> None:
        threading.Thread(target=self._server.serve_forever, args=(0.05,),
                         daemon=True, name="remote").start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class _Handler(BaseHTTPRequestHandler):
    app = None
    overlay_url: str | None = None
    timeout = 5  # a client that sends half a request must not keep a thread

    def do_GET(self) -> None:
        if not self._allowed():
            return
        match urlsplit(self.path).path:
            case "/api/state":
                self._json(HTTPStatus.OK, snapshot(self.app))
            case "/api/card":
                slot = self.app.active
                try:
                    text = read_text(slot.path)
                except (OSError, ConfigError) as e:
                    self._json(HTTPStatus.CONFLICT, {"error": str(e)})
                    return
                self._json(HTTPStatus.OK, {"stem": slot.stem, "name": slot.name,
                                           "text": text})
            case "/setup":
                self._send(HTTPStatus.OK, "text/html", setup_page(self.overlay_url))
            case path if path in STATIC:
                name, kind = STATIC[path]
                self._send(HTTPStatus.OK, kind, _static(name))
            case _:
                self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

    def do_POST(self) -> None:
        if not self._allowed():
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            match self.path:
                case "/api/press":
                    self._press(BUTTONS[data["button"]], data)
                case "/api/card":
                    self._save_card(data["stem"], data["before"], data["text"])
                case _:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})
        except (ValueError, KeyError, TypeError):
            self._json(HTTPStatus.BAD_REQUEST, {
                "error": 'send {"button": "<name>"}', "buttons": list(BUTTONS)})

    def _press(self, press: Callable, data: dict) -> None:
        if "secret" in data and data["secret"] != self.app.active.pending_secret:
            self._json(HTTPStatus.CONFLICT, {"error": "another secret waits now"})
            return
        press(self.app)
        self._json(HTTPStatus.OK, snapshot(self.app))

    def _save_card(self, stem: str, before: str, text: str) -> None:
        if not all(isinstance(value, str) for value in (stem, before, text)):
            raise TypeError
        try:
            problem = save_card(self.app, stem, before, text)
        except (OSError, ConfigError) as e:
            problem = f"Not saved: {e}"
        if problem:
            self._json(HTTPStatus.CONFLICT, {"error": problem})
        else:
            self._json(HTTPStatus.OK, {"saved": stem})

    def _allowed(self) -> bool:
        """A site whose name resolves to 127.0.0.1 sends no Origin with a plain
        GET, so the Host is checked by itself as well."""
        host = self.headers.get("Host", "")
        try:
            local = is_loopback(urlsplit(f"//{host}").hostname or "")
        except ValueError:
            local = False
        if local and origin_allowed(self.headers.get("Origin"), host, HOST):
            return True
        self._json(HTTPStatus.FORBIDDEN, {"error": "only this computer may do that"})
        return False

    def _json(self, status: HTTPStatus, data: dict) -> None:
        self._send(status, "application/json", json.dumps(data, ensure_ascii=False))

    def _send(self, status: HTTPStatus, kind: str, text: str) -> None:
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self'; connect-src 'self'; img-src 'self'; "
                         "manifest-src 'self'; form-action 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        """Quiet: the default prints every request into the GM's prompt."""


def _static(name: str) -> str:
    return (resources.files("npc") / "static" / name).read_text("utf-8")


def setup_page(overlay_url: str | None) -> str:
    page = _static("setup.html")
    if overlay_url is None:
        obs = ("<p>The overlay is off. Start with <code>npc run --overlay</code>, or set "
               "<code>enabled = true</code> under <code>[overlay]</code> in "
               "<code>config.toml</code>, then reload this page.</p>")
    else:
        link = (f"{overlay_url}/?tv&amp;layer-name=NPC&amp;layer-width=1200"
                "&amp;layer-height=900")
        obs = (f'<p><a class="drag" href="{link}">NPC overlay</a></p>'
               "<p>Drag this link into the OBS window. OBS asks once and then adds "
               "a browser source with the right name and size.</p>"
               "<p>Without a mouse: add a Browser source in OBS, "
               "1200 wide and 900 high, with this address:</p>"
               f"<p><code>{overlay_url}/?tv</code></p>")
    return page.replace("<!-- obs -->", obs)
