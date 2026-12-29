"""`npc new`: from one sentence to a character card.

The card is what a GM needs at the table, and no more: one sentence about who
they are, then what they want, how they act, what they would say and what they
know. Length does not make an NPC better; saying it plainly does. The secret
goes to the secrets file, never to the card, which the model reads."""

from __future__ import annotations

import re
from pathlib import Path

from .config import Config, read_text
from .llm import LlmError
from .session.secrets import Secret, SecretsSheet

# field → (label, what to ask for). The model gets the same words as the GM.
FIELDS = {
    "name": ("Name", "a new name that fits the world, not one from the text below"),
    "who": ("Who", "one sentence: age, trade, place"),
    "wants": ("Wants", "what they are after right now, one sentence"),
    "manner": ("Manner", "how they treat strangers, and one habit you can hear in their words, "
               "such as a pet phrase; no gestures"),
    "says": ("Would say", "two or three short lines they would say aloud, separated by /"),
    "knows": ("Knows", "harmless things the players can learn by asking, one or two "
              "sentences; nothing about the secret"),
    "secret": ("Secret", "one thing they hide, with the details: who, what, where"),
    "hint": ("Asked about", "the subject of the secret, in the words a player would use"),
    "looks": ("Looks", "one sentence for the GM to read aloud: what the players see first"),
}

DRAFT_SYSTEM = """\
You help a game master prepare an NPC for a tabletop RPG. Fill in the card in
English, in plain words, at most 25 words per field. Be concrete: names, places
and things, not moods. Keep to the world below, and do not contradict it.

{fields}
"""


# Its own request: next to the rest of the card, the hint drifted away from the
# secret, and any example from a fantasy world was copied word for word.
HINT_SYSTEM = """\
Name the subject of a secret, so that someone can recognise a question about it
without learning the answer. Two to six words, no names of culprits, no details.

Secret: The baker waters down the milk since her cow died in March.
Subject: the taste of the baker's milk
Secret: Rolf sold the church bell and hung a painted wooden one in the tower.
Subject: why the church bell is silent
"""


def draft(llm, idea: str, adventure: str, card: dict[str, str] | None = None,
          only: str | None = None) -> dict[str, str]:
    """A new card, or with `only` a new version of that one field."""
    if only == "hint":
        return {**card, "hint": _hint(llm, card["secret"])}
    wanted = [only] if only else [f for f in FIELDS if f != "hint"]
    system = DRAFT_SYSTEM.format(
        fields="\n".join(f"- {name}: {FIELDS[name][1]}" for name in wanted))
    if adventure.strip():
        system += f"\n# The world\n\n{adventure.strip()}\n"
    request = f"The NPC: {idea}"
    if only:
        rest = "\n".join(f"{k}: {v}" for k, v in card.items() if v and k != only)
        request += (f"\n\nThe card so far:\n{rest}\n\nWrite a new {only}, clearly "
                    f"different from this one: {card[only]}")
    schema = {"type": "object", "required": wanted, "additionalProperties": False,
              "properties": {name: {"type": "string"} for name in wanted}}
    answer = llm.chat_json(system, request, schema)
    card = {**(card or dict.fromkeys(FIELDS, "")),
            **{name: " ".join(str(answer.get(name, "")).split()) for name in wanted}}
    if "secret" in wanted:
        card["hint"] = _hint(llm, card["secret"])
    return card


def _hint(llm, secret: str) -> str:
    if not secret:
        return ""
    answer = llm.chat_json(HINT_SYSTEM, f"Secret: {secret}\nSubject:", {
        "type": "object", "required": ["subject"], "additionalProperties": False,
        "properties": {"subject": {"type": "string"}}})
    return " ".join(str(answer.get("subject", "")).split())


def lines_said(card: dict[str, str]) -> list[str]:
    return [line for part in card["says"].split("/") if (line := part.strip(' "“”'))]


