# Accessibility

`npc` should work for everyone at the table: the game master at the keyboard
and the players around it, whether they speak, type, listen or read.

## Target

We aim for [WCAG 2.2](https://www.w3.org/TR/WCAG22/) level AA for the overlay
page, and for the same principles in the terminal. This is a goal, not a claim
of conformance. No full audit has been made.

## What works today

- **Without holding a key:** `mode = "tap"` under `[hotkey]` records from one
  tap and stops when you stop talking, also with music on. Any USB button or
  foot pedal can be the key, and a Stream Deck needs one press per action.
- **Without speaking:** `/say <text>` is a typed player line. It gets the same
  answer as a spoken one and is shown on the overlay.
- **Without hearing:** the overlay shows the player's line and the reply as
  text, live. The terminal prints both.
- **Without seeing the overlay:** each finished line is announced once to
  screen readers, and so are "Listening", "Thinking" and who the players are
  talking to.
- **Without watching the terminal:** `cues = true` under `[audio]` plays short
  tones for listening, heard you and try again.
- **Without remembering commands:** the terminal says what typing does, shows the
  keys that work right now, and completes the rest with Tab.
- **Without a Stream Deck:** the panel has the same buttons, for keyboard and touch.
  A waiting secret is announced, and nothing on the page moves when it comes.
- **Without colour:** every state has a word, and every terminal message is
  plain text.
- **With reduced motion:** the overlay's animations stop when the system asks
  for less motion.
- **Without reading against the clock:** only the TV view (`/?tv`) fades, 8 seconds
  after the last word. The same page in a browser or on a tablet keeps the text.

## Supported environments

| Part | Supported | Checked |
|---|---|---|
| Terminal | Linux, X11 and Wayland | Keyboard only |
| Overlay | OBS 31 or later, current Firefox, Chromium and Safari | Firefox, with reduced motion on (2026-12-28) |
| Panel | Current Firefox, Chromium and Safari | Firefox, down to 320 pixels wide (2026-12-28) |
| Screen readers | Orca with Firefox is the goal | Announcements checked in the page, **not yet with a screen reader** |

## Known limitations

- The overlay and the panel have not been tested with a real screen reader.
- The overlay's text size follows the window, not the browser's font setting.
  Browser zoom works.
- The NPC always speaks and writes English.
- The terminal prints a reply when it has been spoken, not while it is spoken.
  The overlay shows it as it comes.
- The Stream Deck page has no icons, only short text on small keys. It has not
  been tested on a real device yet.

## Report a barrier

[Open an issue](https://github.com/seetee/ttrpg-npc/issues/new) and tell us what
you tried to do and what stopped you. You never need to explain a disability or
send screenshots or recordings.

Barriers that stop someone from taking part come before new features. The issue
stays open until the fix is released or a workaround is listed here.

## For contributors, humans and coding agents alike

Check this before every pull request that touches what people see, hear or press:

- Everything works from the keyboard, and no action needs a held key or a voice.
- Nothing is told by colour, sound or symbol alone.
- Text on the overlay has a contrast of at least 4.5:1, on light scenes too.
- New animations stop under `prefers-reduced-motion`. Check the computed style:
  nested CSS rules are more specific than they look.
- Changing text is announced once, in plain words, not for every chunk.
- Error messages say what went wrong and what to do.

The maintainer, [seetee](https://github.com/seetee), keeps this file true. It is
updated in the same commit as any change that affects it.
