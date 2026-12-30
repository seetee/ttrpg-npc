"""Command-line entrypoint: init / run / doctor / transcribe / say."""

from __future__ import annotations

import argparse
import re
import sys
from importlib import resources
from pathlib import Path

from . import __version__
from .config import DEFAULT_VOICES_DIR, ConfigError, load_config
from .overlay import is_loopback

TEMPLATE_FILES = ("character.md", "adventure.md", "logbook.md", "config.toml",
                  "secrets.md")


def init_campaign(campaign_dir: Path,
                  overrides: dict[str, str] | None = None) -> list[Path]:
    """Scaffold a campaign directory from templates; never overwrites.
    `overrides` replaces a template file's content by name (the wizard uses
    this to write a personalized character.md / secrets.md)."""
    campaign_dir.mkdir(parents=True, exist_ok=True)
    (campaign_dir / "sessions").mkdir(exist_ok=True)
    created = []
    templates = resources.files("npc") / "templates"
    for name in TEMPLATE_FILES:
        target = campaign_dir / name
        if not target.exists():
            text = (overrides or {}).get(name) or \
                (templates / name).read_text(encoding="utf-8")
            target.write_text(text, encoding="utf-8")
            created.append(target)
    return created


def skeleton_character(name: str, concept: str) -> str:
    """A character card with the GM's name and concept; the *(…)* lines are
    guidance, harmless to the model but written to be replaced."""
    return f"""\
# {name}

{concept.strip().rstrip(".")}.

**Wants:** *(what are they after right now?)*

**Manner:** *(how do they talk, and how do they treat strangers?)*

**Knows:** *(what can the players learn by asking?)*

**Would say** (the tone, not lines to repeat):

- *("One or two lines in their own voice.")*
"""


def skeleton_secrets(name: str) -> str:
    """A personalized secrets.md that parses as ZERO secrets until the GM
    writes one: all guidance lives in the preamble (before the first `## `),
    and the worked example is indented so the parser never sees a heading."""
    return f"""\
# Secrets — {name}

Clues in this file are LOCKED: {name} sees only the `hint:` lines, never the
text below them, until you approve a reveal at the table (`/reveal`,
`/refuse`, `/later` — add a note to steer, e.g. `/reveal but only vaguely`).

One secret looks like this (indented here so it stays an example — remove
the leading spaces to arm it):

    ## harbor-ledger
    hint: who really pays for the night shipments
    mode: hesitate

    The ledger names the harbormaster herself. She pays in temple silver.

`hint:` is required — write it in the words the players are likely to use;
it is the only thing {name} can match a question against. `mode:` is
optional: `hesitate` (default — pauses audibly; players will notice) or
`deflect` (brushes it off as if knowing nothing). A `revealed:` line is
written back automatically when you approve a reveal.
"""


def run_init_wizard(campaign_dir: Path, ask=input, out=print) -> list[Path]:
    """Interactive `npc init`: either the ready-to-play example NPC or a
    personalized skeleton. Every question shows its default; Enter accepts."""
    out(f"Creating a campaign in {campaign_dir.resolve()}")
    out("A campaign is a folder of plain markdown — everything can be "
        "edited later, any editor.\n")
    out("Name your NPC, or press Enter to start with the ready-to-play "
        "example (Vess of the Glass Monolith, a wary Vault Priest you can "
        "talk to immediately).")
    name = ask("NPC name [keep Vess]: ").strip()
    overrides: dict[str, str] = {}
    if name:
        out("\nOne line about who they are — this seeds the character sheet "
            "and guides the LLM.")
        concept = ask(f"Who is {name}? ").strip() \
            or "a person of few words, not yet described"
        overrides = {"character.md": skeleton_character(name, concept),
                     "secrets.md": skeleton_secrets(name)}
    created = init_campaign(campaign_dir, overrides)
    _print_created(campaign_dir, created, out)
    return created


FILE_BLURBS = {
    "character.md": "WHO the NPC is — sheet, speech style, soft secrets",
    "adventure.md": "your campaign background, from the GM's point of view",
    "secrets.md": "GM-gated clues — the NPC asks YOU before revealing these",
    "logbook.md": "the NPC's memory; the LLM writes a summary each session",
    "config.toml": "models, voice, hotkey — all optional, sane defaults",
}


