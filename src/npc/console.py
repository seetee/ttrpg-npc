"""The terminal prompt: it says what typing does, shows what waits for the GM,
and offers keys only while they mean something."""

from __future__ import annotations

from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings

from .app import COMMANDS
from .events import State
from .session.prompt import MOODS

STATE_WORDS = {State.IDLE: "ready", State.RECORDING: "listening",
               State.PROCESSING: "thinking", State.SPEAKING: "speaking"}
DECISION_KEYS = {"f2": ("Reveal", "/reveal"), "f3": ("Not now", "/later"),
                 "f4": ("Refuse", "/refuse")}


def prompt_text(app) -> str:
    return f"note to {app.npc_name.split()[0]}> "


def status_bar(app) -> str:
    slot = app.active
    parts = [slot.name, STATE_WORDS[app.state]]
    if slot.mood:
        parts.append(slot.mood)
    if slot.wrap_up:
        parts.append("wraps up next")
    if slot.pending_secret:
        keys = " · ".join(f"{key.upper()} {word}"
                          for key, (word, _) in DECISION_KEYS.items())
        parts.append(f"asks about {slot.pending_secret}:  {keys}")
    else:
        waiting = [s.name.split()[0] for s in app.roster.values() if s.pending_secret]
        parts.append(f"{', '.join(waiting)} waits for a decision (/npc)" if waiting
                     else "/ for commands")
    return " " + " | ".join(parts)


def key_bindings(app) -> KeyBindings:
    bindings = KeyBindings()
    pending = Condition(lambda: bool(app.active.pending_secret))
    for key, (_, command) in DECISION_KEYS.items():
        @bindings.add(key, filter=pending)
        def decide(_event, command=command):
            app.handle_line(command)
    return bindings


class CommandCompleter(Completer):
    def __init__(self, app):
        self.app = app

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if not text.startswith("/"):
            return  # a note to the NPC is free text
        command, space, typed = text.partition(" ")
        if not space:
            choices, typed = {c: what for c, (_, what) in COMMANDS.items()}, command
        else:
            choices = self._arguments(command)
        for choice, meta in choices.items():
            if choice.lower().startswith(typed.lower()):
                yield Completion(choice, -len(typed), display_meta=meta)

    def _arguments(self, command: str) -> dict[str, str]:
        match command:
            case "/npc":
                return {s.name: "" for s in self.app.roster.values()
                        if s is not self.app.active}
            case "/mood":
                return {**dict.fromkeys(MOODS, "until you change it"),
                        "wrap-up": "the next reply ends the conversation"}
            case "/reveal":
                return {s.id: s.hint for s in self.app.active.secrets.locked()}
        return {}
