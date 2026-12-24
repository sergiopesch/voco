# Fixing text in Slack, Discord, Google Docs and other everyday apps, December 2026

**Question:** VOCO's fix was never tested in Slack, Discord, Google Docs and many
other everyday apps. What stands in the way there, and can VOCO mend it?

**None of those apps ran here.** The machine's network refuses their sites and
there are no accounts. What ran are *stand-ins*: pages built from the editor each
app is known or said to use, with the keys its help pages publish. Two real programs
ran, Etherpad and JupyterLab, and so did four real open-source editors that draw on a
canvas or in cells. A pass by a stand-in shows that its editor and those keys are no
obstacle, never that the app works.

**Answer:** With **Fix text in more apps** on, the editors behind Slack, Discord,
Outlook, Obsidian and many others are fixed. With only the clipboard switch, Discord
most likely refuses, since it keeps Shift+Page Up for itself, and Google Docs depends
on whether it selects with that key, which its help doesn't say. Two faults turned up
and are mended: a web spreadsheet was asked with keys that move by cells, and a
dictation selected in a web terminal let VOCO's keys through to its program. A
one-line field in Chromium can't be asked safely, which every key tried shows.

## What the apps do, from what is public

| App | Built on | Keys that matter | Stand-in |
| --- | --- | --- | --- |
| Slack | Quill, in Electron | [Its list](https://slack.com/help/articles/201374536-Slack-keyboard-shortcuts) gives Ctrl+Page Up and Ctrl+Page Down to tabs, and none of VOCO's keys a meaning of its own | `slack`, Quill 2.0.3; `quill1`, Quill 1.3.7 |
| Discord | Slate, in Electron | [Its list](https://support.discord.com/hc/en-us/articles/225977308) gives **Shift+Page Up** to the oldest unread message | `discord`, where the page keeps the key; `discordlets`, where the editor gets it too |
| Google Docs | [A canvas](https://workspaceupdates.googleblog.com/2021/05/Google-Docs-Canvas-Based-Rendering-Update.html); a hidden frame takes the keys | [Its list](https://support.google.com/docs/answer/179738) selects with Shift and the arrows, Home and End, and names no Shift+Page Up | `gdocs`, which ignores it; `gdocspage`, which selects a page |
| Google Sheets | A grid, the same way | Keys choose cells; a copy gives the cells | `gsheet` |
| Outlook on the web | RoosterJS, Microsoft's open editor | None known | `outlook`, RoosterJS 9.63 |
| Notion and other block editors | Blocks | None known | `notion`, BlockNote 0.59; `editorjs`, Editor.js 2.31.7, a field for each block |
| Many web editors | ProseMirror | None | `tiptap`, Tiptap 3.35.3 |
| Obsidian | CodeMirror 6 | Copies its line with nothing selected | `cm`, and JupyterLab itself |

What the apps are built on, apart from Google Docs' canvas, comes from general
knowledge of them and wasn't confirmed here. WhatsApp Web (Lexical) and Teams
(CKEditor) are said to use editors that
[the study of keys](../fix-through-keys-2026-12/README.md) already covers. Gmail,
Signal, Element and Zoom have no stand-in of their own.

## What was wrong

### Spreadsheets on a page

A web spreadsheet copies its chosen cell with nothing selected, and Shift+Page Up
takes the cells above it, whose copy ends with the dictation, as a text's would. So
VOCO took the grid for a text and went on with keys that move by cells. The text
survived, but VOCO said it wasn't sure. Now VOCO steps back once where something
copied unasked: in a text that selects a character, and here another cell. It then
refuses and says that these are cells.

### A dictation selected in a terminal on a page

xterm.js copies what is selected in it whatever keys come before. With the dictation
selected there, every question copied it, and VOCO took that for proof of a text
field. The program in the terminal got `ESC[C` and three times `ESC[1;6D`, which a
shell shows as letters. Now a question that copies exactly what had copied before it
proves nothing, and VOCO refuses.

This costs something. CodeMirror 6 copies its line without the line's break, so a
text of one line only, all of it the dictation's line, looks the same. It was fixed
before and refuses now, with accessibility off. No key that a terminal keeps to
itself tells the two apart.

## One-line fields

Shift+Page Up selects nothing in Chromium's `<input>`. `chords.mjs` pressed every key
code with every set of modifiers, 3,984 in all, in such a field, and whatever
selected text there also in two web terminals. [Seven chords](chords.txt) select in an
`<input>`:

| Chord | xterm.js sends its program |
| --- | --- |
| Shift+Home, Ctrl+Shift+Home | `ESC[1;2H`, `ESC[1;6H` |
| Shift+Left, Ctrl+Shift+Left | `ESC[1;2D`, `ESC[1;6D` |
| Shift+Up, Ctrl+Shift+Up | `ESC[1;2A`, `ESC[1;6A` |
| Ctrl+A | `^A` |

So there is no key that asks such a field and leaves a terminal alone: with
accessibility off it has to refuse. In a text area Shift+Page Up is the only one that
xterm.js keeps. **Fix text in more apps** is the way there.

## Results

Dictated text, one fix each, with the final code. [Every case](results.jsonl) has
its outcome, the runs before the changes included. *Off*: accessibility off and
**Fix text with the clipboard** on. *On*: the desktop's accessibility on, as **Fix
text in more apps** sets it, and nothing asked by keys.

| Stand-in, or real program | Chromium, off | Chromium, on | Firefox, off | Firefox, on |
| --- | --- | --- | --- | --- |
| Slack | Fixed | Fixed | Fixed | Fixed |
| Discord, the page keeps Shift+Page Up | Refused | Fixed | Refused | Fixed |
| Discord, the editor gets it too | Fixed | | Fixed | |
| Outlook on the web | Fixed | Fixed | Fixed | Fixed |
| Tiptap | Fixed | Fixed | Fixed | Fixed |
| Quill 1.3.7 | Fixed | Fixed (1) | Fixed | |
| BlockNote, one paste | Fixed | Fixed | | |
| Editor.js | Not set up (2) | Refused (3) | Fixed | |
| CodeMirror 6, one line | Refused, fixed before | Fixed | | |
| CodeMirror 6 with another line; Monaco | Fixed | | | |
| Google Docs, ignoring Shift+Page Up | Refused | Refused | Refused | Refused |
| Google Docs, selecting with it | Fixed | Refused (4) | Fixed | |
| canvas-editor 1.4.0 and Univer Docs 1.6.3, real | Refused | Refused | Refused | |
| Google Sheets | Refused, *not sure* before | Refused | Refused | Refused |
| jspreadsheet 5.0.4 and Univer Sheets 1.6.3, real | Refused | Refused | | |
| Etherpad and JupyterLab, real, in Electron | Refused | Fixed | | |
| `<input>` | Refused | Fixed | | |
| Password fields | Refused | | Refused | |

1. The harness first called it failed, both times: the editor drops the dictation's
   last space and the fix gave it back. The harness now takes the text either way.
2. The page never got the focus in that run, so no fix was tried.
3. Editor.js leaves the caret before the dictation's last space, which VOCO takes for
   a caret that was moved.
4. With both switches on VOCO goes on to ask with keys, which this run didn't.

- With text after the caret and after typing on, six stand-ins in Electron passed all
  12 cases, accessibility off.
- The address bar and the find bar refused in all 8 cases with accessibility off, in a
  text area and an `<input>`, 4 of them turned to while the person spoke, and in all 3
  with it on.
- No case changed a wrong word, a cell or a password. The dictation selected in
  xterm.js: before, 1 of 1 sent its program keys; since, none of 2, one in each
  browser.
- Each case ran once or twice, on a busy four-core machine: these are checks, not
  rates.

## What stays

- **Discord with accessibility off, and canvas editors that ignore Shift+Page Up.**
  Ctrl+Shift+Home selects in all of these stand-ins, but xterm.js passes it on, so it
  would need the product contract to change.
- **hterm**, the terminal of Chrome's Secure Shell, as npm has it (1.4.1), passes
  Ctrl+Insert on: its program got `ESC[2;5~` three times. VOCO refuses there, but the
  question itself can leave stray characters. The study of keys didn't measure hterm.
- **BlockNote** drops the space at the start of each pasted piece, so the pieces of a
  dictation run together. That is the paste's affair and not the fix's.
- x-data-spreadsheet, a third real grid, couldn't be set up: its page never took the
  harness's paste.

## Running it

```bash
npm install --ignore-scripts && node build.mjs     # writes built/
node chords.mjs                                    # Google Chrome in /usr/bin
VOCO_FIX_PAGES=$PWD/built VOCO_FIX_KEYS=1 VOCO_FIX_SESSION=bare \
  VOCO_FIX_FIELDS="chromium-slack chromium-gsheet" VOCO_FIX_CASES="dictated cell" \
  dbus-run-session -- /usr/bin/python3 ../../scripts/test-fix-text-browsers.py TEST_BINARY
```

GNOME Shell 46, headless on Wayland; Chromium 158, Firefox 136, Electron 45.8. The
real apps ran in Electron through `VOCO_FIX_URLS`, Etherpad 1.8.14 from npm and
JupyterLab 4.7.0 from PyPI, each served on this machine without an account.