def _print_created(campaign_dir: Path, created: list[Path], out=print) -> None:
    if created:
        out("\nCreated:")
        for path in created:
            out(f"  {path.name:14s} {FILE_BLURBS.get(path.name, '')}")
    else:
        out("All campaign files already exist — nothing overwritten.")
    where = campaign_dir.as_posix()
    out(f"""
Next:
  1. Edit character.md and adventure.md; a few plain sentences are enough
     (or: npc new "a grumpy ferryman" {where}, for a drafted NPC)
  2. Add gated clues to secrets.md, reference docs (txt/md/pdf) to lore/
  3. uv run npc doctor --fix {where}    checks LLM, mic, voice; offers fixes
  4. uv run npc tune                    finds the model that fits this computer (once)
  5. uv run npc run {where}             play; /help lists the commands""")


LAST_CAMPAIGN = DEFAULT_VOICES_DIR.parent / "last-campaign"


def current_campaign() -> Path | None:
    """The campaign you are standing in, otherwise the one you played last."""
    from .roster import discover_character_files

    candidates = [Path.cwd()]
    if LAST_CAMPAIGN.exists():
        candidates.append(Path(LAST_CAMPAIGN.read_text(encoding="utf-8")))
    return next((c for c in candidates if discover_character_files(c)), None)


def remember_campaign(campaign_dir: Path) -> None:
    try:
        LAST_CAMPAIGN.parent.mkdir(parents=True, exist_ok=True)
        LAST_CAMPAIGN.write_text(str(campaign_dir), encoding="utf-8")
    except OSError:
        pass  # a convenience, never a reason not to play


def cmd_tune(args, ask=input) -> int:
    from dataclasses import replace

    from . import tune
    from .audio.recorder import AudioClip
    from .config import COMPUTER_CONFIG, read_toml, save_computer_setting
    from .llm import make_llm_client
    from .stt import WhisperTranscriber
    from .tts import PiperSpeaker, download_hint

    campaign = Path(args.campaign) if args.campaign else current_campaign()
    config = load_config(campaign or Path.cwd())

    def make_llm(model):  # patient: a slow computer needs an answer, not a timeout
        return make_llm_client(replace(config.llm, model=model, timeout_seconds=300))

    if not make_llm(config.llm.model).is_up():
        print(f"No LLM server at {config.llm.host}. Start it first: ollama serve",
              file=sys.stderr)
        return 1
    if not config.tts.voice_path.exists():
        print("The voice is needed to measure the wait. Download it:\n  "
              + download_hint(config.tts.voice, config.tts.voice_path.parent), file=sys.stderr)
        return 1

    print("Finding a model that fits this computer. Plug it in, and close games and "
          "other heavy programs. Ctrl-C stops without changing anything.")
    speaker = PiperSpeaker(config.tts.voice_path)
    clips = [AudioClip(*speaker.synthesize(text)) for text in tune.SPOKEN]
    whisper = config.stt.model
    transcriber = WhisperTranscriber(whisper, config.stt.language, config.stt.device)
    # stays loaded to the end: in play it shares the graphics card with the model
    seconds, _ = tune.measure_whisper(transcriber, clips)
    print(f"\nSpeech recognition ({whisper}, on {transcriber.device}): {seconds:.1f} s")
    try:
        if seconds > tune.WHISPER_SECONDS and whisper == "small" and tune.is_yes(ask(
                "That is slow. Try the smaller model, base (150 MB)? It hears names and "
                "Swedish less well. [Y/n] ")):
            transcriber = WhisperTranscriber("base", config.stt.language, config.stt.device)
            faster, heard = tune.measure_whisper(transcriber, clips)
            print(f"base: {faster:.1f} s" + ("" if heard else ", but it misheard the test lines"))
            if heard and faster < seconds:
                whisper, seconds = "base", faster

        gpu = tune.gpu_memory_mb()
        if config.llm.backend == "ollama":
            models = tune.candidates(gpu, tune.ram_mb())
        else:  # other apps load their own models: test the one they have
            models = [tune.Model(config.llm.model, 0, 0)]
        if not models:
            print("This computer has too little memory for any model we have tested.")
            return 1
        best = tune.choose(models, make_llm, seconds, lambda text: speaker.synthesize(text), ask)
        if best is None:
            print("\nNo tested model is good enough here. Nothing was changed.")
            return 1
        if config.llm.backend != "ollama" or not tune.is_yes(
                ask(f"\nUse {best.model} on this computer? [Y/n] ")):
            print("Nothing was changed.")
            return 0
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Nothing was changed.")
        return 1
    save_computer_setting("llm", "model", best.model)
    if whisper != config.stt.model:
        save_computer_setting("stt", "model", whisper)
    print(f"Saved in {COMPUTER_CONFIG}, for every campaign.")
    own = read_toml(config.campaign_dir / "config.toml")
    for section, value in (("llm", best.model), ("stt", whisper)):
        if own.get(section, {}).get("model", value) != value:
            print(f"! {config.campaign_dir / 'config.toml'} has its own model under "
                  f"[{section}], and that one wins. Remove the line to use {value}.")
    return 0


