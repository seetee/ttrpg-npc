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

## 1.6.1 — a voice that doesn't repeat itself

Built on 2026-12-29. The NPC quotes its own "Would say" lines word
for word, and says them again once they have left its memory (`history_limit`,
30 messages, about 15 exchanges).

- [x] Each "Would say" line is used once: when the NPC has said it, it is left out
      of the prompt for the rest of the session. Answers, names and verbal tics may
      still be repeated
- [x] `compare_models.py` asks its questions as one conversation. Before, every
      question stood alone, so no model could know what it had already said
- [x] **Manner** covers speech too: `npc new` suggests one speech habit there, and
      the example character gets one. No new field
- [x] Check: a conversation of about 33 lines on `gemma4:12b` and `gemma4:e4b`. No
      sample line comes back, and a habit in Manner shows up in some replies, not
      all. Measure the wait after a line is left out, since the model must read the
      changed prompt again

Measured on an RTX 3060 with the example character. Few runs, so hints, not proof:

| | `gemma4:e4b` | `gemma4:12b` |
|---|---|---|
| 14 lines, 4 runs | both sample lines once in every run | one echo in one run |
| 33 lines | both lines twice, in both of 2 runs | one echo, 1 run |
| "Says 'mark my words'", described as a habit | 2 to 3 of 14 replies | 2 to 3 of 14 replies |

- Adding "now and then" to a habit made no clear difference.
- "Short, clipped sentences" helped `gemma4:e4b` a little; `gemma4:12b` still
  used about 14 words per sentence.
- Blind tests, 6 questions each: `gemma4:12b` won 4 against two roleplay
  fine-tunes (2 and 0), and 5 against 1 for `gemma4:e4b`. The missing memory was
  somewhat unfair to `gemma4:e4b`. It stays first in the shortlist: it is faster,
  smaller, and asks about `deflect` secrets.

After the fix, 33 lines through the real app:

- No sample line came back on `gemma4:12b` (33 and 24 lines) or `gemma4:e4b`
  (33 lines). The old code repeated one or both in the same test.
- "Mark my words" came in 2 to 4 replies and "lowlander" in 2 to 6.
- Leaving a line out added no measurable wait. With about 5 600 tokens of lore it
  took 8.2 s on `gemma4:12b`, so lore now comes before the sheet: 0.6 s.
- Found on the way, not fixed: from about line 16, every answer starts later
  (`gemma4:12b` 0.4 → 1.8 s, `gemma4:e4b` 0.35 → 0.9 s), with old and new code.
  Trimming the history each turn makes the model read the conversation again.

## 1.6.2 — fast and mindful in long sessions

- [x] A full history is cut to half at once, not by a message every turn
- [x] What is about to be dropped is summarized into the logbook first
- [x] This runs in the pause after a reply, and stops when somebody talks
- [x] The new prompt is read in advance, so the next reply is as fast as the rest

Not built: scoring single messages and dropping the least important. Holes in a
conversation confuse the model, and each one makes it read the rest again. The
summary makes the same choice, but on content instead of whole messages.

Measured with the real app on an RTX 3060, 31 lines on `gemma4:12b`:

- First word after 0.4 s all the way; the old code went to 1.9 s at line 16.
- Names, a gift and a refused promise from lines 1 to 3 were in the summary, and
  the gift and the refusal in the answers, more than 20 lines later. Vess was
  coy about the names.
- Tidying takes about 11 s, or 5 s on `gemma4:e4b`. When a player interrupted
  it, the whole answer came after 2.5 to 3.2 s.

## 1.7.0 — no session lost

From a real accident on 2026-12-30: `/exit` suggested `/quit`, which threw the
conversation away.

- [x] `/exit` works, and `/quit` asks before it drops an unsaved conversation
- [x] The next start offers to rescue a session that never ended properly
- [x] A "no" is remembered; the transcript is never changed or deleted
- [x] Two sessions started within a minute get a transcript each
- [x] The start says who else is here; the overlay always introduces the NPC

The rescue reads its own small file instead of the transcript, which can't tell
which NPC a game master's note was for.

## 1.7.1 — choose who opens

- [x] `first_npc` in `config.toml`; a name that doesn't match warns and starts anyway
- [x] README: back up or move a campaign with `tar`, so no command is needed

## 1.7.2 — a smaller overlay

- [x] Only the name and state until somebody speaks
- [x] No session number: the players know which evening it is

## 1.7.3 — second audit

Everything changed since 1.0.1, before publishing.

- [x] Libraries updated; no known security holes left
- [x] Installs on computers where Python 3.15 is the default
- [x] An empty or failed summary never costs the NPC its memory
- [x] A double-click on Talk never leaves the microphone open

Published on GitHub and PyPI on 2026-12-30.

## Next: try it for real

Nothing is being built. These need the real devices:

- [ ] `npc tune` on the laptop, installed from PyPI; also tests the first downloads
- [ ] `npc deck` with the real Stream Deck
- [ ] The overlay inside OBS, seen from the sofa
- [ ] A whole evening of play

## Left out

An OBS dock (not possible on Wayland), our own StreamController plugin, music and
sound effects, spoken fillers, and a tablet panel for the game master (it shows
secrets, so it needs pairing first).

Retrieval for large lore, agent frameworks, and a new TTS engine.
