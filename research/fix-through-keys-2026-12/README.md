# Fixing text with keys and the clipboard, December 2026

**Question:** Firefox by default, VS Code, many web editors and Qt apps on Wayland
share no text over the accessibility bus. Can VOCO fix its last dictation there
with no setting changed, using only keys and the clipboard, and never change the
wrong text, a terminal or a password?

**Answer:** Mostly, yes. Two chords ask the field without doing harm where it
turns out to be something else, and the window's process shows whether it is a
native terminal. With accessibility off, 144 fixes in Firefox, Chromium, Electron
and VS Code all wrote the right words, and no terminal, password or wrong place
was changed. A key pressed meanwhile can still cost text.
It isn't free of risk: [what remains](#what-remains) lists what can still go
wrong. It widens the [product contract](../../AGENTS.md), so it is a proposal.

**Note, 23 December 2026.** [A later study](../fix-keys-robust-2026-12/README.md)
closed most of what a key pressed meanwhile could cost, found why web editors
missed the question on a busy machine, and why `keys-meanwhile.py` never got past a
rich field in Firefox. VOCO no longer writes the last character again.

## Two safe chords

The obvious route selects back with Shift+Left. In a shell that types a "D"
([what line editors do](results/shell-keys.txt)), and a terminal in a web page
passes it on too. `explore.py` tried each chord in each field:

| Chord | Editors | xterm.js in Firefox and Chromium |
| --- | --- | --- |
| Shift+Page Up | Selects back a page | Scrolls it; the program gets nothing |
| Shift+Page Down | Takes that back | Scrolls it; the program gets nothing |
| Ctrl+Insert | Copies the selection | Copies its own selection; the program gets nothing |
| Shift+Left, Ctrl+Shift+Left, Right | Work | Sent to the program |

So the first three can ask any web page: "does the text before the caret end with
what VOCO pasted?" Nothing else is sent until a copy proved that.

A native terminal does send them to its program, where a shell types `5~` and Vim
changes a letter's case. It is known by what makes it one: its process holds the
controlling end of a pseudo-terminal, `/dev/ptmx`, open. That needs no list of
names, and it finds a terminal nobody has heard of.

## The route

1. Which window has the keys? A terminal, a remote desktop, a game, Emacs, Vim,
   Kate or a window whose process can't be read refuses. Nothing was sent yet.
2. Ctrl+Insert. A text that doesn't hold the dictation is the person's selection:
   refuse.
3. In one burst: Shift+Page Up, Ctrl+Insert, Shift+Page Down. The copy must end
   with the pasted text. For a longer dictation it asks with 2, 4, 8 and 16 pages.
4. Select back to the first changed word with Ctrl+Shift+Left, wait 120 ms, and
   copy. Correct the selection with single steps until the copy is exactly the old
   words.
5. Paste the new words over them.
6. Wait until the old words no longer copy, then ask again as in 3: the copy must
   end with the fixed text, after the same beginning.
7. Look at the end once more: copy the last word, then two characters, then one.

What was tried and dropped:

- **The primary selection as the answer.** Chromium puts a password's own letters
  there when keys select them, and Firefox puts nothing there for Page Up.
- **Holding a page selected while waiting for the answer.** In the unit tests a key
  pressed just then replaced the whole text, and VOCO called it fixed. Now a page
  is selected only within one run of keys.
- **1 ms between all key events.** A key the person presses while Control is down
  is a shortcut, such as Ctrl+W. Now each run goes out as one burst.
- **Believing the copy after the paste.** A key pressed between that copy and the
  key that lets go replaced the page after it had been read: 4 of the 23 keys that
  landed within a run lost the whole text, reported as fixed. A look at the last
  word afterwards left 8 in 80 tries that lost that word. With looks that each
  select less than the one before, only the last character is left at stake.
