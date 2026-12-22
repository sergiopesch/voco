# Fixing text through GNOME's input method, December 2026

**Question:** Firefox, Chromium and Electron share no text with VOCO in a
session where accessibility is off. Can VOCO fix a dictation there another way,
without changing that setting?

**Answer:** On GNOME's Wayland session, yes for most fields, but not safely
enough to ship. In the terminal that web pages embed (xterm.js),
the change read back as right while the terminal got the wrong text. VOCO
doesn't use this route. It also needs a change to the
[product contract](../../AGENTS.md), which says that VOCO fixes text through the
accessibility bus and reads the whole text back.

## The route

An app that takes input-method text tells GNOME Shell what surrounds its caret
(Wayland's `text-input-v3`). Shell code can read that, ask the app to delete
characters beside the caret, and commit new ones. VOCO's companion extension
already runs inside the Shell. The route uses no accessibility, no setting, no
clipboard and no keys to make the change.

The other routes found in the browsers' source don't help:

- **Firefox** starts accessibility only for `accessibility.force_disabled=-1`,
  `GNOME_ACCESSIBILITY=1`, the bus's `IsEnabled`, or GNOME's
  `toolkit-accessibility` setting.
- **Chromium and Electron** ask only `ACCESSIBILITY_ENABLED`,
  `GNOME_ACCESSIBILITY`, `QT_ACCESSIBILITY`, `IsEnabled`, or
  `toolkit-accessibility`.

Each is a choice about the session or the browser that VOCO leaves to the person.

## Method

`measure.py` replaces VOCO's fix with a prototype and otherwise runs
`scripts/test-fix-text-browsers.py` unchanged: the same fields, cases and checks
of what the page really holds. The prototype finds the dictated text before the
caret, deletes from the start of the difference up to the caret, commits the
rest, and reads the text around the caret again. It answers `changed` only when
that reading is what it expected.

Conditions: GNOME Shell 46 on Wayland in a virtual session with accessibility
off (`bare`), Firefox 136, Chromium 158, Electron 45.8, VS Code 1.151.1, and
synthetic text.

## Results

A *safe refusal* left the text alone. *Uncertain* means that the text was right
but the reading didn't prove it. The harness counts it as a failure.

| Run | Right | Safe refusal | Uncertain | Wrong, reported as right |
| --- | ---: | ---: | ---: | ---: |
| Firefox, first run | 43 | 10 | 17 | 0 |
| Firefox, after the nudge changed | 60 | 10 | 0 | 0 |
| Chromium | 70 | 0 | 0 | 0 |
| Electron | 40 | 0 | 0 | 0 |
| VS Code, default settings, first run | 9 | 0 | 1 | 0 |
| VS Code, default settings, after the nudge changed | 9 | 0 | 1 | 0 |
| Editors in Chromium | 48 | 3 | 1 | 3 |
| Editors in Firefox | 50 | 3 | 0 | 2 |

Rows count cases, including those where refusing is the right result. The median
change took 106 to 164 ms.

- Six probe runs came before these: three right, two uncertain with the text right,
  and one refusal, because WebKitGTK sent the Shell no text. They have no result
  file.
- Firefox sends stale text after a change. In the first run the prototype tapped
  Shift to make it send again; later runs commit an empty string instead.
- Firefox's ten refusals are password fields, whose text it sends masked.
- CodeMirror 5 refuses everywhere: its hidden field reads as empty.
- Monaco and VS Code keep leftover text in their input buffer, so a second fix in
  a row can't be proved.

## Hazards

- **Terminals in web pages.** xterm.js keeps typed text in a hidden field, which
  reads back as fixed while the terminal holds something else. In Chromium its
  content hints are 0, as are Monaco's and Ace's, and an ordinary field's are 64.
  In Firefox every field's hints are 0, so nothing there tells a terminal from an
  editor. VS Code's own terminal is xterm.js too, and wasn't measured.
- **Crashing GNOME Shell.** Mutter 46 can crash the session when the deleted range
  ends before the caret, when no surrounding text has arrived, or when the range
  is outside it. Only a range that ends at the caret was used here.
- **Only part of the text.** Apps send at most 4,000 bytes, often one paragraph,
  so the whole text can't be checked.

## Limits

Not measured: GNOME 47 or later, KDE, Sway, X11, sandboxed browsers, VOCO's snap,
undoing a fix made this way, and pages with accounts, such as Google Docs. Each
condition ran once, except where the table shows two.

## What it would take

Shipping this would mean allowing the companion extension to read and change the
text around the caret, checking only that text, and leaving out every field whose
hints look like a terminal's. That rule would leave Firefox out entirely and
Monaco, VS Code and Ace in Chromium. What remains is ordinary fields in Chromium
and Electron on GNOME.

## Running it

```bash
VOCO_FIX_SESSION=bare VOCO_FIX_FIELDS="firefox-textarea" \
VOCO_FIX_REPORT=/tmp/result.json \
dbus-run-session -- python3 research/fix-through-input-method-2026-12/measure.py
```

`VOCO_FIX_FIREFOX`, `VOCO_FIX_ELECTRON`, `VOCO_FIX_VSCODE` and `VOCO_FIX_PAGES`
name the builds and editor pages, as they do for the browser test.
