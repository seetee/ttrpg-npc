"""`npc deck`: a ready StreamController page for a 15-key Stream Deck.

Each key has two actions from StreamController's own Requests plugin: a GET that
shows the key's label once a second, and a POST that presses the button."""

from __future__ import annotations

import json
from pathlib import Path

from .remote import HOST, PORT

PAGES_DIR = (Path.home() / ".var" / "app" / "com.core447.StreamController"
             / "data" / "pages")

# column x row; talk sits in a corner, where a hand finds it without looking
LAYOUT = {
    "0x0": "friendlier", "1x0": "colder", "2x0": "frightened", "3x0": "wrap-up",
    "4x0": "next",
    "0x1": "reveal", "1x1": "later", "2x1": "refuse",
    "0x2": "talk", "1x2": "stop",
}


def deck_page() -> dict:
    return {"keys": {position: _key(button) for position, button in LAYOUT.items()}}


def _key(button: str) -> dict:
    empty = {"text": None, "color": None, "font-family": None, "font-size": None}
    return {"states": {"0": {
        "labels": {"top": empty, "center": {**empty, "font-size": 12}, "bottom": empty},
        "actions": [
            {"id": "com_core447_Requests::GetRequest", "settings": {
                "url": f"http://{HOST}:{PORT}/api/state", "headers": "{}",
                "keys": f"labels.{button}", "auto_fetch": 1}},
            {"id": "com_core447_Requests::PostRequest", "settings": {
                "url": f"http://{HOST}:{PORT}/api/press",
                "json": json.dumps({"button": button})}},
        ],
        "image-control-action": 0,
        "label-control-actions": [0, 0, 0],
    }}}


def write_page(pages_dir: Path = PAGES_DIR) -> Path:
    """Raises FileExistsError rather than touch a page you may have changed."""
    path = pages_dir / "NPC.json"
    with path.open("x", encoding="utf-8") as f:
        json.dump(deck_page(), f, indent=4)
    return path
