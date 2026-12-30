# Roadmap

## Shipped

### v1.x

- **LLM timeouts + retry** ✓ — a hung or hiccuping LLM server degrades into a
  friendly error, never a stuck session.
- **Whisper hallucination guard** ✓ — energy gate on near-silent clips, a
  no-speech segment filter, and a blocklist for whisper's known phantom
  phrases (English and Swedish).
- **Streaming replies** ✓ — sentence-by-sentence LLM → TTS → playback;
  time-to-first-sound measured 3.4× faster (1.5 s → 0.4 s on an RTX 3060
  with qwen2.5:7b).

### v2.0 stage 1

- **Voice-only replies hardened** ✓ — narration ban with a few-shot example in
  the prompt plus quoted-dialogue extraction in the sanitizer
  (`scripts/probe_narration.py` re-checks any prompt/model change).
- **Tap-to-talk with voice-activity detection** ✓ — `[hotkey] mode = "tap"`:
  press once, trailing silence ends the recording.
- **OBS / table overlay** ✓ — `[overlay]` config or `npc run --overlay`: a
  localhost WebSocket broadcasting the event stream plus a bundled HTML page.
- **`npc doctor --fix`** ✓ — interactive Ollama model pull and Piper voice
  download; sudo-level fixes stay copy-paste-only.
- **Latency instrumentation** ✓ — `TurnCompleted` per-stage timings,
  `npc run --timings`, last/avg in `/status`.
- **`api_key`** ✓ for the OpenAI-compatible backend (`NPC_LLM_API_KEY`).

### v2.1

- **Multiple NPCs per campaign** ✓ — `characters/` directory, `/npc <name>`
  switching, per-character Piper voices, strictly per-NPC memory and logbooks.
- **GM-gated secrets** ✓ — clues in `secrets.md` the NPC only reveals after
  asking the GM at the console (`/yes`, `/no`, `/later`, `/reveal`,
  `/secrets`); the locked text never enters the prompt until approved, so it
  mechanically cannot leak (`scripts/probe_secrets.py` pins the behavior).
- **UTF-8 everywhere + guided onboarding** ✓ — `npc init` wizard, campaign-
  aware quick-start on `npc run`, grouped `/help`, did-you-mean commands,
  Swedish-safe streams and overlay JSON.
- **Lore (tier 1)** ✓ — per-NPC reference documents (`lore/`, .txt/.md/.pdf)
  injected as established fact; `[llm] num_ctx` with doctor measuring the
  real prompt and printing the exact value to set.

### v2.2

- **LAN overlay opt-in** ✓ — `[overlay] listen` with printed tablet URL and
  warning; beyond loopback only table-safe play events cross the network.
- **Docs that show** ✓ — recorded demo GIF, audio sample, overlay
  screenshot, the `examples/` campaign gallery, `ARCHITECTURE.md`.

### v1.0.0 — first public release

- **Release hygiene** ✓ — published to PyPI as
  [`ttrpg-npc`](https://pypi.org/project/ttrpg-npc/) (the command stays
  `npc`), `v1.0.0` git tag, `CHANGELOG.md`, `CONTRIBUTING.md`,
  `npc --version`.

### v1.0.2 – v1.2.0

- **Nothing lost, nothing leaked** ✓, **fast and accessible** ✓, **better
  hearing and feel** ✓ — see `PLAN.md` and `CHANGELOG.md`.

### v1.3.0

- **Hands on the deck** ✓ — Stream Deck, moods, OBS in one drag; see `PLAN.md`.

### v1.4.0

- **A terminal that explains itself, and NPCs from one sentence** ✓ — status bar,
  decision keys, Tab completion, `npc new` and the short character card.

### v1.5.0

- **The web panel** ✓ — the same buttons in a browser, with a card editor.

### v1.6.0

- **`npc tune`** ✓ — finds a model that fits the computer, by measuring it.

### v1.6.1

- **Less repetition** ✓ — sample lines are used once, speech habits go in Manner.

### v1.6.2

- **Fast and mindful in long sessions** ✓ — what is forgotten is summarized first.

### v1.7.0

- **No session lost** ✓ — `/quit` asks, and the next start rescues what a closed
  window or a crash left behind.

### v1.7.1

- **Choose who opens** ✓ — `first_npc` in `config.toml`.

### v1.7.2

- **A smaller overlay** ✓ — slim until somebody speaks, and no session number.

### v1.7.3

- **Second audit** ✓ — safer libraries, a clean source package, and no memory
  lost to a failed summary. The first release on PyPI since 1.0.1.

## Possible future work

- **Python 3.15** — when `onnxruntime` supports it, drop `--python 3.14` from the
  README and raise `.python-version`.
- **piper-tts 2.0** — it renames the package `piper` to `piper_tts`. Change the
  imports and `download_hint`, then lift the `<2` limit.

- **A tablet panel for the game master** — it shows secrets, so it needs pairing.

- **Streaming peek-ahead narration filter** — only if the probe starts showing
  quoteless leading narration again (prompt currently holds it at ~1 in 7,
  all quote-marked and caught by the sanitizer).
- **Lore tier 2 (retrieval)** — chunk + embed big documents (Ollama
  embeddings, offline) and inject only relevant passages; deferred until a
  real campaign outgrows a ~16k context window.
- **Test-suite trim (~-47 lines)** — next time these files are touched:
  `test_overlay.py:test_table_safe_tier_is_the_lan_contract` restates the
  tier block by hand in two tuples (and misses `PlayerSpoke`) — replace with
  one set-equality over `Event.__subclasses__()`, shorter and catches new
  events; `test_lan_bind_reachable` carries a bogus `unused_port_or_zero=0`
  parameter pytest tries to resolve as a fixture;
  `test_examples.py:test_gallery_shows_both_layouts` pins directory names
  the parametrized loader already walks; `scripts/render_samples.py` loops a
  one-entry `SAMPLES` dict.
