# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.7.3] — 2026-12-30

### Security

- PDF lore needs `pypdf` 7.2 or later. Older versions have known security holes.
- The source package holds only the project's own files. In 1.0.0 and 1.0.1 it also
  held the author's local editor settings; no passwords or keys.

### Fixed

- The install commands ask for Python 3.14: with 3.15 the installation fails,
  because `onnxruntime` does not support it yet.
- `piper-tts` stays below 2.0, which will not work with this version of `npc`.
- An empty summary from the model never replaces what the logbook already says.
- If a summary fails, the NPC keeps the conversation word for word a while longer,
  instead of forgetting what is not in the logbook.
- A double-click on Talk in the panel can no longer leave the microphone open.

## [1.7.2] — 2026-12-30

### Changed

- The overlay leaves more of the map free: only the name and state until somebody
  speaks, and no session number.

## [1.7.1] — 2026-12-30

### Added

- `first_npc` in `config.toml` chooses who opens the session.
- The README shows how to back up a campaign or move it to another computer.

## [1.7.0] — 2026-12-30

### Added

- A session that ended with a closed window, a crash or a flat battery is found at
  the next start, and `npc` offers to add it to the logbook.
- `/exit` does the same as `/quit`.

### Changed

- `/quit` asks before it drops a conversation that is not in the logbook.
- The start screen names the other NPCs in the campaign.

### Fixed

- `npc doctor` says so when the folder is not a campaign, instead of "All good".
- Two sessions started within the same minute no longer share a transcript.
- The TV overlay shows the NPC's name when a new session starts, without lines from
  the last one, and screen readers hear who is speaking.

## [1.6.2] — 2026-12-29

### Changed

- An NPC only forgets the wording of what is already in its logbook. Older
  exchanges are condensed first, so names, gifts and promises last all evening.
- `history_limit` is 40 messages by default, up from 30. A full history is cut to
  half, instead of losing a message every turn.
- Summaries during play stop as soon as somebody talks, and are tried again after
  the next reply.

### Fixed

- Replies no longer get slower after about 15 exchanges: the wait for the first
  word went from 0.4 to 1.9 s on `gemma4:12b`, and now stays at 0.4 s.

## [1.6.1] — 2026-12-29

### Changed

- `npc new` suggests a habit of speech, such as a pet phrase, in **Manner**.
- The blind test, `scripts/compare_models.py`, is now one conversation, so each
  model knows what it has already said.

### Fixed

- An NPC no longer comes back to a line from its own sheet later in the session:
  a "Would say" line leaves the prompt once it has been said.

## [1.6.0] — 2026-12-28

### Added

- `npc tune` finds a model that fits the computer: it measures the wait and
  tests character and secrets, and says so when nothing is good enough.
- `~/.config/npc/config.toml` holds settings for one computer, for every
  campaign. A campaign's own `config.toml` still wins.

### Changed

- `npc init` no longer writes a model into the campaign; `npc tune` chooses it.

## [1.5.0] — 2026-12-28

### Added

- The panel at `http://127.0.0.1:8766`: the Stream Deck's buttons in a browser
  window, with the full hint, the last exchange and an editor for the card. It
  can be installed as an app, and works on this computer only.
- A card that was changed in another program is never overwritten.

### Changed

- The help for OBS and Stream Deck moved to `http://127.0.0.1:8766/setup`.

## [1.4.0] — 2026-12-28

### Added

- `npc new "<one sentence>"` drafts a character card that fits your adventure.
  Keep it, get a new version of one line, write your own, or hear it first.
- `npc` alone opens the campaign you are in, or the last one you played.
- F2, F3 and F4 answer a secret request. Tab completes commands, NPCs, moods and
  secret ids.
- A status bar: who you talk to, what they do, and what waits for a decision,
  also when it is another NPC who waits.
- `npc init` suggests `gemma4:12b` when the graphics card has room for it.
- `scripts/compare_models.py`: a blind test to pick a model by its lines.

### Changed

- The prompt says what typing does: `note to Vess>` instead of `gm>`.
- `/reveal` alone approves what is pending, and `/refuse` denies it. `/yes` and
  `/no` still work.
