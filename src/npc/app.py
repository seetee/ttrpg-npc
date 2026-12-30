"""NPCApp: state machine, worker thread, and command dispatch.

Voice input (push-to-talk) is ALWAYS in-character player dialogue.
Typed lines are out-of-character GM instructions; /commands control the app.
All output happens as structured events (see events.py).
"""

from __future__ import annotations

import queue
import re
import threading
import time
from collections import deque
from collections.abc import Callable

from .audio.player import PlaybackError
from .audio.recorder import AudioClip
from .config import Config, ConfigError, read_text
from .events import (
    Busy,
    ConfigReloaded,
    ErrorOccurred,
    Event,
    GmNoteAdded,
    HeardNothing,
    Info,
    LogbookWritten,
    MicrophoneError,
    NpcReplied,
    NpcReplyChunk,
    NpcSwitched,
    PlayerSpoke,
    RecordingDiscarded,
    RecordingStarted,
    SecretList,
    SecretNote,
    SecretPending,
    SecretPondering,
    SecretResolved,
    SecretRevealRequested,
    SessionEnding,
    State,
    StateChanged,
    StatusReport,
    TurnCompleted,
    VoiceUnavailable,
    print_event,
)
from .llm import SUMMARIZER_SYSTEM, StreamingNotSupported, SummaryInterrupted
from .roster import (
    CharacterSlot,
    campaign_names,
    discover_character_files,
    load_slot,
    next_chunk,
    render_turns,
    resolve_npc,
)
from .session.logbook import Transcript, Unsaved
from .session.lore import estimate_tokens, suggest_num_ctx
from .session.prompt import (
    MOODS,
    WRAP_UP,
    build_system_prompt,
    extract_dialogue,
    looks_foreign,
    samples_said,
    strip_decoration,
    without_samples,
)
from .session.secrets import (
    FALLBACK_STALL,
    MarkerScrubber,
    Secret,
    SecretsError,
    SecretsSheet,
    delivery_instruction,
    deny_note,
    find_markers,
    strip_markers,
)
from .session.sentences import iter_sentences
from .stt import looks_like_hallucination


class _NotEnglish(Exception):
    """Streaming control flow: the reply opened in another language — abandon
    the stream before any audio plays and let the non-streaming path re-ask."""

# command → (arguments, what it does); feeds /help and the Tab completion
_TALKING = {
    "/say": ("<text>", "speak as a player, without the microphone"),
    "/npc": ("[name]", "switch NPC; without a name, list them"),
    "/mood": ("<mood>", "friendlier, colder, frightened (again = normal) or wrap-up"),
}
_SECRETS = {
    "/reveal": ("[note]", "let the NPC tell what it asks about, or /reveal <id>"),
    "/refuse": ("[note]", "keep it hidden for the rest of the session"),
    "/later": ("", "decide another time; it may come up again"),
    "/secrets": ("", "this NPC's secrets and their status"),
}
_SESSION = {
    "/save": ("", "write the session summary to the logbook now"),
    "/reload": ("", "pick up edits to your campaign files"),
    "/status": ("", "state, model, session number, turn timings"),
    "/help": ("", "this text"),
    "/end": ("", "save the summary and exit"),
    "/quit": ("", "exit; asks first if something is not saved (also /exit)"),
}
COMMANDS = {**_TALKING, **_SECRETS, **_SESSION}


def _section(commands: dict[str, tuple[str, str]]) -> str:
    return "\n".join(f"  {f'{name} {args}':<20}{what}"
                     for name, (args, what) in commands.items())


HELP = f"""\
Talking
  talk key            speak as a player; the NPC answers aloud
  <text> + Enter      a note to the NPC, out of character ("be more hostile")
{_section(_TALKING)}

Secrets: the NPC asks you before it tells
{_section(_SECRETS)}
                      a note steers how: "/reveal but only vaguely",
                      "/refuse she lies". /yes and /no work too

Session
{_section(_SESSION)}"""


