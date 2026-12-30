"""Campaign configuration: config.toml loaded over dataclass defaults."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_VOICES_DIR = Path.home() / ".local" / "share" / "npc" / "voices"
# what fits THIS computer (npc tune writes it); a campaign's own config.toml wins
COMPUTER_CONFIG = Path.home() / ".config" / "npc" / "config.toml"


@dataclass
class LlmConfig:
    backend: str = "ollama"  # or "openai" for Jan, LM Studio, llama.cpp, vLLM, …
    model: str = "qwen2.5:7b-instruct"
    host: str = "http://localhost:11434"
    timeout_seconds: float = 60.0  # per-request cap; a hung server becomes an error, not a stuck session
    retries: int = 1  # extra attempts after connection-level failures (never after HTTP errors)
    stream: bool = True  # speak sentence-by-sentence while the reply generates
    api_key: str = ""  # OpenAI-compatible servers only; NPC_LLM_API_KEY env var overrides
    num_ctx: int | None = None  # Ollama context window; raise when attaching lore
    think: bool = False  # Ollama: let reasoning models think first (seconds of silence)


@dataclass
class SttConfig:
    model: str = "small"
    language: str = "auto"  # "auto" detects per utterance (Swedish and English both work)
    device: str = "auto"
    silence_threshold_db: float = -45.0  # clips quieter than this never reach whisper
    vad_silence_seconds: float = 1.2  # tap mode: this much trailing silence ends a recording
    vad_max_seconds: float = 30.0  # tap mode: hard cap even if the room never goes quiet


@dataclass
class AudioConfig:
    microphone: str = ""  # part of the device name; "" = system default
    cues: bool = False  # short tones: listening, heard you, did not work


@dataclass
class TtsConfig:
    voice: str = "en_GB-alba-medium"
    voices_dir: str = str(DEFAULT_VOICES_DIR)
    voices: dict[str, str] = field(default_factory=dict)  # [tts.voices]: character stem → voice

    @property
    def voice_path(self) -> Path:
        return Path(self.voices_dir).expanduser() / f"{self.voice}.onnx"

    def voice_path_for(self, voice: str) -> Path:
        return Path(self.voices_dir).expanduser() / f"{voice}.onnx"


@dataclass
class OverlayConfig:
    enabled: bool = False  # broadcast events + serve the overlay page while running
    port: int = 8765
    listen: str = "127.0.0.1"  # your LAN IP or "0.0.0.0" lets table devices
    #                            connect — unauthenticated; see README before opening


@dataclass
class HotkeyConfig:
    key: str = "KEY_SPACE"
    mode: str = "hold"  # "hold" = push-to-talk; "tap" = tap once, silence auto-stops
    device: str = ""  # optional pin, e.g. /dev/input/by-id/usb-...-event-kbd
    grab: bool = False  # grab the device exclusively (only for a dedicated button!)


@dataclass
class Config:
    campaign_dir: Path
    llm: LlmConfig = field(default_factory=LlmConfig)
    stt: SttConfig = field(default_factory=SttConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    tts: TtsConfig = field(default_factory=TtsConfig)
    hotkey: HotkeyConfig = field(default_factory=HotkeyConfig)
    overlay: OverlayConfig = field(default_factory=OverlayConfig)
    first_npc: str = ""  # who opens the session; "" = the first in the roster
    history_limit: int = 40
    logbook_sessions_in_prompt: int = 3
    checkpoint_every_turns: int = 20
    min_clip_seconds: float = 0.25

    @property
    def character_file(self) -> Path:
        return self.campaign_dir / "character.md"

    @property
    def adventure_file(self) -> Path:
        return self.campaign_dir / "adventure.md"

    @property
    def logbook_file(self) -> Path:
        return self.campaign_dir / "logbook.md"

    @property
    def sessions_dir(self) -> Path:
        return self.campaign_dir / "sessions"

    @property
    def characters_dir(self) -> Path:
        return self.campaign_dir / "characters"

    @property
    def logbooks_dir(self) -> Path:
        return self.campaign_dir / "logbooks"


class ConfigError(Exception):
    pass


def read_text(path: Path) -> str:
    """Campaign files are hand-edited, so a wrong encoding is an ordinary
    mistake that deserves a plain message instead of a traceback."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise ConfigError(f"{path} is not UTF-8 text — re-save it as UTF-8") from e