- The character sheet is now a short card. Older sheets work unchanged.
- `<!-- comments -->` in a character sheet are for you; the NPC no longer sees
  them. A `Looks:` comment is shown when you switch to that NPC.

## [1.3.0] — 2026-12-28

### Added

- `npc deck` writes a ready Stream Deck page for StreamController: talk, stop,
  next NPC, moods, and the answer to a secret request, one press each.
- A local control API on `http://127.0.0.1:8766` for buttons and scripts. Only
  this computer can reach it, and websites are refused.
- `/mood friendlier`, `colder` or `frightened`, one at a time, and
  `/mood wrap-up` to end the conversation with the next reply.
- A setup page with one link to drag into OBS. In OBS the overlay has larger
  text and fades away after 8 quiet seconds.
- `npc doctor` warns when OBS is too old for the overlay.

### Fixed

- Tap-to-talk never sent anything while music was playing. It now recognises
  speech instead of waiting for silence.
- A website with a name such as `127.evil.example` could pass as this computer
  and read the overlay's events.

## [1.2.0] — 2026-12-28

### Added

- Whisper is told which names to expect: the NPCs, and people and places from
  the character sheet, adventure notes and lore. In a test with synthetic speech
  it got 26 of 26 made-up names right, up from 3. Names from `secrets.md` are
  never used.
- `[audio] microphone` picks a microphone by a part of its name, and
  `npc doctor` lists the names when it does not match.
- `[audio] cues`, off by default: short tones for "listening", "heard you" and
  "try again", so nobody has to watch the terminal.

### Changed

- `npc doctor` also checks that the microphone can record at 16 kHz.
- The README recommends `gemma4:12b` for GPUs with 12 GB or more.

## [1.1.0] — 2026-12-28

### Added

- The LLM is loaded when the session starts and stays loaded for an hour, not
  Ollama's 5 minutes, so the first line after a long scene is answered at once.
  When you leave, it goes back to 5 minutes.
- `[llm] think`, off by default. Reasoning models such as `gemma4` used to think
  in silence for many seconds before every reply.
- The overlay announces each finished line to screen readers, in plain words.
- `ACCESSIBILITY.md`.

### Changed

- Lines typed with `/say` are shown on the overlay and in the terminal, like
  spoken ones.

### Fixed

- `turbo`, `large-v3-turbo` and the `distil` whisper models no longer count as
  "not downloaded", which turned voice input off.
- Whisper no longer contacts Hugging Face at every start. Once downloaded, it is
  loaded from disk.
- English replies are no longer rejected as foreign for words like "die" and
  "till" or names like Zoë.
- Pressing the key while a reply is being prepared for speech now stops it, and
  no new recording can start while the last one is transcribed.
- The overlay's status light respects reduced motion.

## [1.0.2] — 2026-12-28

### Fixed

- Long sessions are summarized completely. The transcript used to be sent in
  one piece, Ollama silently dropped what did not fit the context window, and
  the logbook lost most of the evening. New turns are now folded into the
  summary in pieces that fit.
- Approving a secret no longer overwrites edits made to `secrets.md` since it
  was loaded. A file that cannot be parsed is left untouched.
- Losing the audio device during a long reply no longer hangs the NPC. The
  reply is shown and recorded, and the next one opens the device again.
- `/reload` with a broken or non-UTF-8 file keeps the loaded text instead of
  ending the session, and `/end` offers to retry a failed summary.
- `/yes`, `/no` and `/later` always decide the secret they were typed for, even
  with an `/npc` switch still in the queue.

### Changed

- Ctrl-C and Ctrl-D ask whether to save the session summary before leaving.

### Security

- The overlay refuses connections from other websites. Any page open in a
  browser on the same machine could read the events, GM notes included.
- `[CHECK:id]` markers with a missing or wrong bracket are no longer spoken or
  shown on the overlay, where they revealed the secret's id.

## [1.0.1] — 2026-11-11

### Changed

- The GitHub repository is now `seetee/ttrpg-npc`, matching the PyPI package
  name (old `seetee/npc` URLs redirect). The command stays `npc`.

### Fixed