def cmd_new(args) -> int:
    from .create import run_new
    from .llm import make_llm_client

    campaign = Path(args.campaign) if args.campaign else current_campaign()
    if campaign is None or not campaign.is_dir():
        print("Which campaign? npc new \"<one sentence>\" campaigns/mygame", file=sys.stderr)
        return 1
    config = load_config(campaign)
    speak = None
    if config.tts.voice_path.exists():
        def speak(line, _speaker=[]):  # noqa: B006  (loaded once, when first used)
            from .tts import PiperSpeaker

            if not _speaker:
                _speaker.append(PiperSpeaker(config.tts.voice_path))
            _speaker[0].say(line)
    try:
        written = run_new(config, args.idea, make_llm_client(config.llm), speak)
    except (EOFError, KeyboardInterrupt):
        written = []
    if not written:
        print("Nothing saved.")
        return 0
    for path in written:
        print(f"saved {path}")
    print("They join the campaign the next time it starts, or now with /reload.")
    return 0


def cmd_init(args) -> int:
    campaign_dir = Path(args.campaign)
    if sys.stdin.isatty():
        run_init_wizard(campaign_dir)
    else:  # scripted/piped: keep init non-interactive and example-based
        created = init_campaign(campaign_dir)
        _print_created(campaign_dir, created)
    return 0


def _is_campaign(args, campaign_dir: Path) -> bool:
    """Whether there is an NPC to play here; says what to do when there isn't."""
    from .roster import discover_character_files

    if discover_character_files(campaign_dir):
        return True
    where = "the current directory" if args.campaign == "." else str(campaign_dir)
    print(f"{where} is not a campaign (no character.md or characters/*.md).\n"
          f"Point at one (npc {args.command} campaigns/mygame) or create one: "
          "npc init campaigns/mygame", file=sys.stderr)
    return False


def cmd_doctor(args) -> int:
    from .doctor import apply_fixes, print_report, run_checks

    config = load_config(Path(args.campaign))
    if not _is_campaign(args, config.campaign_dir):
        return 1
    print(f"Checking setup for {config.campaign_dir} …")
    checks = run_checks(config, deep=True)
    print_report(checks)
    if args.fix and not all(c.ok for c in checks):
        if not sys.stdin.isatty():
            print("--fix skipped: not an interactive terminal")
        elif apply_fixes(checks):
            print("\nRe-checking …")
            checks = run_checks(config, deep=True)
            print_report(checks)
    all_ok = all(c.ok for c in checks)
    if all_ok:
        print("\nAll good — ready to play.")
    else:
        print("\nFix the FAILs above (commands are copy-pasteable).")
        if not args.fix and any(c.fixer for c in checks if not c.ok):
            print("Or let npc do the safe ones itself: "
                  f"npc doctor --fix {args.campaign}")
    return 0 if all_ok else 1