def read_toml(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return tomllib.loads(read_text(path))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e


def save_computer_setting(section: str, key: str, value: str) -> None:
    """Changes one line in COMPUTER_CONFIG and leaves the rest as it was."""
    from .session.logbook import _atomic_write

    text = read_text(COMPUTER_CONFIG) if COMPUTER_CONFIG.exists() else (
        "# Settings for this computer, for every campaign. Same format as a\n"
        "# campaign's config.toml, which wins where both set something.\n")
    line = f"{key} = {json.dumps(value, ensure_ascii=False)}"
    header = re.search(rf"(?m)^\[{section}\][^\n]*$", text)
    if header is None:
        text = f"{text.rstrip()}\n\n[{section}]\n{line}\n"
    else:
        rest = text[header.end():]
        end = re.search(r"(?m)^\[", rest)
        body, after = (rest[:end.start()], rest[end.start():]) if end else (rest, "")
        body, found = re.subn(rf"(?m)^[ \t]*{key}[ \t]*=.*$", lambda _: line, body, count=1)
        text = text[:header.end()] + (body if found else f"\n{line}{body}") + after
    try:
        saved = tomllib.loads(text)[section][key] == value
    except (tomllib.TOMLDecodeError, KeyError, TypeError):
        saved = False
    if not saved:
        raise ConfigError(f"could not change {COMPUTER_CONFIG}; add this under "
                          f"[{section}] yourself: {line}")
    COMPUTER_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(COMPUTER_CONFIG, text)


def load_config(campaign_dir: Path) -> Config:
    """Load <campaign_dir>/config.toml over COMPUTER_CONFIG; every key is optional."""
    campaign_dir = campaign_dir.expanduser().resolve()
    toml_path = campaign_dir / "config.toml"
    data = read_toml(COMPUTER_CONFIG)
    for key, value in read_toml(toml_path).items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key] |= value
        else:
            data[key] = value
    if COMPUTER_CONFIG.exists():  # an error below can come from either file
        toml_path = f"{toml_path} or {COMPUTER_CONFIG}"

    def section(cls, name):
        try:
            return cls(**data.get(name, {}))
        except TypeError as e:
            valid = ", ".join(cls.__dataclass_fields__)
            raise ConfigError(f"{toml_path}: bad [{name}] section ({e}); valid keys: {valid}") from e

    top = {
        k: data[k]
        for k in ("first_npc", "history_limit", "logbook_sessions_in_prompt",
                  "checkpoint_every_turns", "min_clip_seconds")
        if k in data
    }
    config = Config(
        campaign_dir=campaign_dir,
        llm=section(LlmConfig, "llm"),
        stt=section(SttConfig, "stt"),
        audio=section(AudioConfig, "audio"),
        tts=section(TtsConfig, "tts"),
        hotkey=section(HotkeyConfig, "hotkey"),
        overlay=section(OverlayConfig, "overlay"),
        **top,
    )
    if not isinstance(config.first_npc, str):
        raise ConfigError(f'{toml_path}: first_npc must be a name in quotes, '
                          f'e.g. first_npc = "vess", got {config.first_npc!r}')
    if config.hotkey.mode not in ("hold", "tap"):
        raise ConfigError(f'{toml_path}: hotkey.mode must be "hold" or "tap", '
                          f"got {config.hotkey.mode!r}")
    if not config.overlay.listen.strip():
        raise ConfigError(f"{toml_path}: overlay.listen must be an address "
                          '("127.0.0.1", your LAN IP, or "0.0.0.0")')
    ctx = config.llm.num_ctx
    if ctx is not None and (isinstance(ctx, bool) or not isinstance(ctx, int)
                            or ctx <= 0):
        raise ConfigError(f"{toml_path}: llm.num_ctx must be a positive "
                          f"integer (e.g. num_ctx = 8192), got {ctx!r}")
    if not isinstance(config.llm.think, bool):
        raise ConfigError(f"{toml_path}: llm.think must be true or false, "
                          f"got {config.llm.think!r}")
    if not isinstance(config.audio.microphone, str):
        raise ConfigError(f"{toml_path}: audio.microphone must be a name in "
                          f"quotes, got {config.audio.microphone!r}")
    if not isinstance(config.audio.cues, bool):
        raise ConfigError(f"{toml_path}: audio.cues must be true or false, "
                          f"got {config.audio.cues!r}")
    for key, value in config.tts.voices.items():
        if not isinstance(value, str):
            raise ConfigError(f"{toml_path}: [tts.voices] entries must be "
                              f'strings ({key} = "voice-name"), got {value!r}')
    if os.environ.get("NPC_LLM_API_KEY"):
        config.llm.api_key = os.environ["NPC_LLM_API_KEY"]
    return config