- `npc doctor` no longer prints a copy-pasteable voice-download command that
  only works inside a source checkout — the hint (and `npc say`'s) now uses the
  running interpreter, so it works for `uv tool` and `pipx` installs. ([#3])
- `npc doctor` output is a report again: the Hugging Face "set a HF_TOKEN" nag
  and ctranslate2's float16→float32 notice are silenced, and the whisper check
  now names the device it actually got (`cached, running on cuda` / a CPU line
  that points at the `[cuda]` extra) — the silent GPU→CPU fallback used to be
  visible only as that cryptic warning. ([#3])
- `npc doctor` points at `--fix` when a failing check has a safe auto-fix.
- README/CLAUDE.md documented `npc say` and `npc transcribe` with their
  arguments reversed; the campaign directory comes first.
- Install docs: `evdev` publishes no wheels, so **every** install path compiles
  it and needs `python3-dev` + a compiler — not just `pipx`. The README now
  lists them among the system packages, and no longer claims `uv tool install`
  avoids the problem (uv prefers an existing system Python over downloading a
  managed one; `--managed-python` is the no-sudo way out). ([#2])

[#2]: https://github.com/seetee/ttrpg-npc/issues/2
[#3]: https://github.com/seetee/ttrpg-npc/issues/3

## [1.0.0] — 2026-07-19

First public release, published to PyPI as
[`ttrpg-npc`](https://pypi.org/project/ttrpg-npc/) (the installed command is
`npc`). Everything below works fully offline.

### Voice pipeline

- Push-to-talk (hold) and tap-to-talk (voice-activity detection) recording via
  evdev — works on Wayland, barge-in interrupts a speaking NPC.
- Speech-to-text with faster-whisper, Swedish/English auto-detect, with a
  three-layer guard against whisper hallucinations on near-silence (energy
  gate, no-speech segment filter, phantom-phrase blocklist).
- Local LLM replies via Ollama (native) or any OpenAI-compatible server
  (Jan, LM Studio, llama.cpp, vLLM), with timeouts and retry.
- Text-to-speech with Piper (British English `en_GB-alba-medium` by default),
  streamed sentence-by-sentence for ~3.4× faster time-to-first-sound.
- Replies locked to in-character, voice-only English: narration/stage-direction
  sanitizer and a foreign-language re-ask that survives direct baiting.

### At the table

- Multiple NPCs per campaign (`characters/`, `/npc <name>` switching), each
  with its own Piper voice, memory, logbook, and session summaries.
- GM-gated secrets: locked clue bodies never enter the prompt until the GM
  approves at the console (`/yes`, `/no`, `/later`, `/reveal`, `/secrets`) —
  the model mechanically cannot leak text it never saw.
- Lore documents (`lore/`, .md/.txt/.pdf) injected as established fact, with
  `[llm] num_ctx` support and doctor measuring the real prompt size.
- OBS/table overlay over WebSocket with an opt-in LAN mode for a tablet at
  the table; DM-only events never cross the network.
- Crash-safe session transcripts and per-session logbook summaries.

### Tooling & onboarding

- `npc init` guided campaign wizard, campaign-aware quick-start on `npc run`,
  grouped `/help`, did-you-mean command suggestions.
- `npc doctor [--fix]` checks (and safely sets up) models, voices, audio, and
  permissions; prints the exact `num_ctx` to configure.
- `npc run --timings` per-stage latency instrumentation; last/avg in `/status`.
- Debug helpers: `npc say`, `npc transcribe`.
- Example campaign gallery (`examples/`), recorded demo, `ARCHITECTURE.md`.

### Pre-release history

Development milestones before this release were tracked internally as
v1.x (timeouts, hallucination guard, streaming), v2.0 (voice-only hardening,
tap-to-talk, overlay, doctor --fix, timings), v2.1 (multiple NPCs, gated
secrets, UTF-8 + onboarding, lore), and v2.2 (LAN overlay, docs) — see
`ROADMAP.md` for the map.

[1.7.3]: https://github.com/seetee/ttrpg-npc/releases/tag/v1.7.3
[1.0.1]: https://github.com/seetee/ttrpg-npc/releases/tag/v1.0.1
[1.0.0]: https://github.com/seetee/ttrpg-npc/releases/tag/v1.0.0