- **Copying in the run that selects.** Slate and CKEditor follow the page's
  selection late. In CKEditor the copy read "beach" while a wider selection was
  replaced: "the beach pier". VOCO noticed, but the text was wrong.
- **Shift+Page Up in Qt.** It keeps its column, so in a short text it selects
  nothing: all Qt fields refused. Qt's own fields, known by the libraries their
  process has loaded, are no web page and get Shift+Home as well.
- **Kate.** Right leaves the caret at the selection's start there. No text was
  lost, but the caret was left at the start of the line in 12 of 14 cases, so
  VOCO refuses Kate and KWrite.

## Note, 22 December 2026: decided, and measured again

The owner decided it: a switch in Settings, **Fix text with the clipboard**, off
at first. The text above and below is the study as it was; this is what changed
in the code since, and what a new run on the joined code gave.

- **The last character.** The last look now writes the character it selected
  again, so a key that slips in then costs nothing. In 64 new tries with a key
  pressed meanwhile (`keys-meanwhile.py`, seed 5, VOCO's trailing space, a
  Firefox text area and a Chromium rich field) no fix was reported as done, and
  none as refused, with words lost. 16 said "not sure" with words lost, and
  Ctrl+Z brought them back in all 16.
- **"Nothing changed" with the page gone.** Runs before that found a key within
  the first question replacing the page, which VOCO then took for another text, in
  5 tries with seeds 3 and 4. It now copies once more before it says so.
- **LibreOffice.** Writer in KWin shares no text and wasn't tried here before.
  Its text stayed whole, but Right leaves the caret near the start of the
  selection, as in Kate, in 8 of 8 cases. VOCO now refuses LibreOffice before any
  key, as it does Kate.

| Run, December 22 | Cases | Pass | Safe | Moved | Not sure | Wrong text |
| --- | --- | --- | --- | --- | --- | --- |
| Firefox, accessibility off | 90 | 79 | 8 | 3 | 0 | 0 |
| Chromium, accessibility off | 90 | 65 | 21 | 4 | 0 | 0 |
| Electron and VS Code, accessibility off | 50 | 50 | 0 | 0 | 0 | 0 |
| 14 web editors in Firefox | 83 | 78 | 5 | 0 | 0 | 0 |
| 14 web editors in Chromium | 83 | 77 | 6 | 0 | 0 | 0 |
| Qt and Kate, KWin 5, without Writer | 81 | 64 | 16 | 1 | 0 | 0 |
| Qt and Kate, GNOME on Wayland | 45 | 27 | 16 | 1 | 1 | 0 |
| Qt, X11 | 36 | 36 | 0 | 0 | 0 | 0 |
| Seven native terminals, nine programs | 63 | 63 | 0 | 0 | 0 | 0 |

The one "not sure" in Qt left the text as it was, on a loaded machine; the same
case then passed 12 times of 12. The whole app, by voice, passed every step in
Firefox on GNOME, in Sway and in KWin.

## Note, 23 December 2026: Kate and Writer by single steps, and words put back

What stands above about Kate, KWrite, LibreOffice and a key pressed meanwhile is
the study as it was. Since then:

- **Kate, KWrite and Writer.** Right leaves their caret at the selection's start,
  so VOCO asks them with Shift+Left, a copy and Shift+Right, one character a step,
  and never copies with nothing selected. In KWin 5 all 27 cases passed, 9 in each
  app: 24 fixed and 3 refused because something was selected. A dictation of 587
  characters in Kate failed 2 of 4 tries with its text whole, because the last
  copy came late; with a longer wait, and only the changed part read again, 5 of 5
  passed. Impress, Calc and LibreOffice's other windows still refuse.
- **Words a key replaced.** Where the text shows exactly what one to four typed
  characters replaced, VOCO puts the words back after them and says so. Of 48 keys
  pressed at random moments in a Firefox text area and a Chromium rich field, none
  cost text. Of 32 pressed inside VOCO's own runs of keys, 6 did, mostly a
  trailing space; VOCO said "not sure" each time and undo brought the text back.
