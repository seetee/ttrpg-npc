# Plan

From the full review on 2026-12-28. One pull request per release, in this
order; the app works after every step.

## 1.0.2 — lose nothing, leak nothing

- [x] Summaries cover the whole session, in pieces that fit the context window
- [x] A reveal never overwrites edits made to `secrets.md` since it was loaded
- [x] A lost audio device never hangs the NPC, and playback can recover
- [x] `/reload` and `/end` survive broken files and a stopped LLM server
- [x] Only the overlay's own page may connect to it from a browser
- [x] Malformed `[CHECK:id]` markers are never spoken or shown
- [x] `/yes`, `/no` and `/later` decide the secret they were typed for
- [x] Ctrl-C and Ctrl-D ask before dropping the summary

## 1.1.0 — fast and accessible

- [x] Whisper turbo and distil models are recognised as downloaded
- [x] Whisper loads from disk without contacting Hugging Face
- [x] The LLM is loaded at startup and stays loaded between scenes
- [x] `think` setting, off by default, for models that reason before answering
- [x] English lines are no longer mistaken for another language
- [x] Barge-in works while speech is being prepared; no recording during STT
- [x] Overlay: reduced motion, replies announced to screen readers, `/say` shown
- [x] `ACCESSIBILITY.md`

## 1.2.0 — better hearing and feel

- [x] Names from the campaign files as Whisper hotwords
- [x] Sound cues for listening, heard you and try again (`[audio] cues`)
- [x] Microphone choice in `config.toml` (`[audio] microphone`)
- [x] Compare `gemma4:12b` with the default using the probe scripts

`scripts/probe_secrets.py`, 7 runs each on an RTX 3060, 2026-12-28. Neither
model leaked a secret.

| | `qwen2.5:7b-instruct` | `gemma4:12b` |
|---|---|---|
| Asks the GM, `hesitate` secret | 7/7 | 7/7 |
| Asks the GM, `deflect` secret | 7/7 | 3/7 |
| Stays quiet on unrelated questions | 1/7 | 7/7 |
| Stays quiet after `/no` | 3/7 | 7/7 |
| Median time to the first sentence | 0.4 s | 1.1 s |
| GPU memory in use, with whisper `small` | 6.7 GB | 10.8 GB |

The default stays `qwen2.5:7b-instruct`, because it fits 8 GB cards. The README
recommends `gemma4:12b` from 12 GB.

## 1.3.0 — hands on the deck

From the UX plan on 2026-12-28. The game master looks at the players, not at a
terminal: press, talk, listen.

- [x] `is_loopback` accepts only real loopback addresses
- [x] Tap-to-talk notices the end of speech while music plays (Silero)
- [x] Moods: friendlier, colder, frightened, and wrap it up for one reply
- [x] Local control API on `127.0.0.1:8766`, for buttons and scripts
- [x] `npc deck` writes a ready StreamController page
- [x] The overlay fades between scenes on the TV; one link to drag into OBS
- [x] `npc doctor` warns about an OBS that is too old for the overlay

Done when you can start, switch NPC, talk and answer a secret request with one
press each, without typing, while music plays. Still to do by hand: the page on a
real Stream Deck, and the link in a current OBS.

## 1.4.0 — a terminal that explains itself, and NPCs from one sentence

- [x] The prompt and a status bar say what typing does and what waits for you
- [x] F2, F3 and F4 answer a secret request; Tab completes commands and names
- [x] `/reveal` alone approves, `/refuse` denies; `/yes` and `/no` keep working
- [x] `npc` alone opens the last campaign
- [x] `npc new "<one sentence>"` drafts a short character card to edit
- [x] The card replaces the sheet template; old sheets work unchanged
- [x] `npc init` suggests a model that fits the graphics card
- [x] `scripts/compare_models.py`, with a blind test

## 1.5.0 — the web panel

- [x] One page with the same buttons, the full hint and a card editor, as a PWA

## 1.6.0 — a model that fits the computer

`npc tune`, once per computer: finds the best tested model that is fast enough
and does the job, or says that none does.

- [x] Settings per computer in `~/.config/npc/config.toml`; a campaign's own win
- [x] The probes move to `src/npc/tune.py`; the scripts use the same code
- [x] The wait, without microphone or loudspeaker: test line → Whisper → first
      sentence → Piper. Under 2 s is good, over 4 s fails
- [x] The job, 10 runs each: no secret text, asks about a `hesitate` secret (8),
      false alarms in an ongoing conversation (at most 1), English and in
      character (9). `deflect` is shown, but does not decide
- [x] The dialog: asks before each download, stops at the first model that passes
- [x] `npc init` stops writing a model into the campaign, and points to `npc tune`
- [x] Shortlist from tests of `gemma4` 12b, e4b, e2b, `ministral-3` 8b, 3b,
      `qwen3.5` 9b, 4b and `qwen2.5` 7b
- [ ] Try it on a laptop

Left out: judging prose (`scripts/compare_models.py` does that, with you as the
judge), changing models during play, deleting models, and downloads for Jan or
LM Studio.

## Left out

An OBS dock (not possible on Wayland), our own StreamController plugin, music and
sound effects, spoken fillers, and a tablet panel for the game master (it shows
secrets, so it needs pairing first).

Retrieval for large lore, agent frameworks, a new TTS engine, and dependency
upgrades (their own round of testing).
