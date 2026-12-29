"""Startup checks with copy-pasteable fixes. `npc doctor` runs the deep
version (pre-downloads the whisper model); `npc run` runs the quick version
and refuses to start only on hard failures (Ollama + model)."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

from .config import Config, ConfigError, read_text
from .tts import download_hint


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    fix: str = ""
    hard: bool = False  # hard failures prevent `npc run` from starting
    fixer: Callable[[], None] | None = None  # safe in-process fix (--fix); never sudo
    fix_label: str = ""  # human sentence for the [y/N] prompt


def whisper_detail(device: str) -> str:
    """Pure so the CPU nudge is testable without loading a model."""
    if device == "cpu":
        return ("cached, running on CPU — with an NVIDIA GPU, reinstall as "
                'ttrpg-npc[cuda] for much faster transcription')
    return f"cached, running on {device}"


def run_checks(config: Config, deep: bool = False) -> list[CheckResult]:
    checks: list[CheckResult] = []

    # 1. LLM server (Ollama or any OpenAI-compatible app)
    from .llm import OllamaClient, make_llm_client

    client = make_llm_client(config.llm)
    is_ollama = isinstance(client, OllamaClient)
    up = client.is_up()
    checks.append(CheckResult(
        "LLM server", up, hard=True,
        detail=f"{config.llm.backend} at {config.llm.host}",
        fix=("curl -fsSL https://ollama.com/install.sh | sh   "
             "# then: systemctl --user start ollama  (or)  sudo systemctl start ollama"
             if is_ollama else
             "start your LLM app (Jan, LM Studio, …) and enable its local API "
             "server; put its address in config.toml under [llm] host"),
    ))

    # 2. LLM model present
    if up:
        has = client.has_model()
        detail = config.llm.model
        if not has:
            others = client.available_models()
            if others:
                detail += f" (available: {', '.join(others[:5])})"
        def fix_model():
            def progress(status: str) -> None:
                print(f"\r         {status:<60}", end="", flush=True)

            try:
                client.pull_model(progress)
            finally:
                print()

        checks.append(CheckResult(
            "LLM model", has, detail=detail, hard=True,
            fix=(f"ollama pull {config.llm.model}   # or let npc tune choose one"
                 if is_ollama else
                 "download/load the model in your LLM app, or set [llm] model in "
                 "config.toml to one of the available names"),
            fixer=fix_model if is_ollama else None,
            fix_label=f"pull {config.llm.model} with Ollama (may be several GB)",
        ))

    # 3. Whisper model cached (offline after first download)
    from .stt import local_model_path

    cached = local_model_path(config.stt.model) is not None
    detail = "cached" if cached else "not downloaded yet"
    if deep:
        # Loading it is the only way to learn which device it really got —
        # the CUDA→CPU fallback is silent, and on a GPU machine that is the
        # difference between 0.2 s and several seconds per turn.
        try:
            from .stt import WhisperTranscriber

            transcriber = WhisperTranscriber(config.stt.model, config.stt.language,
                                             config.stt.device)
            cached = True
            detail = whisper_detail(transcriber.device)
        except Exception as e:
            checks.append(CheckResult("Whisper model download", False, detail=str(e)))
    checks.append(CheckResult(
        f"Whisper model ({config.stt.model})", cached, detail=detail,
        fix="npc doctor   # downloads it (needs internet once)",
    ))

    # 4. Piper voice
    voice_path = config.tts.voice_path

    def fix_voice():
        from piper.download_voices import download_voice

        voice_path.parent.mkdir(parents=True, exist_ok=True)
        download_voice(config.tts.voice, voice_path.parent)

    checks.append(CheckResult(
        f"Piper voice ({config.tts.voice})", voice_path.exists(), detail=str(voice_path),
        fix=download_hint(config.tts.voice, voice_path.parent),
        fixer=fix_voice,
        fix_label=f"download the {config.tts.voice} voice (~60 MB)",
    ))
    checks.extend(npc_voice_checks(config))
    checks.extend(npc_secrets_checks(config))
    checks.extend(npc_lore_checks(config))

    # 5. Audio devices
    try:
        import sounddevice as sd

        checks.append(microphone_check(config, sd))
        try:
            dev = sd.query_devices(kind="output")
            checks.append(CheckResult("Audio output", True, detail=dev["name"]))
        except Exception as e:
            checks.append(CheckResult("Audio output", False, detail=str(e)))
    except Exception as e:
        checks.append(CheckResult(
            "Audio subsystem", False, detail=str(e),
            fix="sudo apt install libportaudio2",
        ))

    # 6. Push-to-talk key readable
    from .hotkey import HotkeyUnavailable, find_ptt_devices, keycode_from_name

    try:
        keycode = keycode_from_name(config.hotkey.key)
        devices = find_ptt_devices(keycode, config.hotkey.device)
        names = ", ".join(d.name for d in devices[:3])
        for d in devices:
            d.close()
        checks.append(CheckResult(f"Push-to-talk ({config.hotkey.key})", True, detail=names))
    except HotkeyUnavailable as e:
        checks.append(CheckResult(
            f"Push-to-talk ({config.hotkey.key})", False, detail=str(e),
            fix="sudo usermod -aG input $USER   # then log out and back in",
        ))

    if deep and (version := obs_version()):
        checks.append(CheckResult(
            "OBS", version[0] >= OBS_NEEDED, detail=".".join(map(str, version)),
            fix=f"the overlay needs OBS {OBS_NEEDED} or newer; export your scene "
                "collection, then: flatpak install flathub com.obsproject.Studio"))
    return checks


OBS_NEEDED = 31  # its browser is Chromium 127; the one in OBS 30 lacks CSS nesting


def obs_version() -> tuple[int, ...] | None:
    """The newest OBS installed, as a Flatpak or a package; None without one."""
    found = []
    for command in (["flatpak", "info", "com.obsproject.Studio"], ["obs", "--version"]):
        try:
            out = subprocess.run(command, capture_output=True, text=True, timeout=10,
                                 env={**os.environ, "LC_ALL": "C"}).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        if match := re.search(r"(?:Version:|OBS Studio -)\s*(\d+(?:\.\d+)*)", out):
            found.append(tuple(int(n) for n in match[1].split(".")))
    return max(found, default=None)


def microphone_check(config: Config, sd) -> CheckResult:
    """The configured microphone exists AND can record what whisper needs —
    some raw hardware devices refuse 16 kHz mono."""
    from .audio.recorder import (
        SAMPLE_RATE,
        select_microphone,
        sound_server_microphones,
    )

    wanted = config.audio.microphone
    try:
        device = select_microphone(wanted)
        name = wanted or sd.query_devices(kind="input")["name"]
        sd.check_input_settings(device=device, channels=1, dtype="int16",
                                samplerate=SAMPLE_RATE)
        return CheckResult("Audio input", True, detail=name)
    except Exception as e:
        names = list(sound_server_microphones().values()) or [
            d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0]
        return CheckResult(
            "Audio input", False, detail=str(e),
            fix=("set microphone under [audio] in config.toml to a part of one of "
                 f"these names, or remove it for the system default: {'; '.join(names)}"
                 if names else "connect a microphone"))


def npc_voice_checks(config: Config) -> list[CheckResult]:
    """[tts.voices] sanity: every key must name a character file stem, every
    mapped voice must exist on disk (downloadable via --fix). Named "NPC
    voice …" on purpose — cmd_run's soft-fail matching for "Piper voice"
    must not catch these, because a missing per-NPC voice only means a
    fallback to the default voice, never disabled speech."""
    from .roster import discover_character_files

    checks: list[CheckResult] = []
    stems = {ref.stem for ref in discover_character_files(config.campaign_dir)}
    for key in sorted(config.tts.voices):
        if key not in stems:
            checks.append(CheckResult(
                f"NPC voice mapping ({key})", False,
                detail=(f"no character file for stem {key!r} — have: "
                        f"{', '.join(sorted(stems)) or 'none'}"),
                fix="rename the [tts.voices] key or the character file",
            ))
    for voice in sorted(set(config.tts.voices.values()) - {config.tts.voice}):
        path = config.tts.voice_path_for(voice)

        def fix_npc_voice(voice=voice, path=path):
            from piper.download_voices import download_voice

            path.parent.mkdir(parents=True, exist_ok=True)
            download_voice(voice, path.parent)

        checks.append(CheckResult(
            f"NPC voice ({voice})", path.exists(), detail=str(path),
            fix=download_hint(voice, path.parent),
            fixer=fix_npc_voice,
            fix_label=f"download the {voice} voice (~60 MB)",
        ))
    if (config.character_file.exists()
            and (config.characters_dir / "character.md").exists()):
        checks.append(CheckResult(
            "Character files", False,
            detail="both character.md and characters/character.md exist — "
                   "the campaign-root file wins, the other is ignored",
            fix="rename characters/character.md",
        ))
    return checks


def npc_secrets_checks(config: Config) -> list[CheckResult]:
    """Parse every NPC's secrets file so format mistakes (missing hint:, bad
    mode, duplicate or invalid ids) surface here instead of silently
    disabling the secret mid-session. Soft: a broken file never blocks
    `npc run` — the app plays on without that NPC's secrets."""
    from .roster import discover_character_files
    from .session.secrets import SecretsError, SecretsSheet

    checks: list[CheckResult] = []
    for ref in discover_character_files(config.campaign_dir):
        if not ref.secrets_path.exists():
            continue
        try:
            sheet = SecretsSheet.load(ref.secrets_path)
        except (SecretsError, ConfigError) as e:
            checks.append(CheckResult(
                f"Secrets ({ref.stem})", False,
                detail=f"{ref.secrets_path.name}: {e}",
                fix="fix the secrets file — format is described in the "
                    "template secrets.md",
            ))
            continue
        locked = len(sheet.locked())
        revealed = len(sheet.revealed())
        checks.append(CheckResult(
            f"Secrets ({ref.stem})", True,
            detail=f"{locked} locked, {revealed} revealed",
        ))
    return checks