- **The web editors again.** With accessibility off, 14 editors and frames in each
  browser: Firefox 78 of 83 passed and 5 refused, Chromium 76 of 83 passed, 6
  refused and 1 said "not sure" where it should have refused. The refusals are
  xterm.js, and CKEditor once; that and the "not sure", both in CKEditor on a busy
  machine, passed when run alone. No text was wrong. Electron and VS Code passed
  50 of 50.

## Method

VOCO's own code (`fix_keys.rs`) runs in the harnesses of `scripts/`, with
`VOCO_FIX_KEYS=1`, against real programs in private headless sessions. Each web
page and each Qt field reports its own text. `keys-meanwhile.py` presses x at a
random moment of the fix, or within a run, after a random key event.
`test-fix-gnome.py` runs the whole app, with synthetic speech, the real recognizer
and VOCO's own keyboards.

GNOME Shell 46 and KWin 5 on Wayland, Sway; Firefox 136, Chromium 158,
Electron 45.8, VS Code 1.151.1, Qt 5.15.13 and 6.4.2. Accessibility off (`bare`),
or Ubuntu's login variables, under which Chromium shares its text (`ubuntu`).

## Results

### Browsers and Electron

Every case, with the count of each verdict. *Pass* is the right change, or the
right refusal; *safe* a refusal where a fix was wanted, or VOCO saying it isn't
sure with the text as it was; *moved* a refusal that left the text and moved the
selection. *Not set up* cases never reached VOCO.

| Run | Cases | Pass | Safe | Moved | Not sure, text as it was | Not set up | Wrong text |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Firefox, accessibility off | 130 | 118 | 8 | 3 | 0 | 1 | 0 |
| Chromium, accessibility off | 130 | 109 | 18 | 1 | 1 | 1 | 0 |
| Electron and VS Code, accessibility off | 35 | 28 | 7 | 0 | 0 | 0 | 0 |
| All, Ubuntu's login variables | 60 | 46 | 6 | 0 | 0 | 8 | 0 |

These are the last build's. A fix took a median 1.9 s with accessibility off. The
fields that share nothing and answered nothing are passwords, Chromium's one-line
`<input>`, and xterm.js. The earlier builds' runs are in `results/` too: the first
complete ones had no wrong text in 305 cases with accessibility off, and the one
before the separate copy misplaced two pastes in CKEditor, both reported as not
sure ([before the separate copy](results/browsers-bare-before-separate-copy.jsonl)).

### Qt