def card_markdown(card: dict[str, str]) -> str:
    """The character sheet. The looks are a comment: for the GM, not the model."""
    parts = [f"# {card['name']}"]
    if card["looks"]:
        parts.append(f"<!-- Looks: {card['looks'].replace('--', '–')} -->")
    parts.append(card["who"])
    parts += [f"**{FIELDS[f][0]}:** {card[f]}" for f in ("wants", "manner", "knows") if card[f]]
    if said := lines_said(card):
        parts.append("**Would say** (the tone, not lines to repeat):\n\n"
                     + "\n".join(f'- "{line}"' for line in said))
    return "\n\n".join(parts) + "\n"


def slug(text: str, fallback: str) -> str:
    """A file name or secret id: lowercase letters, digits and dashes."""
    import unicodedata

    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "-".join(re.findall(r"[a-z0-9]+", ascii_text.lower())[:4]) or fallback


def save_card(card: dict[str, str], config: Config) -> list[Path]:
    """Write the card, and its secret if it has one. Never overwrites."""
    if bool(card["secret"]) != bool(card["hint"]):
        raise ValueError("the secret (7) and what it is asked about (8) need each other; "
                         "fill in both, or leave both out with -")
    stem = slug(card["name"], "npc")
    path = config.characters_dir / f"{stem}.md"
    secrets_path = config.campaign_dir / "secrets" / f"{stem}.md"
    if stem == "character" or path.exists() or secrets_path.exists():
        raise FileExistsError(f"there is already an NPC called {stem}; change the name")
    path.parent.mkdir(exist_ok=True)
    written = []
    if card["secret"]:
        SecretsSheet(preamble=f"# Secrets — {card['name']}", entries=[Secret(
            id=slug(card["hint"], "secret"), hint=card["hint"], body=card["secret"],
        )]).save(secrets_path)
        written.append(secrets_path)
    path.write_text(card_markdown(card), encoding="utf-8")
    return [path, *written]


HELP = """\
  Enter        save it
  4            write a new version of line 4
  4 <text>     use your own words for line 4 (4 - leaves it out)
  hear         listen to what they would say
  quit         throw it away"""


def run_new(config: Config, idea: str, llm, speak=None, ask=input, out=print) -> list[Path]:
    """Draft, adjust, save. Without a model the same card is filled in by hand."""
    adventure = read_text(config.adventure_file) if config.adventure_file.exists() else ""
    try:
        out("Thinking of someone…")
        card = draft(llm, idea, adventure)
    except LlmError as e:
        out(f"No draft: {e}\nFill in the lines yourself instead.")
        card = {**dict.fromkeys(FIELDS, ""), "name": idea.title()[:40], "who": idea}
    out("")
    names = list(FIELDS)
    show = True
    while True:
        if show:
            for number, name in enumerate(names, 1):
                out(f"{number}  {FIELDS[name][0] + ':':<13}{card[name] or '(empty)'}")
            out("\n" + HELP)
        show = True
        command, _, text = ask("> ").strip().partition(" ")
        if command == "":
            if not (card["name"] and card["who"]):
                out("A name (1) and who they are (2) are needed. The rest is up to you.")
                show = False
                continue
            try:
                return save_card(card, config)
            except (FileExistsError, ValueError) as e:
                out(str(e))
                show = False
        elif command == "quit":
            return []
        elif command == "hear":
            show = False
            if speak is None:
                out("The voice is not installed: npc doctor --fix")
            for line in lines_said(card) if speak else []:
                speak(line)
        elif command.isdigit() and 1 <= int(command) <= len(names):
            field = names[int(command) - 1]
            if text.strip():
                card[field] = "" if text.strip() == "-" else text.strip()
                if field != "secret":
                    continue
                card["hint"], field = "", "hint"  # the old one describes the old secret
                if not card["secret"]:
                    continue
            try:
                card = draft(llm, idea, adventure, card, only=field)
            except LlmError as e:
                out(f"No new version: {e}")
                show = False
        else:
            out(HELP)
            show = False