def npc_lore_checks(config: Config) -> list[CheckResult]:
    """Lore files load cleanly AND the resulting prompt fits the context
    window — an oversized prompt is silently truncated by Ollama, which
    plays like the NPC forgetting its instructions. All soft."""
    from .roster import discover_character_files, load_slot
    from .session.lore import estimate_tokens, suggest_num_ctx
    from .session.prompt import build_system_prompt

    checks: list[CheckResult] = []
    adventure = (read_text(config.adventure_file)
                 if config.adventure_file.exists() else "")
    for ref in discover_character_files(config.campaign_dir):
        slot = load_slot(ref, config)
        for error in slot.lore_errors:
            checks.append(CheckResult(
                f"Lore ({ref.stem})", False, detail=error,
                fix="fix or remove the file — .txt/.md are the most reliable",
            ))
        if slot.lore:
            words = sum(f.words for f in slot.lore)
            tokens = sum(estimate_tokens(f.text) for f in slot.lore)
            thin = [f.name for f in slot.lore
                    if f.pages and f.words / f.pages < 20]
            if thin:
                checks.append(CheckResult(
                    f"Lore ({ref.stem})", False,
                    detail=f"{', '.join(thin)}: extracted very little text — "
                           "scanned/image PDF?",
                    fix="convert it to .txt for reliable knowledge",
                ))
            else:
                checks.append(CheckResult(
                    f"Lore ({ref.stem})", True,
                    detail=f"{len(slot.lore)} file(s), ~{words:,} words "
                           f"(~{tokens:,} tokens)",
                ))
        if config.llm.backend == "ollama":
            system = build_system_prompt(
                slot.character, adventure,
                slot.logbook.tail(config.logbook_sessions_in_prompt),
                [], secrets=slot.secrets, lore=slot.lore)
            used = estimate_tokens(system) + 2000  # history + reply allowance
            budget = config.llm.num_ctx or 4096
            if used > budget:
                checks.append(CheckResult(
                    f"Context budget ({ref.stem})", False,
                    detail=f"prompt ≈ {used:,} tokens, window ~{budget:,} — "
                           "Ollama will silently truncate",
                    fix=f"set num_ctx = {suggest_num_ctx(used)} under [llm] "
                        "in config.toml (larger windows use more VRAM)",
                ))
    return checks


def apply_fixes(checks: list[CheckResult], ask=input, out=print) -> bool:
    """Interactively run the safe fixers of failed checks (`doctor --fix`).
    Returns True when anything was attempted, so the caller re-runs the
    checks. sudo-level problems (libportaudio2, the input group) never get a
    fixer — their fix strings stay copy-paste-only on purpose."""
    attempted = False
    for check in checks:
        if check.ok or check.fixer is None:
            continue
        answer = ask(f"  fix now — {check.fix_label or check.name}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            continue
        attempted = True
        try:
            check.fixer()
            out(f"  fixed: {check.name}")
        except Exception as e:
            out(f"  fix failed for {check.name}: {e}")
    return attempted


def print_report(checks: list[CheckResult], out=print) -> bool:
    """Prints PASS/FAIL lines; returns True if no hard check failed."""
    ok = True
    for c in checks:
        mark = "PASS" if c.ok else "FAIL"
        out(f"  [{mark}] {c.name}" + (f" — {c.detail}" if c.detail else ""))
        if not c.ok:
            if c.fix:
                out(f"         fix: {c.fix}")
            if c.hard:
                ok = False
    return ok