def cmd_transcribe(args) -> int:
    import wave

    import numpy as np

    from .audio.recorder import AudioClip
    from .stt import WhisperTranscriber

    config = load_config(Path(args.campaign))
    with wave.open(args.file, "rb") as w:
        if w.getsampwidth() != 2:
            print("only 16-bit PCM wav supported", file=sys.stderr)
            return 1
        frames = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        if w.getnchannels() > 1:
            frames = frames.reshape(-1, w.getnchannels()).mean(axis=1).astype(np.int16)
        clip = AudioClip(samples=frames, sample_rate=w.getframerate())
    transcriber = WhisperTranscriber(config.stt.model, config.stt.language,
                                     config.stt.device)
    print(transcriber.transcribe(clip))
    return 0


def cmd_say(args) -> int:
    from .tts import PiperSpeaker, download_hint

    config = load_config(Path(args.campaign))
    voice_path = config.tts.voice_path
    if not voice_path.exists():
        print(f"voice not found: {voice_path}", file=sys.stderr)
        print(f"download it: {download_hint(config.tts.voice, voice_path.parent)}",
              file=sys.stderr)
        return 1
    PiperSpeaker(voice_path).say(args.text)
    return 0


def cmd_deck(args, ask=input) -> int:
    from .deck import PAGES_DIR, write_page

    if not PAGES_DIR.is_dir():
        print("StreamController is not installed, or has not been started yet.\n"
              "Install it: flatpak install flathub com.core447.StreamController",
              file=sys.stderr)
        return 1
    if ask(f"Add the page NPC to {PAGES_DIR}? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing written.")
        return 0
    try:
        write_page()
    except FileExistsError:
        print("There is already a page called NPC; it was left alone. Rename or "
              "delete it in StreamController to get a new one.", file=sys.stderr)
        return 1
    print("Done. Choose the page NPC in StreamController. It needs the Requests "
          "plugin from its store.")
    return 0


def cmd_run(args) -> int:
    from .app import NPCApp
    from .audio.cues import play_cue
    from .doctor import print_report, run_checks
    from .events import NpcSwitched, TurnCompleted, format_timings, print_event
    from .llm import make_llm_client

    config = load_config(Path(args.campaign))
    if not _is_campaign(args, config.campaign_dir):
        return 1

    remember_campaign(config.campaign_dir)
    checks = run_checks(config, deep=False)
    if not print_report(checks):
        print("\nCannot start — fix the hard failures above (or run `npc doctor`).",
              file=sys.stderr)
        return 1
    failed_soft = {c.name.split(" (")[0] for c in checks if not c.ok}
    if "Audio subsystem" in failed_soft:
        failed_soft |= {"Audio input", "Audio output"}

    llm = make_llm_client(config.llm)

    transcriber = recorder = None
    if not ({"Whisper model", "Audio input", "Push-to-talk"} & failed_soft):
        from .audio.recorder import MicRecorder, select_microphone
        from .stt import WhisperTranscriber

        microphone = select_microphone(config.audio.microphone)
        print("Loading whisper model…")
        transcriber = WhisperTranscriber(config.stt.model, config.stt.language,
                                         config.stt.device)
        recorder = MicRecorder(silence_seconds=config.stt.vad_silence_seconds,
                               max_seconds=config.stt.vad_max_seconds,
                               device=microphone)
    else:
        print("! voice input disabled this session (see FAILs above); /say still works")

    speaker = make_speaker = player = None
    if "Audio output" not in failed_soft:
        from .audio.player import AudioPlayer

        # ONE AudioPlayer for every voice and cue: its persistent output stream
        # is what keeps the ALSA PipeWire plugin's close bug out of sessions
        player = AudioPlayer()
    if player is not None and "Piper voice" not in failed_soft:
        from .tts import PiperSpeaker

        speaker = PiperSpeaker(config.tts.voice_path, player=player)

        def make_speaker(voice_path, _player=player):
            return PiperSpeaker(voice_path, player=_player)
    else:
        print("! spoken replies disabled this session (see FAILs above)")

    overlay = None
    lan_mode = not is_loopback(config.overlay.listen)

    def on_event(event):
        print_event(event)
        broadcast(event)
        if config.audio.cues and player is not None:
            play_cue(player, event)  # last: it blocks for a moment and may fail

    def broadcast(event):
        if args.timings and isinstance(event, TurnCompleted):
            print(format_timings(event))
        if overlay is None or type(event).dm_only:
            return  # dm_only (secret ids/hints) never reaches the websocket
        if lan_mode and not type(event).table_safe:
            return  # on the LAN only play events cross; GM console stays home
        if isinstance(event, NpcSwitched):
            # late-connecting OBS pages get the current name in Hello
            overlay.hello["npc_name"] = event.npc_name
        overlay.publish(event)

    app = NPCApp(config, llm=llm, transcriber=transcriber, recorder=recorder,
                 speaker=speaker, make_speaker=make_speaker, on_event=on_event)
    if sys.stdin.isatty():
        rescue_sessions(app)

    if config.overlay.enabled or args.overlay:
        from .overlay import OverlayServer

        try:
            overlay = OverlayServer(config.overlay.port,
                                    hello={"npc_name": app.npc_name,
                                           "session_no": app.session_no},
                                    listen=config.overlay.listen)
            overlay.start()
            for line in overlay_announcement(config.overlay.listen, overlay.port):
                print(line)
        except Exception as e:
            overlay = None
            print(f"! overlay disabled: {e}")

    from .remote import RemoteServer

    remote = None
    try:
        # OBS runs here, so it reaches an overlay on any address through loopback,
        # unless that overlay listens on one LAN address only
        listen = config.overlay.listen
        host = "127.0.0.1" if is_loopback(listen) or listen in ("0.0.0.0", "::") else listen
        remote = RemoteServer(app, f"http://{host}:{overlay.port}" if overlay else None)
        remote.start()
        print(f"panel: http://127.0.0.1:{remote.port}   ← buttons, Stream Deck and OBS")
    except OSError as e:
        print(f"! Stream Deck buttons disabled: {e} (is npc already running?)")

    app.start()
    print("\n" + quickstart(app, config, voice_on=recorder is not None) + "\n")

    action = _run_repl(app, config, ptt_enabled=recorder is not None)
    if remote is not None:
        remote.stop()
    end_session(app, action)  # end-of-session events still broadcast
    try:
        llm.release()
    except Exception:  # the server may be gone; there is nothing left to save
        pass
    if overlay is not None:
        overlay.stop()
    print("Farewell.")
    return 0


