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

## Left out

Retrieval for large lore, agent frameworks, a new TTS engine, and dependency
upgrades (their own round of testing).