class NPCApp:
    def __init__(self, config: Config, *, llm, transcriber=None, recorder=None,
                 speaker=None, make_speaker=None,
                 on_event: Callable[[Event], None] | None = None):
        self.config = config
        self.llm = llm
        self.transcriber = transcriber
        self.recorder = recorder
        self.speaker = speaker  # the ACTIVE speaker (hotkey thread reads it for barge-in)
        self._default_speaker = speaker
        self._make_speaker = make_speaker  # builds a Speaker for a voice .onnx path
        self._speakers = {config.tts.voice: speaker} if speaker is not None else {}
        self._on_event = on_event or print_event

        self.transcript = Transcript(config.sessions_dir)

        self._queue: queue.Queue = queue.Queue()
        self._state = State.IDLE
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._player_turns = 0  # campaign-global; drives checkpoint cadence
        self._checkpoint_due = False
        self._silence_hinted = False
        self._ctx_warned = False
        self._last_turn: TurnCompleted | None = None
        self._turn_totals: deque[float] = deque(maxlen=20)

        self.adventure = ""
        self.roster: dict[str, CharacterSlot] = {}
        self.active: CharacterSlot
        self._load_roster()
        # the campaign session clock is shared across every NPC's logbook
        self.session_no = self._next_session_number()
        self._unsaved = Unsaved.beside(self.transcript, self.session_no)

        if self.recorder is not None:
            self.recorder.on_auto_stop = self.on_auto_stop

    # ---------- per-NPC state (delegates to the active CharacterSlot) ----------

    @property
    def history(self):
        return self.active.history

    @property
    def ooc_notes(self) -> list[str]:
        return self.active.ooc_notes

    @property
    def character(self) -> str:
        return self.active.character

    @property
    def npc_name(self) -> str:
        return self.active.name

    @property
    def logbook(self):
        return self.active.logbook

    # ---------- lifecycle ----------

    def _first_npc(self) -> CharacterSlot:
        """Who opens the session. A misspelled name must not stop the game."""
        name = self.config.first_npc
        found = resolve_npc(self.roster, name) if name.strip() else []
        if not isinstance(found, list):
            return found
        first = next(iter(self.roster.values()))
        if name.strip():
            self._emit(ErrorOccurred(
                f"first_npc = {name!r} in config.toml matches "
                f"{'several NPCs' if found else 'no NPC'} — starting with {first.name}"))
        return first

    def _load_roster(self) -> None:
        """Discover character files. On /reload, existing slots are refreshed
        IN PLACE (the worker may hold a slot reference mid-turn) and their
        conversation state survives; new files gain slots; slots whose files
        vanished keep their memory until /end."""
        refs = discover_character_files(self.config.campaign_dir)
        if not refs:
            raise FileNotFoundError(
                f"no character.md or characters/*.md in {self.config.campaign_dir}")
        for ref in refs:
            if ref.stem in self.roster:
                self.roster[ref.stem].refresh(self.config)
            else:
                self.roster[ref.stem] = load_slot(ref, self.config)
            slot = self.roster[ref.stem]
            if slot.secrets_error:  # dm_only: parse errors can name secret ids
                self._emit(SecretNote(
                    f"[{slot.name}: secrets file ignored — {slot.secrets_error}]"))
                slot.secrets_error = None
            for lore_error in slot.lore_errors:
                self._emit(ErrorOccurred(
                    f"{slot.name}: lore file skipped — {lore_error}"))
            slot.lore_errors = []
        gone = self.roster.keys() - {ref.stem for ref in refs}
        if gone:
            self._emit(Info(f"[character files removed: {', '.join(sorted(gone))} "
                            "— keeping their memory until /end]"))
        if not hasattr(self, "active"):
            self.active = self._first_npc()
            self.speaker = self._speaker_for(self.active)
        if self.config.adventure_file.exists():
            self.adventure = read_text(self.config.adventure_file)

    def _reload_config(self) -> None:
        """Re-read config.toml mid-session. The LLM model applies immediately
        (it's per-request); STT/TTS/hotkey are loaded at startup and need a
        restart."""
        from .config import load_config

        new = load_config(self.config.campaign_dir)
        applied = [f"character & adventure notes ({len(self.roster)} NPCs, "
                   f"active: {self.npc_name})"]
        if new.llm.model != self.llm.model:
            self.llm.model = new.llm.model
            applied.append(f"LLM model → {new.llm.model}")
        if new.llm.num_ctx != getattr(self.llm, "num_ctx", None):  # per-request → live
            self.llm.num_ctx = new.llm.num_ctx
            applied.append(f"context window → {new.llm.num_ctx or 'server default'}")
        if new.llm.think != getattr(self.llm, "think", False):
            self.llm.think = new.llm.think
            applied.append(f"think → {str(new.llm.think).lower()}")
        restart_needed = tuple(
            name for name, changed in (
                ("llm.backend", new.llm.backend != self.config.llm.backend),
                ("llm.host", new.llm.host != self.config.llm.host),
                ("llm.timeout/retries",
                 (new.llm.timeout_seconds, new.llm.retries)
                 != (self.config.llm.timeout_seconds, self.config.llm.retries)),
                ("llm.api_key", new.llm.api_key != self.config.llm.api_key),
                ("[stt]", new.stt != self.config.stt),
                ("[audio]", new.audio != self.config.audio),
                ("[tts]", new.tts != self.config.tts),
                ("[hotkey]", new.hotkey != self.config.hotkey),
                ("[overlay]", new.overlay != self.config.overlay),
            ) if changed
        )
        for slot in self.roster.values():
            slot.history.limit = new.history_limit
        self.config = new
        self._emit(ConfigReloaded(applied=tuple(applied), restart_needed=restart_needed))

    def start(self) -> None:
        self._worker = threading.Thread(target=self._worker_loop, daemon=True,
                                        name="npc-worker")
        self._worker.start()
        if hasattr(self.llm, "warm_up"):
            self._queue.put(("warm-up", None))

    @property
    def has_unsaved_turns(self) -> bool:
        return any(s.dirty and s.player_turns > 0 for s in self.roster.values())

    def _next_session_number(self) -> int:
        """Past every logbook, and past sessions that still wait to be saved."""
        return max([slot.logbook.next_session_number() for slot in self.roster.values()]
                   + [old.session_no + 1
                      for old in Unsaved.left_behind(self.config.sessions_dir)])

    def rescue(self, old: Unsaved) -> bool:
        """Before start(): write a session that never ended properly into the
        logbooks, as the session it was. Returns False if it failed; whatever
        is not saved then stays on disk for the next start."""
        current, self._unsaved, self.session_no = self._unsaved, old, old.session_no
        for slot in self.roster.values():
            slot.turns = list(old.npcs.get(slot.stem, ()))
            slot.dirty = bool(slot.turns)
            slot.player_turns = int(slot.dirty)
        try:
            return self._write_logbook_entries("rescue")
        finally:
            for slot in self.roster.values():
                slot.turns, slot.player_turns, slot.dirty = [], 0, False
            self.session_no = current.session_no = self._next_session_number()
            self._unsaved = current

    def forget_unsaved(self) -> None:
        """The GM chose not to save: don't ask again at the next start."""
        self._unsaved.write({})

    def _log_turn(self, slot: CharacterSlot, speaker: str, text: str,
                  shown: tuple[str, str] | None = None) -> None:
        """Every turn goes to the NPC's memory and to disk; `shown` is what the
        transcript says when that differs."""
        slot.turns.append((speaker, text))
        self.transcript.append_turn(*(shown or (speaker, text)))
        self._save_unsaved()

    def _save_unsaved(self) -> None:
        # GM notes alone are not a conversation, here as in _write_logbook_entries
        self._unsaved.write({
            slot.stem: slot.turns for slot in self.roster.values()
            if slot.turns and (slot.player_turns
                               or any(who == "PLAYER" for who, _ in slot.turns))})

    def shutdown(self, summarize: bool) -> bool:
        """Returns False when the summary failed; calling again retries it."""
        self._queue.put(None)
        if self._worker is not None:
            self._worker.join(timeout=120)
            if self._worker.is_alive():
                # a turn is stuck (hung LLM call?) — don't also write the
                # logbook from this thread while the worker might
                self._emit(ErrorOccurred(
                    "a turn is still running; skipping the final summary — "
                    "the transcript is safe in sessions/"))
                return not summarize
        if summarize:
            if any(slot.player_turns > 0 for slot in self.roster.values()):
                self._emit(SessionEnding())
                return self._write_logbook_entries("end")
            self._emit(Info("[nothing happened this session — logbook unchanged]"))
        return True

    # ---------- events & state ----------

    def _emit(self, event: Event) -> None:
        try:
            self._on_event(event)
        except Exception:  # a broken subscriber must not kill the session
            pass

    @property
    def state(self) -> State:
        with self._lock:
            return self._state

    def _set_state_if(self, expected: set[State], new: State) -> bool:
        with self._lock:
            changed = self._state in expected
            if changed:
                self._state = new
        if changed:
            self._emit(StateChanged(new))
        return changed

    # ---------- push-to-talk callbacks (hotkey thread) ----------

    def on_ptt_press(self, auto_stop: bool = False) -> None:
        if self.recorder is None or self.transcriber is None:
            self._emit(VoiceUnavailable())
            return
        with self._lock:
            prior = self._state
            if prior not in (State.RECORDING, State.PROCESSING):
                self._state = State.RECORDING
        if prior in (State.RECORDING, State.PROCESSING):
            self._emit(Busy())
            return
        if prior is State.SPEAKING and self.speaker is not None:
            self.speaker.stop()  # barge-in
        self._emit(StateChanged(State.RECORDING))
        try:
            self.recorder.start(auto_stop)
        except Exception as e:
            self._set_state_if({State.RECORDING}, State.IDLE)
            self._emit(MicrophoneError(str(e)))
            return
        self._emit(RecordingStarted(auto_stop=auto_stop))

    def toggle_talk(self) -> None:
        """For a key that is pressed, not held: press to talk, then fall silent
        or press again to send."""
        if self.state is State.RECORDING:
            self.on_ptt_release()
        else:
            self.on_ptt_press(auto_stop=True)

    def on_ptt_release(self) -> None:
        if not self._set_state_if({State.RECORDING}, State.PROCESSING):
            return
        try:
            clip = self.recorder.stop()
        except Exception as e:
            self._set_state_if({State.PROCESSING}, State.IDLE)
            self._emit(MicrophoneError(str(e)))
            return
        self._enqueue_clip(clip)

    def on_auto_stop(self, clip: AudioClip) -> None:
        """Fired by the recorder (from its watcher thread) when silence
        ends the recording; a manual stop that won the state race makes this
        a no-op — exactly one of the two paths enqueues the clip."""
        if not self._set_state_if({State.RECORDING}, State.PROCESSING):
            return
        self._enqueue_clip(clip)

    def _enqueue_clip(self, clip: AudioClip) -> None:
        if clip.duration < self.config.min_clip_seconds:
            self._set_state_if({State.PROCESSING}, State.IDLE)
            self._emit(RecordingDiscarded("too short"))
            return
        self._queue.put(("utterance", clip))

    def stop_all(self) -> None:
        """Silence the NPC, or drop a recording that was started by mistake."""
        # busy until the microphone is closed, or a quick new press loses its clip
        if self._set_state_if({State.RECORDING}, State.PROCESSING):
            try:
                self.recorder.stop()
            except Exception as e:
                self._emit(MicrophoneError(str(e)))
            self._set_state_if({State.PROCESSING}, State.IDLE)
            self._emit(RecordingDiscarded("cancelled"))
        elif self.state is State.SPEAKING and self.speaker is not None:
            self.speaker.stop()

    def next_npc(self) -> None:
        self._queue.put(("next-npc", None))

    # ---------- typed input (main thread) ----------

    def handle_line(self, line: str) -> str:
        """Returns "ok", "end" (quit + summarize) or "quit" (asks if unsaved)."""
        line = line.strip()
        if not line:
            return "ok"
        if line.startswith("/"):
            return self._handle_command(line)
        # through the worker queue so a note typed right after /npc lands on
        # the NPC it was meant for, not whoever is active mid-turn
        self._queue.put(("ooc", line))
        return "ok"

    def _handle_command(self, line: str) -> str:
        cmd, _, arg = line.partition(" ")
        arg = arg.strip()
        match cmd:
            case "/say":
                if not arg:
                    self._emit(Info("[usage: /say <what the player says>]"))
                else:
                    self._queue.put(("say", arg))
            case "/npc":
                self._cmd_npc(arg)
            case "/mood":
                if arg in MOODS or arg == "wrap-up":
                    self._queue.put(("mood", arg))
                else:
                    self._emit(Info(f"[usage: /mood {' | '.join(MOODS)} | wrap-up]"))
            case "/reveal" if arg and (" " not in arg or not self.active.pending_secret):
                self._cmd_reveal(arg)  # one word is an id, never a note: a typo
                #                        must not reveal whatever is pending
            case "/yes" | "/reveal" | "/no" | "/refuse":
                # the slot and id travel along: a queued /npc must not turn
                # this into a decision about somebody else's secret
                slot = self.active
                if not slot.pending_secret:
                    self._emit(SecretNote(
                        "[no secret is awaiting a decision — /secrets lists them all]"))
                else:
                    self._queue.put(("secret", (slot, slot.pending_secret,
                                                cmd in ("/yes", "/reveal"), arg)))
            case "/later":
                self._queue.put(("later", (self.active, self.active.pending_secret)))
            case "/secrets":
                self._cmd_secrets()
            case "/save":
                self._queue.put(("save", None))
            case "/reload":
                try:
                    self._load_roster()
                    self._reload_config()
                except Exception as e:
                    self._emit(ErrorOccurred(f"not reloaded, keeping what was loaded before: {e}"))
            case "/status":
                totals = self._turn_totals
                self._emit(StatusReport(
                    state=self.state, npc_name=self.npc_name,
                    model=self.llm.model, session_no=self.session_no,
                    player_turns=self._player_turns, gm_notes=len(self.ooc_notes),
                    last_turn_seconds=(self._last_turn.total_seconds
                                       if self._last_turn else None),
                    avg_turn_seconds=sum(totals) / len(totals) if totals else None,
                    roster_size=len(self.roster),
                ))
            case "/help":
                self._emit(Info(HELP))
            case "/end":
                return "end"
            case "/quit" | "/exit":
                return "quit"
            case _:
                import difflib

                close = difflib.get_close_matches(cmd, COMMANDS, n=1)
                did_you_mean = f" — did you mean {close[0]}?" if close else ""
                self._emit(Info(f"[unknown command {cmd}{did_you_mean} "
                                "(/help lists all; a line without / is a GM "
                                "note to the NPC)]"))
        return "ok"

    # ---------- worker thread ----------

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                kind, payload = item
                if kind == "utterance":
                    self._handle_utterance(payload)
                elif kind == "warm-up":
                    self.llm.warm_up(self._system_prompt(self.active))
                elif kind == "say":
                    self._emit(PlayerSpoke(payload))  # the overlay shows typed lines too
                    self._respond_to_player(payload)
                elif kind == "ooc":
                    self._add_ooc(payload)
                elif kind == "npc":
                    self._switch_npc(payload)
                elif kind == "next-npc":
                    self._next_npc()
                elif kind == "mood":
                    self._set_mood(payload)
                elif kind == "secret":
                    self._resolve_secret(*payload)
                elif kind == "later":
                    self._dismiss_secret(*payload)
                elif kind == "unlock":
                    self._unlock_secret(*payload)
                elif kind == "save":
                    if self.has_unsaved_turns:
                        self._write_logbook_entries("save")
                    else:
                        self._emit(Info("[nothing to save yet]"))
            except Exception as e:
                self._emit(ErrorOccurred(str(e)))
            finally:
                if self._queue.empty():
                    self._set_state_if({State.PROCESSING, State.SPEAKING}, State.IDLE)
                else:  # e.g. the clip of a barge-in: stay busy until it is answered
                    self._set_state_if({State.SPEAKING}, State.PROCESSING)
                self._queue.task_done()

    def _handle_utterance(self, clip: AudioClip) -> None:
        self._set_state_if({State.IDLE}, State.PROCESSING)
        if clip.dbfs() < self.config.stt.silence_threshold_db:
            self._emit(RecordingDiscarded("silence"))
            if not self._silence_hinted:  # once per session, not every miss
                self._silence_hinted = True
                self._emit(Info(
                    "[nothing rose above the noise floor — speak while the key "
                    "is held; if real speech keeps landing here, lower "
                    "stt.silence_threshold_db (e.g. -55) in config.toml]"))
            return
        t0 = time.perf_counter()
        text = self.transcriber.transcribe(clip, self._hotwords())
        stt_seconds = time.perf_counter() - t0
        if not text:
            self._emit(HeardNothing())
            return
        if looks_like_hallucination(text):
            self._emit(RecordingDiscarded(f"whisper hallucination {text!r}"))
            return
        self._emit(PlayerSpoke(text))
        self._respond_to_player(text, stt_seconds=stt_seconds)

    def _hotwords(self) -> str:
        slot = self.active  # secrets stay out: a transcript must not hint at them
        return ", ".join([s.name for s in self.roster.values()] + campaign_names(
            slot.character, self.adventure, *(f.text for f in slot.lore)))

    def _system_prompt(self, slot: CharacterSlot) -> str:
        return build_system_prompt(
            without_samples(slot.character, slot.said_samples),
            self.adventure,
            slot.logbook.tail(self.config.logbook_sessions_in_prompt),
            slot.ooc_notes,
            secrets=slot.secrets,
            denied=slot.denied_secrets,
            lore=slot.lore,
        )

    def _respond_to_player(self, text: str, stt_seconds: float | None = None) -> None:
        turn_start = time.perf_counter()
        self._set_state_if({State.IDLE}, State.PROCESSING)
        slot = self.active  # switches also run on this thread — stable for the turn
        slot.history.add_player(text)
        self._log_turn(slot, "PLAYER", text, shown=(self._player_tag(slot), text))
        system = self._system_prompt(slot)
        messages = slot.history.as_messages()
        manner = ([MOODS[slot.mood]] if slot.mood else []) + [WRAP_UP] * slot.wrap_up
        slot.wrap_up = False
        if manner:
            messages.append({"role": "user", "content":
                             f"GM NOTE (out-of-character): {' '.join(manner)}"})
        self._warn_if_over_budget(system, messages)

        timings: dict[str, float] = {}
        requested = self._reply_turn(slot, system, messages, timings, text)
        self._player_turns += 1
        slot.player_turns += 1
        slot.dirty = True
        if slot.pending_secret and not requested:
            self._emit(SecretPending(slot.name, slot.pending_secret))

        turn = TurnCompleted(
            stt_seconds=stt_seconds,
            llm_first_token_seconds=timings.get("first_token"),
            llm_seconds=timings.get("llm", 0.0),
            speak_seconds=timings.get("speak"),
            total_seconds=time.perf_counter() - turn_start + (stt_seconds or 0.0),
        )
        self._last_turn = turn
        self._turn_totals.append(turn.total_seconds)
        self._emit(turn)

        if (self.config.checkpoint_every_turns > 0
                and self._player_turns % self.config.checkpoint_every_turns == 0):
            self._checkpoint_due = True
        if self._checkpoint_due or slot.history.full:
            self._tidy_memory(slot)

    def _tidy_memory(self, slot: CharacterSlot) -> None:
        """In the pause after a reply: put the conversation in the logbook,
        which the NPC reads every turn, and only then forget the older half of
        it word for word. Players come first: if somebody talks, this waits
        until after the next reply."""
        # never put off so long that the prompt outgrows the context window
        urgent = slot.history.overfull
        if self._queue.empty():
            self._set_state_if({State.PROCESSING, State.SPEAKING}, State.IDLE)
        elif not urgent:
            return

        def players_waiting() -> bool:
            return self.state is not State.IDLE or not self._queue.empty()

        try:
            saved = self._write_logbook_entries("checkpoint",
                                                None if urgent else players_waiting)
        except SummaryInterrupted:
            return
        self._checkpoint_due = False
        if slot.history.full:
            if not saved and not urgent:
                return  # it is not in the logbook: keep the words, try again later
            slot.history.trim()
        if hasattr(self.llm, "warm_up"):
            self.llm.warm_up(self._system_prompt(slot), slot.history.as_messages())

    def _warn_if_over_budget(self, system: str,
                             messages: list[dict[str, str]]) -> None:
        """One-time hint when the prompt outgrows the context window — Ollama
        silently drops part of an oversized prompt (typically the NPC's
        instructions), which looks like the NPC 'forgetting who it is'."""
        if self._ctx_warned or self.config.llm.backend != "ollama":
            return
        used = (estimate_tokens(system)
                + sum(estimate_tokens(m["content"]) for m in messages)
                + 512)  # reply headroom
        budget = self.config.llm.num_ctx or 4096
        if used <= budget:
            return
        self._ctx_warned = True
        self._emit(Info(
            f"[prompt ≈ {used:,} tokens but the context window is ~{budget:,} "
            "— the server will silently drop part of it (usually the NPC's "
            f"instructions). Set num_ctx = {suggest_num_ctx(used)} under "
            "[llm] in config.toml]"))

    def _reply_turn(self, slot: CharacterSlot, system: str,
                    messages: list[dict[str, str]], timings: dict[str, float],
                    player_line: str) -> bool:
        """LLM → English lock → secret markers → history → TTS, shared by
        player turns and secret-delivery turns. Returns True when the reply
        opened a new secret-reveal request."""
        result = (self._stream_reply(system, messages, timings)
                  if self._can_stream() else None)
        if result is None:  # streaming off/rejected, or the reply wasn't English
            timings.clear()
            t = time.perf_counter()
            raw = self.llm.chat(system, messages)
            marker_ids = find_markers(raw)
            reply = extract_dialogue(strip_markers(raw), self.npc_name)
            if looks_foreign(reply):  # English-only lock: Alba can't speak this
                self._emit(Info("[reply was not in English — asking again]"))
                raw = self.llm.chat(system, messages + [
                    {"role": "assistant", "content": reply},
                    {"role": "user", "content":
                     "GM NOTE (out-of-character): You broke the English-only "
                     "rule. Give that reply again, entirely in English."},
                ])
                marker_ids += find_markers(raw)
                reply = extract_dialogue(strip_markers(raw), self.npc_name)
            timings["llm"] = time.perf_counter() - t
            requested = self._handle_markers(slot, marker_ids, player_line)
            if not reply and requested:  # marker-only reply: never dead air
                reply = FALLBACK_STALL
            if reply:
                self._record_npc_reply(slot, reply)
            if reply and self.speaker is not None:
                if looks_foreign(reply):  # retry failed too — never voice this
                    self._emit(Info("[reply still not in English — shown, not spoken]"))
                elif self._set_state_if({State.PROCESSING}, State.SPEAKING):
                    t = time.perf_counter()
                    self._speak(reply)
                    timings["speak"] = time.perf_counter() - t
        else:
            reply, cancelled, marker_ids = result
            requested = self._handle_markers(slot, marker_ids, player_line)
            if not reply and requested and not cancelled:
                reply = FALLBACK_STALL  # marker-only reply: never dead air
                self._speak(reply)
            if reply:  # "" = barged in before any audio
                self._record_npc_reply(slot, reply)
        return requested

    def _speak(self, text: str) -> None:
        try:
            self.speaker.say(text)
        except PlaybackError as e:  # the turn still counts: text is recorded
            self._emit(ErrorOccurred(f"{e} — the reply is shown, not spoken"))

    def _can_stream(self) -> bool:
        return (self.config.llm.stream
                and self.speaker is not None
                and hasattr(self.llm, "chat_stream")
                and hasattr(self.speaker, "say_stream"))

    def _stream_reply(self, system: str, messages: list[dict[str, str]],
                      timings: dict[str, float],
                      ) -> tuple[str, bool, list[str]] | None:
        """Speak sentence-by-sentence while the LLM generates. Returns
        (text to record, barged in?, secret marker ids) — the recorded text is
        the whole reply, or only what was heard if barged in — or None when
        the server rejects streaming (caller falls back). Markers are scanned
        on RAW sentences (strip_decoration deletes bracketed spans, so the
        marker itself is never spoken). SPEAKING covers the entire stream, so
        barge-in also cancels a reply whose audio hasn't started yet."""
        raw: list[str] = []
        marker_ids: list[str] = []

        def cleaned_sentences():
            def chunks():
                # the raw feed reaches the table screen via NpcReplyChunk —
                # scrub [CHECK:id] markers or the secret id shows on stream
                scrub = MarkerScrubber()
                t0 = time.perf_counter()
                for chunk in self.llm.chat_stream(system, messages):
                    timings.setdefault("first_token", time.perf_counter() - t0)
                    raw.append(chunk)
                    if shown := scrub.feed(chunk):
                        self._emit(NpcReplyChunk(shown))
                    timings["llm"] = time.perf_counter() - t0
                    yield chunk
                if shown := scrub.flush():
                    self._emit(NpcReplyChunk(shown))

            spoken_any = False
            for sentence in iter_sentences(chunks()):
                marker_ids.extend(find_markers(sentence))
                cleaned = strip_decoration(strip_markers(sentence), self.npc_name)
                if not cleaned:  # a pure stage direction is never spoken
                    continue
                if looks_foreign(cleaned):
                    if not spoken_any:
                        raise _NotEnglish  # whole reply likely foreign — bail pre-audio
                    continue  # mid-reply language flip: skip speaking this sentence
                spoken_any = True
                yield cleaned

        self._set_state_if({State.PROCESSING}, State.SPEAKING)
        t_speak = time.perf_counter()
        try:
            spoken, cancelled = self.speaker.say_stream(cleaned_sentences())
        except (StreamingNotSupported, _NotEnglish):
            self._set_state_if({State.SPEAKING}, State.PROCESSING)
            return None
        except PlaybackError as e:
            self._emit(ErrorOccurred(f"{e} — the reply is shown, not spoken"))
            cancelled = False
        timings["speak"] = time.perf_counter() - t_speak
        if cancelled:
            return " ".join(spoken), True, marker_ids
        return (extract_dialogue(strip_markers("".join(raw)), self.npc_name),
                False, marker_ids)

    def _record_npc_reply(self, slot: CharacterSlot, reply: str) -> None:
        slot.history.add_npc(reply)
        slot.said_samples |= samples_said(slot.character, reply)
        self._log_turn(slot, slot.name, reply)
        self._emit(NpcReplied(slot.name, reply))

    def _add_ooc(self, text: str, emit: bool = True,
                 slot: CharacterSlot | None = None) -> None:
        """Worker handler for bare typed lines: a standing GM note for
        whichever NPC is active when it is processed. Secret-flow notes pass
        emit=False — GmNoteAdded reaches the overlay, and secret ids/hints
        must never ride the table-facing stream."""
        slot = slot or self.active
        slot.ooc_notes.append(text)
        slot.history.add_ooc(text)
        slot.dirty = True
        self._log_turn(slot, "GM", text)
        if emit:
            self._emit(GmNoteAdded(text))

    def _set_mood(self, mood: str) -> None:
        slot = self.active
        if mood == "wrap-up":
            slot.wrap_up = not slot.wrap_up
            now = "wraps up with the next reply" if slot.wrap_up else "keeps talking"
        else:
            slot.mood = "" if slot.mood == mood else mood
            now = slot.mood or "back to normal"
        self._emit(Info(f"[{slot.name}: {now}]"))

    # ---------- GM-gated secrets ----------

    def _handle_markers(self, slot: CharacterSlot, marker_ids: list[str],
                        player_line: str) -> bool:
        """Turn the reply's [CHECK:id] markers into at most one reveal request
        for the GM. Returns True when a new request was opened."""
        for secret_id in marker_ids:
            secret = slot.secrets.get(secret_id)
            if secret is None:
                self._emit(SecretNote(
                    f"[{slot.name} emitted unknown marker [CHECK:{secret_id}] "
                    "— ignored]"))
                continue
            if (secret.revealed or secret_id in slot.denied_secrets
                    or slot.pending_secret is not None):
                continue  # duplicate ask, settled secret, or one already pending
            slot.pending_secret = secret_id
            if secret.mode == "hesitate":
                # content-free table flavor; deflect mode stays invisible
                self._emit(SecretPondering(slot.name))
            self._emit(SecretRevealRequested(slot.name, secret_id,
                                             secret.hint, player_line))
            return True
        return False

    def _cmd_reveal(self, arg: str) -> None:
        """Main thread: validate, then serialize the unlock via the worker."""
        slot = self.active
        secret_id = arg.strip().lower()
        if (secret := slot.secrets.get(secret_id)) is None:
            self._emit(SecretNote(
                f"[unknown secret {secret_id!r} for {slot.name} — /secrets lists them]"))
        elif secret.revealed:
            self._emit(SecretNote(f"[({secret_id}) is already revealed]"))
        else:
            self._queue.put(("unlock", (slot, secret_id)))

    def _cmd_secrets(self) -> None:
        slot = self.active
        if not slot.secrets.entries:
            where = slot.secrets_path or "a secrets file"
            self._emit(SecretNote(f"[no secrets for {slot.name} — add them in {where}]"))
            return
        lines = []
        for s in slot.secrets.entries:
            if s.revealed:
                mark = f"✓ revealed ({s.revealed})"
            elif s.id == slot.pending_secret:
                mark = "⏳ waiting for your decision"
            elif s.id in slot.denied_secrets:
                mark = "✗ denied this session"
            else:
                mark = "🔒 locked"
            lines.append(f"{mark} — ({s.id}) {s.hint}")
        self._emit(SecretList(slot.name, tuple(lines)))

    def _resolve_secret(self, slot: CharacterSlot, secret_id: str,
                        approved: bool, note: str) -> None:
        """Worker: settle the request that was pending when the GM typed
        /yes or /no."""
        if slot.pending_secret != secret_id:  # already settled (typed twice)
            self._emit(SecretNote(f"[({secret_id}) is already decided]"))
            return
        secret = slot.secrets.get(secret_id)
        if secret is None:  # a /reload removed it; nothing to settle
            slot.pending_secret = None
            self._emit(SecretNote("[no secret is awaiting a decision]"))
            return
        slot.pending_secret = None
        if secret.mode == "hesitate":  # clear the table's pondering state
            self._emit(SecretPondering(slot.name, active=False))
        if not approved:
            slot.denied_secrets.add(secret.id)
            self._add_ooc(deny_note(secret, note), emit=False, slot=slot)
            self._emit(SecretResolved(slot.name, secret.id, False, note))
            return
        self._mark_revealed(slot, secret)
        self._emit(SecretResolved(slot.name, secret.id, True, note))
        if slot is self.active:
            self._deliver_secret(slot, secret, note)
        else:  # someone else has the floor (and the voice) now
            self._note_unlocked(slot, secret, note)

    def _dismiss_secret(self, slot: CharacterSlot, secret_id: str | None) -> None:
        """Worker: /later — clear the pending request WITHOUT denying, e.g.
        for a spurious marker on an unrelated line. The secret stays locked
        and listed, so the NPC may raise it again."""
        if not secret_id or slot.pending_secret != secret_id:
            self._emit(SecretNote("[no secret is awaiting a decision]"))
            return
        slot.pending_secret = None
        secret = slot.secrets.get(secret_id)
        if secret is not None and secret.mode == "hesitate":
            self._emit(SecretPondering(slot.name, active=False))
        self._emit(SecretNote(
            f"[dismissed — ({secret_id}) stays locked and may come up again]"))

    def _unlock_secret(self, slot: CharacterSlot, secret_id: str) -> None:
        """Worker: /reveal — unlock proactively, no immediate speech; the NPC
        volunteers it at the next natural moment instead."""
        secret = slot.secrets.get(secret_id)
        if secret is None or secret.revealed:
            self._emit(SecretNote(f"[({secret_id}) not unlockable — /secrets lists them]"))
            return
        if slot.pending_secret == secret.id:
            slot.pending_secret = None
            if secret.mode == "hesitate":
                self._emit(SecretPondering(slot.name, active=False))
        slot.denied_secrets.discard(secret.id)
        self._mark_revealed(slot, secret)
        self._note_unlocked(slot, secret)
        self._emit(SecretResolved(slot.name, secret.id, True, ""))

    def _note_unlocked(self, slot: CharacterSlot, secret: Secret,
                       rider: str = "") -> None:
        extra = f" GM adds: {rider}" if rider else ""
        self._add_ooc(
            f"The GM has unlocked the topic ({secret.id}) — your character "
            "now knows it fully (see 'Knowledge you may now share'); bring it "
            f"up at the next natural moment.{extra}", emit=False, slot=slot)

    def _mark_revealed(self, slot: CharacterSlot, secret: Secret) -> None:
        """Persist the reveal (atomic write-back) and put it on the record so
        the session summary knows what the players learned."""
        secret.revealed = f"session {self.session_no}"
        if slot.secrets_path is not None:
            self._write_back_reveal(slot.secrets_path, secret)
        slot.dirty = True
        self._log_turn(slot, "GM", f"revealed the secret ({secret.id}): {secret.hint}",
                       shown=("GM", f"[revealed secret ({secret.id}): {secret.hint}]"))

    def _write_back_reveal(self, path, secret: Secret) -> None:
        """Mark the secret in the file AS IT IS NOW — the GM may have edited
        it since it was loaded, and those edits must survive."""
        try:
            sheet = SecretsSheet.load(path)
            entry = sheet.get(secret.id)
            if entry is None:
                raise SecretsError(f"it no longer contains '{secret.id}'")
            entry.revealed = secret.revealed
            sheet.save(path)
        except (SecretsError, ConfigError, OSError) as e:
            self._emit(SecretNote(
                f"[({secret.id}) is revealed for now, but {path.name} was left "
                f"untouched: {e}. Add 'revealed: {secret.revealed}' to it yourself]"))

    def _deliver_secret(self, slot: CharacterSlot, secret: Secret,
                        rider: str) -> None:
        """The /yes follow-up turn: the body is now in the prompt's revealed
        block, and a one-shot GM instruction tells the NPC to share it."""
        self._set_state_if({State.IDLE}, State.PROCESSING)
        system = self._system_prompt(slot)
        messages = slot.history.as_messages() + [
            {"role": "user", "content": delivery_instruction(secret, rider)}]
        timings: dict[str, float] = {}
        self._reply_turn(slot, system, messages, timings, player_line="")

    def _player_tag(self, slot: CharacterSlot) -> str:
        """Transcript attribution: single-NPC campaigns stay clean."""
        return "PLAYER" if len(self.roster) == 1 else f"PLAYER → {slot.name}"

    # ---------- NPC switching ----------

    def _cmd_npc(self, arg: str) -> None:
        """Main thread: resolve the name and enqueue the switch (it must
        serialize with in-flight turns); bare /npc lists the roster."""
        if not arg:
            self._emit(Info(self._roster_listing()))
            return
        found = resolve_npc(self.roster, arg)
        if isinstance(found, list):
            problem = "ambiguous" if found else "unknown"
            self._emit(Info(f"[{problem} NPC {arg!r}]\n" + self._roster_listing()))
            return
        if found is self.active:
            self._emit(Info(f"[already speaking with {found.name}]"))
            return
        if self.state is not State.IDLE:
            self._emit(Info(f"[switching to {found.name} after the current line]"))
        self._queue.put(("npc", found.stem))

    def _roster_listing(self) -> str:
        lines = ["NPCs in this campaign:"]
        for slot in self.roster.values():
            marker = "  * " if slot is self.active else "    "
            voice = slot.voice or self.config.tts.voice
            lines.append(f"{marker}{slot.name} ({slot.stem}) — voice {voice}"
                         + ("  [active]" if slot is self.active else ""))
        return "\n".join(lines)

    def _next_npc(self) -> None:
        """Worker thread, so that two quick presses move two steps."""
        stems = list(self.roster)
        if len(stems) == 1:
            self._emit(Info(f"[{self.npc_name} is the only NPC in this campaign]"))
            return
        self._switch_npc(stems[(stems.index(self.active.stem) + 1) % len(stems)])

    def _switch_npc(self, stem: str) -> None:
        """Worker thread: swap the active slot. Speaker is assigned BEFORE
        the slot so the hotkey thread's barge-in reference never lags."""
        slot = self.roster[stem]
        self.speaker = self._speaker_for(slot)
        self.active = slot
        self._emit(NpcSwitched(slot.name, slot.voice))
        if looks := re.search(r"<!--\s*Looks:\s*(.*?)\s*-->", slot.character, re.DOTALL):
            self._emit(Info(f"[looks: {looks[1]}]"))
        if slot.pending_secret:  # a decision is still owed for this NPC
            self._emit(SecretPending(slot.name, slot.pending_secret))

    def _speaker_for(self, slot: CharacterSlot):
        """The speaker for a slot's voice, created lazily and cached by voice
        name; unavailable voices fall back to the campaign default."""
        voice = slot.voice or self.config.tts.voice
        if voice in self._speakers:
            return self._speakers[voice]
        if self._make_speaker is None:
            return self._default_speaker
        try:
            speaker = self._make_speaker(self.config.tts.voice_path_for(voice))
        except Exception as e:
            self._emit(ErrorOccurred(
                f"voice {voice!r} unavailable ({e}) — using the default voice"))
            return self._default_speaker
        self._speakers[voice] = speaker
        return speaker

    def _write_logbook_entries(self, kind, stop=None) -> bool:
        """Summarize every NPC with unsummarized turns into THEIR OWN logbook
        (strict per-NPC memory) — each from their own turn buffer, so an NPC
        never learns what players told someone else. One NPC's failure never
        costs another its summary. Returns False if any failed. `stop` may
        end it early with SummaryInterrupted; the turns stay for next time."""
        ok = True
        for slot in self.roster.values():
            if slot.player_turns == 0 or not slot.dirty:
                continue
            try:
                self._summarize_slot(slot, stop)
            except SummaryInterrupted:
                raise
            except Exception as e:
                ok = False
                self._emit(ErrorOccurred(f"no summary written for {slot.name}: {e}"))
                continue
            slot.dirty = False
            self._emit(LogbookWritten(str(slot.logbook.path), kind))
        return ok

    def _summarize_slot(self, slot: CharacterSlot, stop=None) -> None:
        """Fold the new turns into this session's logbook entry, in pieces
        that fit the context window: the server silently drops whatever does
        not fit, and the NPC would forget the evening. Turns leave the buffer
        only once they are on disk, so a failure can be retried."""
        # 3 chars/token, not estimate_tokens' 4: Swedish runs denser
        window = (self.config.llm.num_ctx or 4096) * 3
        background = slot.logbook.tail(self.config.logbook_sessions_in_prompt,
                                       before=self.session_no)[-window // 6:]
        while slot.turns:
            so_far = slot.logbook.entry(self.session_no)
            room = (window - len(SUMMARIZER_SYSTEM) - len(background)
                    - len(so_far) - 3000)  # the updated summary itself
            room = max(room, window // 6)
            count = next_chunk(slot.turns, room)
            # shortcut: one turn longer than the room is cut short; split it if
            # anyone ever talks for five minutes without letting go of the key
            text = render_turns(slot.turns[:count])[:room]
            body = self.llm.summarize_session(text, background, so_far, stop)
            slot.logbook.upsert_entry(self.session_no, self._unsaved.date, body)
            del slot.turns[:count]
            self._save_unsaved()
