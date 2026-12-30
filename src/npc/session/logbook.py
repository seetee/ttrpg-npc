"""Rolling campaign logbook plus crash-safe raw session transcripts."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from ..config import read_text

_SESSION_HEADING = re.compile(r"^## Session (\d+)\b", re.MULTILINE)


def _section_pattern(session_no: int) -> re.Pattern[str]:
    return re.compile(rf"^## Session {session_no}\b.*?(?=^## Session \d+\b|\Z)",
                      re.MULTILINE | re.DOTALL)


def _atomic_write(path: Path, text: str) -> None:
    """Write via temp file + rename so a crash can never truncate the file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Logbook:
    """One rolling markdown file with `## Session N — date` sections.

    Sections are upserted: re-summarizing the same session (checkpoints,
    /save, /end) replaces its section instead of appending duplicates.
    """

    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> str:
        if self.path.exists():
            return read_text(self.path)
        return ""

    def next_session_number(self) -> int:
        numbers = [int(m) for m in _SESSION_HEADING.findall(self._read())]
        return max(numbers, default=0) + 1

    def entry(self, session_no: int) -> str:
        """One session's summary body, "" if it has none yet."""
        match = _section_pattern(session_no).search(self._read())
        return match.group().partition("\n")[2].strip() if match else ""

    def tail(self, n_sessions: int, before: int | None = None) -> str:
        """The last n `## Session` sections, verbatim; `before` leaves out
        that session number (the one being summarized)."""
        text = self._read()
        if before is not None:
            text = _section_pattern(before).sub("", text)
        starts = [m.start() for m in _SESSION_HEADING.finditer(text)]
        if not starts:
            return ""
        return text[starts[max(0, len(starts) - n_sessions)]:].strip()

    def upsert_entry(self, session_no: int, date: str, body: str) -> None:
        # demote any "## Session N" line the LLM produced inside the body —
        # it would corrupt section parsing (numbering, tail, future upserts)
        body = _SESSION_HEADING.sub(r"### Session \1", body)
        heading = f"## Session {session_no} — {date}"
        section = f"{heading}\n\n{body.strip()}\n"
        text = self._read()

        pattern = _section_pattern(session_no)
        if pattern.search(text):
            # lambda: section is literal text, not a replacement template
            # (a "\1" or stray backslash in LLM output must not be expanded)
            text = pattern.sub(lambda _match: section, text, count=1)
        else:
            if text and not text.endswith("\n"):
                text += "\n"
            text += ("\n" if text else "") + section
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.path, text)


class Transcript:
    """Raw per-turn log for the current session; appended on every turn."""

    def __init__(self, sessions_dir: Path, now: datetime | None = None):
        stamp = (now or datetime.now()).strftime("%Y-%m-%d-%H%M")
        self.path = sessions_dir / f"{stamp}-transcript.md"
        again = 2
        while self.path.exists():  # started twice within a minute
            self.path = sessions_dir / f"{stamp}-{again}-transcript.md"
            again += 1

    def append_turn(self, speaker: str, text: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(f"**{speaker}:** {text}\n\n")

    def read(self) -> str:
        if self.path.exists():
            return self.path.read_text(encoding="utf-8")
        return ""


class Unsaved:
    """The turns that are not in a logbook yet, on disk next to the transcript.
    The file exists only while there are any, so one that is still there at the
    next start belongs to a session that never ended properly."""

    def __init__(self, path: Path, session_no: int, date: str,
                 npcs: dict[str, list[tuple[str, str]]] | None = None):
        self.path = path
        self.session_no = session_no
        self.date = date
        self.npcs = npcs or {}  # character file stem -> turns

    @classmethod
    def beside(cls, transcript: Transcript, session_no: int) -> Unsaved:
        name = transcript.path.name.removesuffix("-transcript.md") + "-unsaved.json"
        return cls(transcript.path.with_name(name), session_no,
                   datetime.now().date().isoformat())

    @classmethod
    def left_behind(cls, sessions_dir: Path) -> list[Unsaved]:
        """Sessions that never reached the logbook, oldest first."""
        # shortcut: a campaign open in two windows offers the other's session
        # too; add a lock file if anyone ever plays that way
        found = []
        for path in sorted(sessions_dir.glob("*-unsaved.json")):
            try:
                data = json.loads(read_text(path))
                found.append(cls(path, int(data["session_no"]), str(data["date"]), {
                    stem: [(str(who), str(text)) for who, text in turns]
                    for stem, turns in data["npcs"].items()}))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue  # damaged by hand; the transcript still has every word
        return found

    @property
    def player_lines(self) -> int:
        return sum(who == "PLAYER" for turns in self.npcs.values() for who, _ in turns)

    def write(self, npcs: dict[str, list[tuple[str, str]]]) -> None:
        self.npcs = npcs
        if not npcs:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.path, json.dumps(
            {"session_no": self.session_no, "date": self.date, "npcs": npcs},
            ensure_ascii=False, indent=1))