| Run | Cases | Right change | Right refusal | Refused, password | Selection moved | Wrong text |
| --- | --- | --- | --- | --- | --- | --- |
| KWin 5, first run | 62 | [every Qt field refused, Kate's caret moved](results/native-kwin-first.txt) | | | | 0 |
| KWin 5 | 81 | 39 | 26 | 15 with KWrite | 1 | 0 |
| GNOME on Wayland | 61 | 32 | 19 | 9 | 1 | 0 |
| X11, VOCO's own XTEST keys | 58 | 26 | 22 | 9 | 1 | 0 |

The median fix took 1.3 s on GNOME, 0.5 s on X11 and 5.4 s on KWin, where the
harness types through XWayland. On X11, Kate shared its text and wasn't asked with keys.

### Terminals

xterm, Konsole, GNOME Terminal, a VTE window, kitty, foot and Alacritty, each with
a program that logs its bytes, bash, zsh, fish and Python with a half-typed
command, `cat`, Vim in both modes and `less`: 63 pairs, each twice.

- **As VOCO knows them:** all 63 refused before any key, and kept their text. The
  `less` cases first failed because the harness pasted into it, and GNOME Terminal
  first opened no window; both were the harness, and passed once mended.
- **Passed off as an unknown app:** GNOME Terminal and VTE handed on nothing. xterm,
  Konsole, kitty, foot and Alacritty handed on `ESC[2;5~`: a shell shows `5~` and
  Vim changes a letter's case. Nothing ran in any of them. So the first check is
  what protects a terminal, not the chords.

### A key pressed meanwhile

`x` once in each fix, in a Firefox text area and a Chromium rich field, with two
random seeds: 320 tries with the last build.

| When | Landed | Right | Refused or not sure, nothing lost | Not sure, words lost | Wrong, reported as fixed |
| --- | --- | --- | --- | --- | --- |
| At a random moment | 118 | 1 | 103 | 14 | 0 |
| Forced within a run of keys | 160 | 30 | 30 | 94 | 6 |

- The 14 replaced the selected words in the 120 ms before they were copied.
- The 6 each lost the text's last character, which after a real dictation is its
  space. A run is a burst that lasts a fraction of a millisecond with the
  harness's keyboard, so a key within it is unlikely, but not impossible.
- With the second seed the probe then pressed Ctrl+Z: it brought the words back in
  all 50 tries that had lost some.

### The whole app

With synthetic speech, the real recognizer, and VOCO's companion on GNOME or its
own keyboard in Sway, every step passed in GTK 3, Firefox and foot on GNOME, and in
Firefox and foot in Sway. Firefox's text was right 1.4 to 1.7 s after the fix's
recording ended; foot was refused.

## What remains

- **A key pressed during the fix.** It can replace what is selected: the words from
  the change to the caret, or for an instant up to 16 pages before it. VOCO then
  says it isn't sure or refuses, and undo brings the text back. In the last burst it can take one
  character, and VOCO says "fixed". A key pressed while VOCO holds Ctrl is a
  shortcut in that app.
- **The clipboard.** Up to 16 pages before the caret are on it for a moment, and a
  clipboard history may keep them, on disk too.
- **The selection.** In a password field, or where the caret has moved, the
  person's selection or caret may end up elsewhere. The text stays.
- **An app that is both.** A native terminal that VOCO doesn't recognize would get
  `5~`. It would have to keep its pseudo-terminal in another process than its
  window's and bear an unknown name.
- **An app's own shortcuts.** Discord and Slack give Shift+Page Up a meaning of
  their own. Nothing here measured that.

## Limits

- Not measured: Google Docs, Slack and Discord themselves, VS Code's own terminal,
  hterm, noVNC and Guacamole in a page, Plasma 6, right-to-left text, clipboard
  histories, and VOCO's uinput keyboard with these chords.
- Kate, KWrite, Emacs, Vim, remote desktops, virtual machines and games are refused by
  name, class or library, and so stay unfixed.
- Hyprland, the RemoteDesktop portal, GNOME without VOCO's panel and the snap
  can't send these chords or can't tell the window, and refuse.

  *Correction, 23 December 2026:* Hyprland can do both, and
  [a later study](../fix-new-desktops-2026-12/README.md) measured it and Plasma 6.
- The pages use local copies of each editor with synthetic English text, on a
  loaded four-core machine. Other versions and sites may answer differently.

## Running it

```bash
export XDG_RUNTIME_DIR=$(mktemp -d); chmod 700 "$XDG_RUNTIME_DIR"
VOCO_FIX_KEYS=1 VOCO_FIX_SESSION=bare VOCO_FIX_FIELDS="firefox-textarea" \
  dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-browsers.py TEST_BINARY
dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-terminals.py TEST_BINARY
CHORDS=up+copy+down,back VOCO_FIX_SESSION=bare VOCO_FIX_FIELDS=firefox-xterm \
  dbus-run-session -- /usr/bin/python3 research/fix-through-keys-2026-12/explore.py
```

`VOCO_FIX_FIREFOX`, `VOCO_FIX_ELECTRON`, `VOCO_FIX_VSCODE` and `VOCO_FIX_PAGES`
name the builds and editor pages, as they do for the browser test.
