# Fixing text with keys and the clipboard, December 2026

**Question:** Firefox by default, VS Code, many web editors and Qt apps on Wayland
share no text over the accessibility bus. Can VOCO fix its last dictation there
with no setting changed, using only keys and the clipboard, and never change the
wrong text, a terminal or a password?

**Answer:** Mostly, yes. Two chords ask the field without doing harm where it
turns out to be something else, and the window's process says for certain whether
it is a native terminal. ANSWERNUMBERS
It isn't free of risk: [what remains](#what-remains) lists what can still go
wrong. It widens the [product contract](../../AGENTS.md), so it is a proposal.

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
3. In one run: Shift+Page Up, Ctrl+Insert, Shift+Page Down. The copy must end with
   the pasted text. For a longer dictation it asks with 2, 4, 8 and 16 pages.
4. Select back to the first changed word with Ctrl+Shift+Left, and correct the
   selection with single steps until the copy is exactly the old words.
5. Paste the new words over them.
6. Wait until the old words no longer copy, then ask again as in 3: the copy must
   end with the fixed text, after the same beginning.

What was tried and dropped:

- **The primary selection as the answer.** Chromium puts a password's own letters
  there when keys select them, and Firefox puts nothing there for Page Up.
- **Holding a page selected while waiting for the answer.** In the unit tests a key
  pressed just then replaced the whole text, and VOCO called it fixed. Now a page
  is selected only within one run of keys.
- **1 ms between all key events.** A key the person presses while Control is down
  is a shortcut, such as Ctrl+W. Now each chord goes out whole.
- **Shift+Page Up in Qt.** It keeps its column, so in a short text it selects
  nothing: all Qt fields refused. Qt's own fields, known by the libraries their
  process has loaded, are no web page and get Shift+Home as well.
- **Kate.** Right leaves the caret at the selection's start there. No text was
  lost, but the caret was left at the start of the line in 12 of 14 cases, so
  VOCO refuses Kate and KWrite.

## Method

VOCO's own code (`fix_keys.rs`) runs in the harnesses of `scripts/`, with
`VOCO_FIX_KEYS=1`, against real programs in private headless sessions. Each web
page and each Qt field reports its own text. `keys-meanwhile.py` presses x at a
random moment of the fix. `test-fix-gnome.py` runs the whole app, with synthetic
speech, the real recognizer and VOCO's own keyboards.

GNOME Shell 46 and KWin 5 on Wayland, Sway; Firefox 136, Chromium 158,
Electron 45.8, VS Code 1.151.1, Qt 5.15.13 and 6.4.2. Accessibility off (`bare`),
or Ubuntu's login variables, under which Chromium shares its text (`ubuntu`).

## Results

RESULTS

## What remains

RISKS

## Limits

LIMITS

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
