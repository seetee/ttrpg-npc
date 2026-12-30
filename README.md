# npc — an offline AI NPC for your game table

[![PyPI](https://img.shields.io/pypi/v/ttrpg-npc)](https://pypi.org/project/ttrpg-npc/)
[![vibe coded](https://img.shields.io/badge/vibe_coded-%E2%9C%A8-ff69b4?style=flat-square)](https://en.wikipedia.org/wiki/Vibe_coding)
[![coded with Claude](https://img.shields.io/badge/coded_with-Claude_Code-CC785C?style=flat-square&logo=anthropic)](https://claude.ai/code)
[![license: AGPL v3](https://img.shields.io/badge/license-AGPL_v3-blue?style=flat-square)](LICENSE)

**Hold a button, talk to an NPC, and it talks back — in character, out loud,
with no cloud in sight.**

![Demo: a spoken exchange with an NPC, including a GM-gated secret reveal](docs/demo.gif)

🔊 *Hear the voice: [docs/samples/vess-greeting.mp3](docs/samples/vess-greeting.mp3)* ·
🖥️ *[The table overlay](docs/overlay.png)* ·
🎲 *Try it now: `uv run npc run examples/rusty-lantern` — see the
[gallery](#example-campaigns)*

`npc` is a terminal program for game masters running tabletop RPGs like
[Numenera](https://numenera.com). You describe an NPC in a markdown file, start
a session, and hand your players a voice: hold the push-to-talk key, speak as a
player (in English **or Swedish**), and the NPC answers in spoken British
English, staying true to its personality, knowledge, and secrets. Between
sessions the NPC keeps a logbook, so it remembers what your party did last time.

Everything runs **locally on your own machine**. After the one-time model
downloads, no internet connection is used — your campaign never leaves the table.

## How it works

```mermaid
flowchart LR
    A["🔘 Hold key<br>(spacebar / USB button)"] --> B["🎤 Record<br>sounddevice"]
    B --> C["📝 Speech-to-text<br>faster-whisper<br>(sv/en auto-detect)"]
    C --> D["🧠 Local LLM<br>Ollama<br>+ character sheet<br>+ logbook"]
    D --> E["🔊 Text-to-speech<br>Piper (Alba, en_GB)"]
```

Two channels, one terminal:

| Input | Meaning |
|---|---|
| **Voice** (hold the push-to-talk key) | Always **in-character player dialogue** — the NPC hears a player speaking to it |
| **Typed text** at the `note to Vess>` prompt | Always an **out-of-character instruction** to the underlying LLM — *"be more hostile"*, *"you just saw them steal your idol"* |

This separation is absolute by design: the LLM can never mistake table chatter
for stage direction, and your players can never "prompt-inject" the NPC by
talking to it.

## Requirements

- Linux (X11 or Wayland — push-to-talk works on both)
- Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/)
- A local LLM server: [Ollama](https://ollama.com) (default) — **or** any app
  serving an OpenAI-compatible API, like [Jan](https://jan.ai),
  [LM Studio](https://lmstudio.ai), llama.cpp's server, or vLLM
- A microphone and speakers
- Optional but recommended: an NVIDIA GPU (a 7B–14B model + GPU whisper make
  responses fast enough for live play; CPU-only works with smaller models)

Disk footprint after setup: roughly 5–6 GB (LLM ≈ 4.5 GB, whisper-small
≈ 0.5 GB, Piper voice ≈ 60 MB).

## Installation

### 1. System packages (Ubuntu/Debian)

```bash
sudo apt install libportaudio2                  # microphone & speaker access for Python
sudo apt install python3-dev build-essential    # to build evdev, the key listener
sudo usermod -aG input $USER                    # lets npc read key press/release events
```

**Log out and back in** after the `usermod` — group changes only apply to new
logins. (Why: terminals never report key *releases*, so hold-to-talk reads the
keyboard device directly via evdev, which requires membership in the `input`
group. No root needed.)

### 2. A local LLM server

**Option A — Ollama** (default, fully terminal-driven):

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:7b-instruct       # the default model (~4.5 GB)
```

**Option B — an LLM app you already run** (Jan, LM Studio, llama.cpp, vLLM, …):
no extra software needed. Enable the app's local API server, load a model, and
point `config.toml` at it — see
[Using Jan, LM Studio, or another LLM app](#using-jan-lm-studio-or-another-llm-app).

### 3. This project

The easiest way is from [PyPI](https://pypi.org/project/ttrpg-npc/) — the
package is `ttrpg-npc`, the installed command is `npc`:

```bash
uv tool install --python 3.14 ttrpg-npc
uv tool install --python 3.14 "ttrpg-npc[cuda]"     # with NVIDIA GPU (adds CUDA libs for whisper)
```

`--python 3.14` matters: `onnxruntime`, which the speech recognition needs, does
not support Python 3.15 yet (checked 2026-12-30). Python 3.11 to 3.14 work.
If you prefer `pipx`, and `python3 --version` says one of those, use
`pipx install ttrpg-npc`.

That puts `npc` on your PATH (`~/.local/bin`); the `uv run` prefix in the
examples below becomes optional.

> **Install fails with `fatal error: Python.h: No such file or directory`?**
> The `evdev` dependency ships no prebuilt wheels, so it compiles a small C
> extension against whichever Python your installer picked — that Python needs
> its dev headers. Either install them (`sudo apt install python3-dev
> build-essential`, step 1 above), or have uv build against a managed Python
> that bundles its own: `uv tool install --managed-python --python 3.14 ttrpg-npc`.

**Or from source**, if you want to hack on it:

```bash
git clone https://github.com/seetee/ttrpg-npc.git
cd ttrpg-npc
uv sync                               # CPU-only
uv sync --extra cuda                  # with NVIDIA GPU
```

After a source install there is no bare `npc` command — the program lives
inside the project's virtualenv, so you invoke it through uv, from the
project directory:

```bash
uv run npc <command> …
```

To get a direct `npc` command from a clone too, install it as an editable uv
tool: `uv tool install --python 3.14 --editable ~/path/to/npc` — it then always runs the
current code in your clone; pulling new commits is enough, no reinstall.

### 4. Check everything

```bash
uv run npc init campaigns/mygame      # scaffold a campaign
uv run npc doctor campaigns/mygame    # verify + download speech models
```

`doctor` checks every link in the chain — Ollama running, model pulled,
whisper cached, Piper voice downloaded, audio devices present, input
permissions — and prints a copy-pasteable fix for anything that fails. Run it
until everything says `PASS`. The whisper model and Piper voice download
automatically on the first run; after that you're fully offline.

`npc doctor --fix` goes one step further and offers to run the safe fixes for
you (pull the Ollama model, download the Piper voice) after a `[y/N]` prompt.
Anything needing sudo stays copy-paste-only.

### 5. A model that fits your computer

```bash
npc tune
```

Run it once per computer. It measures how long your players wait for the first
words, and checks that the model stays in character, speaks English, and asks
you before it tells a secret. It asks before every download, and says so when no
model is good enough.

The choice is saved in `~/.config/npc/config.toml` and applies to every campaign
on that computer, so you can copy a campaign to a laptop without bringing a model
the laptop can't run. The file has the same format as a campaign's `config.toml`,
which wins where both set something.

How well a model *writes* is for you to judge:
`uv run python scripts/compare_models.py <model> <model>` is a blind test.

## Creating your NPC

```bash
npc init campaigns/mygame                       # a campaign folder, with an example NPC
npc new "a grumpy ferryman who has seen something in the river" campaigns/mygame
```

`npc new` drafts a character card that fits your adventure notes, in about ten
seconds. Press Enter to keep it, a number to get a new version of one line, or a
number and your own words. `hear` reads the lines aloud, so you know the voice
before your players do. Nothing leaves your computer.

What an NPC needs, and what it doesn't:

| | |
|---|---|
| **Needed** | A name, and one sentence about who they are |
| **Worth a sentence each** | What they want right now, how they treat strangers, one habit of speech, what players can learn by asking, two or three lines they would say |
| **For you, not the model** | Looks: one sentence to read aloud, shown when you switch to the NPC |
| **In `secrets.md`** | Anything they may only tell when you say so |
| **Leave out** | Statistics, a long backstory, and rules like "never break character": `npc` already sees to that |

In our tests a card of 55 words stayed in character as well as a sheet of 260.
Say things plainly instead of at length. Older, longer sheets work unchanged.

**A voice of their own:** put one or two habits of speech in **Manner**, such as
`says "mark my words"` or `calls strangers "lowlander"`. In our tests they turned
up in roughly one reply in ten. Gestures and accents are no use: the voice only reads the words.
A line under **Would say** is used once per session, so the NPC doesn't keep
quoting itself. Up to three words counts as a catchphrase, and may come back.

A campaign is a folder of plain markdown, so everything can be edited later:

```
campaigns/mygame/
├── character.md    # the first NPC. The first "# heading" is the name;
│                   # <!-- comments --> are for you, the NPC never sees them.
├── characters/     # more NPCs, one file each (npc new puts them here)
├── adventure.md    # your campaign background, from the GM's point of view
├── secrets.md      # GM-gated clues: the NPC asks YOU before revealing these
├── lore/           # reference docs (.txt/.md/.pdf) the NPC knows deeply
├── logbook.md      # session summaries — written by the LLM, editable by you
├── config.toml     # models, voice, hotkey (all optional, defaults included)
└── sessions/       # raw per-session transcripts, appended turn by turn
```

### Gated secrets: the NPC checks with you first

Whatever is on the character card, a persistent table can pry loose. Clues in `secrets.md` are
*locked*: the NPC is shown only a one-line hint per secret, never the content,
so it **cannot** leak details it has never been given — no matter how hard the
players push.

When the conversation touches a locked topic, the NPC stalls in character
("Hm. Give me a moment…") and your terminal asks:

```
⚑ Vess asks to reveal (teleporter-key) — the location of a working teleporter key
   player: "What's hidden under the altar?"
   → F2 reveal · F3 not now · F4 refuse   (or /reveal, /later, /refuse; add a note to steer)
```

Take your time — call for a die roll, check your notes; the request stays
pending while play continues. Then press a key, or steer the answer with a note:
`/reveal but only vaguely, she's still frightened` or `/refuse she lies and
blames the raiders`. When you reveal, the secret's full text is handed to the NPC
and it shares the clue in its own words; when you refuse, the topic stays locked
for the rest of the session; `/later` just dismisses the request (for a misfire, or "not
yet") so it can come up again. `/secrets` lists each secret's status, and
`/reveal <id>` unlocks one proactively (the NPC brings it up at the next
natural moment).
Reveals are written back into `secrets.md`, so they persist across sessions.

Each secret has a `mode`: `hesitate` (default — the NPC pauses audibly, which
players *will* notice) or `deflect` (it brushes the question off as if it knew
nothing, and can "change its mind" if you approve). Write each secret's
one-line `hint:` in the words players are likely to use — the hint is the only
thing the NPC can match a question against, since it never sees the secret
itself. The scaffolded `secrets.md` documents the format; multi-NPC campaigns
use one file per character in `secrets/<name>.md`. Nothing about a secret —
not even its id — is ever sent to the table overlay.

### Encyclopedic knowledge (lore files)

Give an NPC deep, reliable knowledge of a topic by dropping reference
documents into `lore/` — `.txt`, `.md`, or `.pdf`. The contents are injected
into the NPC's prompt as established fact: it relies on them when answering
and admits ignorance in character when they don't cover something. Files at
the root of `lore/` belong to the campaign's `character.md` NPC; in multi-NPC
campaigns each character reads `lore/<name>/` — knowledge is as strictly
per-NPC as memory is.

Mind the context window: documents share the prompt with everything else, so
attaching more than a page or two means raising `num_ctx` under `[llm]` in
`config.toml` (e.g. `num_ctx = 16384` — roughly 8–10k words of lore on a
12 GB GPU with a 7B model). Don't guess: `npc doctor` measures your actual
prompt and prints the value to set, and the session warns you once if the
prompt outgrows the window. PDFs are extracted as text — fine for prose,
unreliable for two-column rulebooks and tables; doctor flags PDFs that
extract suspiciously little (scanned pages), and converting to `.txt` is
always the safer choice.

### Multiple NPCs

Drop more character sheets into a `characters/` directory — each `.md` file
is an NPC, named by its first `# heading` — and switch at the table with
`/npc <name>` (`/npc` alone lists everyone). Each NPC keeps **separate
memory**: their own conversation, their own standing GM notes, and their own
logbook (`logbooks/<file>.md`), so a secret told to one NPC never reaches
another — not even across sessions. Give each their own voice in
`config.toml`:

```toml
[tts.voices]
korval = "en_GB-northern_english_male-medium"   # characters/korval.md
```

`npc doctor --fix` offers to download any mapped voice that's missing. The
original `character.md` keeps working unchanged alongside (or instead of)
`characters/`.

The session opens with the first NPC by file name. To choose another one, add
this to `config.toml`, above the first `[section]`:

```toml
first_npc = "korval"   # characters/korval.md
```

### Back up or move a campaign

A campaign is one folder with everything in it, your secrets and transcripts too.
Pack it into a file:

```bash
tar -czf ~/mygame.tar.gz -C campaigns mygame
```

On another computer, in the folder where you run `npc`:

```bash
mkdir -p campaigns
tar -xzf ~/mygame.tar.gz -C campaigns
```

`config.toml` comes along, so check `model` and `microphone` there: the other
computer may need its own. Models and voices are not in the folder;
`npc doctor --fix` offers to download them.

### Example campaigns

Two complete campaigns ship in [`examples/`](examples/) — play them as-is, or
copy one as a starting point:

- **[The Rusty Lantern](examples/rusty-lantern/)** — a classic-fantasy inn.
  Mera Vex knows everyone on the Saltmarsh road, waters the ale of the rude,
  and holds two gated secrets about the old innkeeper's death.
  `uv run npc run examples/rusty-lantern`
- **[The Glass Monolith](examples/glass-monolith/)** — a far-future
  multi-NPC campaign: the wary priest Vess (with lore and secrets) and Tokk
  the scavenger, showing `/npc` switching and per-character voices.
  `uv run npc run examples/glass-monolith`

## Playing a session

```bash
uv run npc run campaigns/mygame
uv run npc                          # the next time: opens the last campaign
```

The bar at the bottom shows who you are talking to, what they are doing, and
whether a decision waits for you. Tab completes commands, names and secret ids.

| At the prompt | Effect |
|---|---|
| **hold spacebar**, speak, release | player speaks to the NPC; it answers out loud |
| press while the NPC is talking | interrupts the reply and starts recording (walkie-talkie style) |
| type anything | out-of-character instruction to the LLM |
| `/say Have you seen the raiders?` | typed in-character player line (no mic needed) |
| `/npc korval` | switch which NPC you're talking to (`/npc` lists them) |
| `/mood colder` | `friendlier`, `colder` or `frightened` until you change it (the same again: back to normal); `/mood wrap-up` ends the conversation with the next reply |
| **F2** / **F3** / **F4** | reveal, not now or refuse, while the NPC asks about a secret |
| `/reveal only the rough direction` / `/refuse` | the same with a note (`/yes` and `/no` work too) |
| `/later` | dismiss a reveal request without deciding (it can come up again) |
| `/secrets` | list the active NPC's gated secrets and their status |
| `/reveal teleporter-key` | unlock a secret without waiting to be asked |
| `/save` | write the session summary to the logbook now |
| `/reload` | re-read `character.md`, `adventure.md`, `config.toml` |
| `/status` | current state, model, session number |
| `/end` | summarize the session into the logbook and exit |
| `/quit`, `/exit` | exit; asks about saving if something isn't in the logbook |
| Ctrl-C / Ctrl-D | exit, after asking whether to save the summary |

Ending with `/end` is what gives the NPC memory: the LLM distills the session's
transcript into a dated logbook entry (location, the NPC's attitude, highlights,
open threads), and the most recent entries are fed back to it next session. The
logbook also auto-checkpoints every 20 player turns.

**If the window closes, the program crashes or the battery dies,** nothing is
lost. The next start finds the session and asks whether to add it to the logbook.
Answer no, and it won't ask about that session again; the transcript stays in
`sessions/` either way.

**During a long session** the NPC remembers the latest 10 to 20 exchanges word
for word. Older ones are condensed into the logbook before they are dropped:
names, gifts, promises and open threads stay, small talk goes. This happens in
the pauses, and stops at once when somebody talks. `history_limit` sets how much
is kept word for word.

Names are the hard part of speech recognition, so whisper is told which ones to
expect: your NPCs, and the people and places in the character sheet, adventure
notes and lore. Write a name there and it will be heard. Names that are only in
`secrets.md` are left out on purpose.

More than one microphone, or eyes on the players instead of the terminal? Both
are in `config.toml`:

```toml
[audio]
microphone = "UMC404HD"   # part of the name; npc doctor lists them if it's wrong
cues = true               # short tones: listening, heard you, try again
```

Prefer tapping to holding? Set `mode = "tap"` under `[hotkey]` in
`config.toml`: tap once to start talking and a pause (1.2 s without speech by
default, tunable via `[stt] vad_silence_seconds`) sends the recording; a
second tap sends it immediately. Music in the room is fine. Songs with vocals
count as speech, so tap again to send.

Two optional flags on `npc run`:

- `--timings` prints per-stage latency after each reply
  (`[turn 4.9s: stt 0.8s | llm 2.1s (first token 0.31s) | speak 3.2s]`);
  `/status` always shows the last/average turn time.
- `--overlay` (or `[overlay] enabled = true` in `config.toml`) serves a live
  table display at `http://127.0.0.1:8765` — put it on the TV
  [through OBS](#stream-deck-and-obs) or open it in a browser on the same machine (e.g. a second monitor facing
  the players). It shows the NPC's name, a state light, the last player line,
  and the reply streaming in as it's spoken. It also works with screen
  readers and reduced motion — see [ACCESSIBILITY.md](ACCESSIBILITY.md).

### Stream Deck and OBS

While `npc run` is running, open <http://127.0.0.1:8766/setup>. The page there
walks you through both, once:

- **OBS:** drag one link into the OBS window, and the overlay is a source with
  the right name and size. The plate fades away after 8 quiet seconds, so your
  battle map is free between scenes. Needs OBS 31 or later (`npc doctor` checks).
- **Stream Deck:** `npc deck` adds a ready page for 15 keys to
  [StreamController](https://github.com/StreamController/StreamController). It
  needs the Requests plugin from StreamController's store.

| | | | | |
|---|---|---|---|---|
| Friendlier | Colder | Frightened | Wrap up | Next NPC |
| Reveal | Not now | Refuse | *free* | *free* |
| **Talk** | Stop | *free* | *free* | *free* |

Press Talk, speak, and fall silent. The key shows who you are talking to and
whether the NPC listens, thinks or speaks. Reveal, Not now and Refuse stay blank
until a secret is waiting for your decision. Stop silences the NPC, or drops a
recording you started by mistake.

Moods work best with `gemma4:12b` and `gemma4:e4b`. `qwen2.5:7b-instruct` manages friendlier and
colder, but is rarely frightened.

### The panel

No Stream Deck, or do you want to read the whole hint before you decide? Open
<http://127.0.0.1:8766>: the same buttons in a browser window, with the last
exchange and the active NPC's card, which you can edit during play. Chromium can
install it as an app. It works on this computer only, because it shows secrets.

Scripts can use the same buttons. Only programs on this computer can reach them:

```bash
curl http://127.0.0.1:8766/api/state
curl http://127.0.0.1:8766/api/press -d '{"button": "talk"}'
```

### Overlay on a tablet (LAN)

By default the overlay listens on this machine only. To put it on a tablet or
phone on the table's Wi-Fi, opt in explicitly in `config.toml`:

```toml
[overlay]
enabled = true
listen = "0.0.0.0"     # or your machine's LAN IP
```

`npc run` then prints the exact URL to type on the tablet, plus a warning.
Know what you're opening: the stream is **unauthenticated and unencrypted**,
so anyone on that network can watch it. In LAN mode only play events are
broadcast — the player's line, the NPC's reply, state changes. GM notes,
`/status`, errors, and everything about secrets (even their existence) never
leave the machine, on any setting.

> **Tell your table:** everything said to the NPC is transcribed and stored
> locally in `sessions/`, and summarized into the logbook. It never leaves the
> machine — but recording people's words is still something your players should
> know about and be okay with.

## Choosing and changing models

`config.toml` is scaffolded with every setting present as a comment showing
its default:

```toml
[llm]
# backend = "ollama"                # or "openai" for Jan, LM Studio, llama.cpp, …
# model = "qwen2.5:7b-instruct"     # Ollama tag, or the model name your app lists
# host = "http://localhost:11434"
[stt]
# model = "small"                   # whisper size: tiny/base/small/medium/large-v3/turbo
#                                   # or a faster-whisper (CTranslate2) HF repo id, e.g.
#                                   # "KBLab/kb-whisper-small": much better
#                                   # on Swedish speech, likely weaker on English
# language = "auto"                 # auto-detects Swedish and English
[tts]
# voice = "en_GB-alba-medium"       # Piper voice (Alba, British English)
```

Uncomment and edit to change. **The LLM model can be swapped mid-session**:
edit `config.toml`, type `/reload`, and the next reply comes from the new model
(handy if an NPC turns out to need more brainpower — or less). Whisper and
Piper models are loaded into memory at startup, so changing those takes effect
on the next `npc run`; `/reload` will tell you when a restart is needed.

The LLM is loaded when the session starts and stays in memory for an hour after
the last line, so a long scene without the NPC costs no waiting. Reasoning
models (`gemma4`, `qwen3.5`, …) answer directly; set `think = true` under
`[llm]` to let them think first, at the price of seconds of silence.

`npc tune` picks a model for you. These are the ones it knows, best first, tested
on 2026-12-28 on an RTX 3060:

| Model | Graphics memory in use | First words after | Asks about `hesitate` / `deflect` secrets |
|---|---|---|---|
| `gemma4:e4b` | 6.5 GB | 0.8 s | 20 of 20 / 20 of 20 |
| `gemma4:12b` | 10.8 GB | 1.2 s | 10 of 10 / 3 of 10 |
| `ministral-3:8b` | 8.1 GB | 0.8 s | 19 of 20 / 20 of 20 |
| `qwen2.5:7b-instruct` (default) | 6.5 GB | 0.6 s | 10 of 10 / 10 of 10 |
| `gemma4:e2b` | 4.9 GB | 0.7 s | 5 of 10 / 7 of 10: not for gated secrets |

The memory includes whisper `small` and a desktop. None of them told a secret,
and all stayed in character. `qwen2.5:7b-instruct` often asks about secrets
without reason on the first line of a conversation, but not later. When a model
doesn't ask, `/reveal <id>` still unlocks the secret.

Without a graphics card, whisper `small` is usually the slowest part; `npc tune`
offers the smaller `base`, which hears names and Swedish less well.

### Using Jan, LM Studio, or another LLM app

If a machine already runs an LLM app, `npc` can use it instead of Ollama —
anything that serves the standard OpenAI-compatible API works. In the app,
enable its local API server and note the model name it exposes, then:

```toml
[llm]
backend = "openai"                     # aliases: jan, lmstudio, llamacpp, vllm
host = "http://localhost:1337"         # Jan's default; LM Studio uses :1234
model = "qwen2.5-7b-instruct"          # exactly as the app lists it
```

(`/v1` is appended automatically if you leave it off.) `npc doctor` will show
which models the server actually offers if the configured name doesn't match.
The mid-session `/reload` model swap works the same as with Ollama.

If the server wants an API key, set `api_key` under `[llm]` — or better,
`export NPC_LLM_API_KEY=…`, which overrides the file so the key never sits in
`config.toml` in plaintext.

## Languages

Players can speak **Swedish or English** — whisper auto-detects the language
per utterance. The NPC always *answers* in English with the Alba voice; this is
enforced in its instructions, so a Swedish question gets an English answer.
Pin `stt.language = "sv"` in `config.toml` if auto-detection ever guesses wrong.

## Using a hardware button

Any USB device that emits key events works — a foot pedal, a macro pad, a
Shuttle controller. Find it and pin it:

```bash
ls /dev/input/by-id/
```

```toml
[hotkey]
key = "KEY_F13"                                  # whatever your button sends
device = "/dev/input/by-id/usb-...-event-kbd"    # pin this exact device
grab = true                                      # exclusive: presses never leak to the terminal
```

Only enable `grab` for a *dedicated* button — grabbing your actual keyboard
would swallow all your typing. Without a dedicated button, if holding spacebar
leaves stray spaces annoying you, switch `key` to `KEY_RIGHTCTRL` or `KEY_F12`.

## Development

```bash
uv sync --group dev
uv run pytest                  # unit tests — no audio hardware or Ollama needed
uv run pytest -m integration   # real whisper/piper/ollama smoke tests (auto-skip)
uv run ruff check .

uv run npc say campaigns/mygame "test"            # debug: TTS only
uv run npc transcribe campaigns/mygame clip.wav   # debug: STT only
```

The full design — pipeline, threads, the event bus, and the five guarantees
(offline, per-NPC isolation, unleakable secrets, English lock, crash-safe
writes) — is written up in [ARCHITECTURE.md](ARCHITECTURE.md). Every stage
sits behind a Protocol, so the whole loop is tested with fakes: no GPU,
microphone, or LLM server needed for the test suite. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the workflow (including the prompt
probe scripts) and [CHANGELOG.md](CHANGELOG.md) for release history.

## License

[AGPL-3.0-or-later](LICENSE). Piper is GPL-3.0; whisper, Ollama and the models
carry their own licenses.