def end_session(app, action: str, ask=input) -> None:
    """Leave the session without losing the NPC's memory by accident: every
    way out but /end asks first, and a failed summary can be retried."""
    answer = None
    if action != "end" and app.has_unsaved_turns:
        answer = _yes("Save the session to the logbook before leaving? [Y/n] ", ask)
    while not app.shutdown(summarize=action == "end" or answer is True):
        if not _yes("The summary was not saved. Try again? [Y/n] ", ask):
            print("Not summarized; npc offers it again the next time you start.\n"
                  f"The full transcript is in {app.transcript.path}")
            return
    if answer is False:
        app.forget_unsaved()


def _yes(question: str, ask=input) -> bool | None:
    """Enter means yes. None: closed or interrupted, so nobody decided."""
    try:
        return ask(question).strip().lower() in ("", "y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def rescue_sessions(app, ask=input) -> None:
    """Offer what a closed window, a crash or a flat battery left behind."""
    from .session.logbook import Unsaved

    for old in Unsaved.left_behind(app.config.sessions_dir):
        names = " and ".join(slot.name for slot in app.roster.values()
                             if slot.stem in old.npcs)
        if not names:
            continue  # the NPC is gone from the campaign, and its logbook too
        lines = "1 line" if old.player_lines == 1 else f"{old.player_lines} lines"
        answer = _yes(f"The session with {names} on {old.date} ({lines}) is not in "
                      "the logbook. Add it now? [Y/n] ", ask)
        if answer is None:
            return
        if not answer:
            old.write({})
            continue
        print("Adding it to the logbook…")
        try:
            saved = app.rescue(old)
        except KeyboardInterrupt:
            saved = False
        if not saved:
            print("It stays on disk; npc asks again the next time you start.")
            return


def lan_address(listen: str) -> str:
    """The address table devices should type: the configured IP, or (for
    0.0.0.0 / ::) this machine's outbound LAN address via the UDP-connect
    trick — no packet is actually sent."""
    if listen not in ("0.0.0.0", "::"):
        return listen
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return socket.gethostname()


def overlay_announcement(listen: str, port: int) -> list[str]:
    """The overlay lines printed at session start — loopback stays terse,
    LAN mode names the URL to type and says exactly what crosses the wire."""
    if is_loopback(listen):
        return [f"overlay: http://127.0.0.1:{port}"]
    return [
        f"overlay (LAN): http://{lan_address(listen)}:{port}   ← open on the tablet",
        "! the overlay is visible to EVERYONE on this network, unencrypted.",
        "! it broadcasts play events only — GM notes, secrets, and console",
        "! output never leave this machine.",
    ]


def quickstart(app, config, voice_on: bool) -> str:
    """The lines shown when a session starts: only what applies to THIS
    campaign, each line naming the action it enables."""
    lines = [f"{app.npc_name} is listening — session {app.session_no}."]
    if voice_on:
        verb = "tap" if config.hotkey.mode == "tap" else "hold"
        how = ("tap to talk, pause (or tap again) to send"
               if config.hotkey.mode == "tap" else "release to send")
        key = config.hotkey.key.removeprefix("KEY_").lower()  # KEY_SPACE → space
        lines.append(f"  {verb} {key:12s} speak as a player — {how}")
    else:
        lines.append("  (mic off this session — /say speaks for the player)")
    lines.append("  /say <text>       typed player line — the NPC answers aloud")
    lines.append("  <text> + Enter    GM note to the NPC (\"be more hostile\")")
    if len(app.roster) > 1:
        others = ", ".join(s.name for s in app.roster.values() if s is not app.active)
        lines.append(f"  /npc <name>       switch NPC — also here: {others}")
    locked = sum(len(slot.secrets.locked()) for slot in app.roster.values())
    if locked:
        clue = "clue" if locked == 1 else "clues"
        lines.append(f"  /secrets          {locked} gated {clue} loaded — "
                     "you approve every reveal")
    lore_words = sum(f.words for f in app.active.lore)
    if lore_words:
        lines.append(f"  lore              ~{lore_words:,} words of reference "
                     f"loaded for {app.npc_name}")
    lines.append("  /help             all commands · /end saves the session "
                 "on exit")
    return "\n".join(lines)


def _run_repl(app, config, ptt_enabled: bool) -> str:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.patch_stdout import patch_stdout

    from .console import CommandCompleter, key_bindings, prompt_text, status_bar

    session = PromptSession(lambda: prompt_text(app), completer=CommandCompleter(app),
                            bottom_toolbar=lambda: status_bar(app),
                            key_bindings=key_bindings(app), refresh_interval=0.5)
    listener = None
    if ptt_enabled:
        try:
            listener = _start_hotkey(app, config, session)
        except Exception as e:
            print(f"! push-to-talk disabled: {e}")

    try:
        with patch_stdout():
            while True:
                try:
                    line = session.prompt()
                except (EOFError, KeyboardInterrupt):
                    return "interrupt"
                action = app.handle_line(line)
                if action != "ok":
                    return action
    finally:
        if listener is not None:
            listener.stop()


def _start_hotkey(app, config, session):
    """Wire evdev press/release to the app; see _ptt_callbacks for how the
    hotkey coexists with the REPL when it is an ordinary typing key."""
    from .hotkey import PTTListener, find_ptt_devices, keycode_from_name

    keycode = keycode_from_name(config.hotkey.key)
    devices = find_ptt_devices(keycode, config.hotkey.device)
    typing_key = _key_types_text(config.hotkey.key) and not config.hotkey.grab
    on_press, on_release = _ptt_callbacks(app, session, typing_key=typing_key,
                                          tap_mode=config.hotkey.mode == "tap")
    listener = PTTListener(devices, keycode, on_press, on_release,
                           grab=config.hotkey.grab)
    listener.start()
    return listener


def _key_types_text(key_name: str) -> bool:
    """True for hotkeys that also insert a character into the terminal."""
    return bool(re.fullmatch(
        r"KEY_(SPACE|TAB|[A-Z0-9]|MINUS|EQUAL|COMMA|DOT|SLASH|SEMICOLON|APOSTROPHE|GRAVE)",
        key_name))


def _ptt_callbacks(app, session, typing_key: bool, tap_mode: bool = False):
    """Press/release handlers that coexist with the REPL.

    A hotkey that is an ordinary typing key (the default spacebar) causes two
    terminal artifacts:
    - pressing it while a line is half-typed (an OOC note, /say …) is typing,
      not push-to-talk — ignore the press entirely and let the character land
      in the buffer;
    - holding it on an empty line types characters into the prompt — snapshot
      the buffer on press and restore it (and flush stdin) on release.

    In tap mode a press toggles (app.toggle_talk) and key release only does the
    terminal cleanup.
    """
    import termios

    state = {"snapshot": "", "typing": False}

    def buffer_text() -> str:
        try:
            return session.app.current_buffer.text
        except Exception:
            return ""

    def on_press():
        text = buffer_text()
        if typing_key and text.strip():
            state["typing"] = True
            return
        state["typing"] = False
        state["snapshot"] = text
        if tap_mode:
            app.toggle_talk()
        else:
            app.on_ptt_press()

    def on_release():
        if state["typing"]:
            state["typing"] = False
            return
        if not tap_mode:
            app.on_ptt_release()
        try:
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
            pt_app = session.app
            saved = state["snapshot"]

            def restore():
                from prompt_toolkit.document import Document

                pt_app.current_buffer.set_document(Document(saved, len(saved)))

            if pt_app.is_running and pt_app.loop is not None:
                pt_app.loop.call_soon_threadsafe(restore)
        except Exception:
            pass

    return on_press, on_release


def main(argv=None) -> int:
    # Swedish player lines and ⚑/🔒 micro-copy must survive any locale:
    # force UTF-8 on the terminal streams (replace, never crash a session
    # over a glyph the terminal can't show)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="npc",
        description="Offline AI NPC voice agent for tabletop RPGs.",
    )
    parser.add_argument("--version", action="version", version=f"npc {__version__}")
    sub = parser.add_subparsers(dest="command")

    def add(name, func, help_text, campaign_optional=False):
        p = sub.add_parser(name, help=help_text)
        if campaign_optional:  # `npc run` inside a campaign dir just works
            p.add_argument("campaign", nargs="?", default=".",
                           help="campaign directory (default: current directory)")
        else:
            p.add_argument("campaign", help="campaign directory")
        p.set_defaults(func=func)
        return p

    add("init", cmd_init,
        "create a campaign directory (guided — answers a couple of questions)")
    p = sub.add_parser("tune", help="find the model that fits this computer")
    p.add_argument("campaign", nargs="?",
                   help="use this campaign's voice and settings (default: the last one)")
    p.set_defaults(func=cmd_tune)
    p = sub.add_parser("new", help="draft a new NPC from one sentence")
    p.add_argument("idea", help='such as "a grumpy ferryman who has seen something"')
    p.add_argument("campaign", nargs="?",
                   help="campaign directory (default: the current or last one)")
    p.set_defaults(func=cmd_new)
    p = add("run", cmd_run, "run the NPC for a play session",
            campaign_optional=True)
    p.add_argument("--timings", action="store_true",
                   help="print per-stage turn timings after each reply")
    p.add_argument("--overlay", action="store_true",
                   help="serve the OBS/table overlay (forces [overlay] enabled)")
    p = add("doctor", cmd_doctor, "check (and set up) everything the NPC needs",
            campaign_optional=True)
    p.add_argument("--fix", action="store_true",
                   help="offer to run the safe fixes (model pull, voice download)")
    sub.add_parser("deck", help="add a page with npc buttons to StreamController "
                                "(Stream Deck)").set_defaults(func=cmd_deck)
    p = add("transcribe", cmd_transcribe, "debug: transcribe a wav file")
    p.add_argument("file", help="16-bit PCM wav file")
    p = add("say", cmd_say, "debug: speak a line with the NPC voice")
    p.add_argument("text", help="text to speak")

    args = parser.parse_args(argv)
    if args.command is None:  # just `npc`: go on where you left off
        campaign = current_campaign()
        if campaign is None:
            parser.print_help()
            print("\nStart here: npc init campaigns/mygame")
            return 1
        print(f"Opening {campaign}")
        args = parser.parse_args(["run", str(campaign)])
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
