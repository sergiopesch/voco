# Fixes by keys when a key is pressed, the machine is busy or time runs, December 2026

**Question:** [Fixing text with keys and the clipboard](../fix-through-keys-2026-12/README.md)
left three things: a key pressed at the wrong moment could cost text, a busy
machine made web editors miss VOCO's question, and a fix in Kate, KWrite or Writer
under KWin took 6 to 7 seconds. Can each be closed without a looser check?

**Answer:** Mostly, yes. A key can no longer come between the keys that select a
page and those that let go of it, a missed question is asked again without holding
the text any longer, and a fix under KWin takes about a second.
[What remains](#what-remains) says what can still go wrong.

Measured on 23 December 2026 on a shared four-core machine in
headless sessions, with synthetic English text. "Before" is commit `ccae9956`.

## A key within a run

VOCO selects up to 16 pages, copies them and lets go in one run of keys. Each
keyboard sent the run key by key, so a key of the person's could land inside it
and replace the page. Now each sends the run as one piece: one write to uinput or
the Wayland socket, and on X11 requests to a server held for them.

`no_key_comes_within_a_run` in `x11_keyboard.rs` had a second client press a key
over and over on a private X server, during 3,000 runs:

| VOCO's run | Keys pressed | Landed within a run |
| --- | --- | --- |
| Key by key, as before | 9,105 | 2,575 |
| One piece, server not held | 7,364 | 1 |
| One piece, server held | 9,875 | 0 |

A piece holds at most 30 keys, because the kernel drops all of a reader's events
once 64 wait. uinput itself can't be measured in a container, nor could GNOME's
companion be: it sends a run from one turn of the Shell's loop.

## A key or a click between runs

`meanwhile.py` presses x, or clicks at the start of the text, once in each fix.
It replaces [`keys-meanwhile.py`](../fix-through-keys-2026-12/keys-meanwhile.py),
which waited for ever for a rich field in Firefox: `innerText` leaves out the last
space there, so the field never looked set up.

With a key or a click that came while the fix still ran, in Firefox's and Chromium's
plain and editable fields, and after the change in Slate and CKEditor too:

| | Came in time | Text whole, but for what was typed | Text lost | Said "fixed" or "unchanged" with text lost |
| --- | --- | --- | --- | --- |
| Before | 150 | 146 | 4 | 0 |
| After | 117 | 113 | 4 | 0 |

- All 8 lost the text after the caret, in the moment [described below](#what-remains).
  VOCO said it wasn't sure, and one Ctrl+Z brought it back. The same 42 tries in
  Firefox's editable field, before and after, lost it 4 times and twice.
- 57 more came after the change was already over, since a fix is shorter now.
- With the harness's own keyboard, which lets a key within a run, the earlier probe
  lost something in 6 of 32 tries. VOCO's keyboards no longer let one in.

What `mend` did wrong before, found with the scripted app of `fix_keys_tests.rs`
and closed there:

- After a click elsewhere it could paste the words a second time, in the middle of
  the dictation or in another empty field.
- The last look wrote the last character again, wherever the person had clicked by
  then. It now writes nothing.
- A key that took the words in the wait before they were copied was put right only
  where all of the text before them showed.

## A busy machine

CKEditor and Slate follow the page's selection a moment later, so on a busy machine
Ctrl+Insert in the same run copied nothing. VOCO asked once more, the same way.
Holding the page selected for longer would help, and would also give a key longer
to replace it. Instead the run now asks for three copies: they take the editor's
time, and no key can come between them.

The browser and VOCO on one processor, beside five programs that never rest;
`chromium-ck`, `firefox-ck` and `chromium-slate`, each with a dictation (`dictated`)
and with words typed after it, where VOCO must refuse (`typed-after`):

| | Right | Not sure, though nothing was lost | Refused a fix or named the wrong reason | A fix took, median |
| --- | --- | --- | --- | --- |
| Before | 20 of 24 | 2 | 2 | 4.6 s |
| After | 24 of 24 | 0 | 0 | 3.7 s |

In the first of these runs an app also answered the accessibility bus too late, and
VOCO said it wasn't answering. VOCO now goes on looking for 2.5 seconds.

`VOCO_FIX_BUSY` does the same for either harness.

With text after the caret, Slate had another fault, busy or not. It takes Right
itself, by its own selection, which could still be that text's, and the caret then
went to the text's end: 11 of 36 tries without copies before Right, 0 of 36 with
four, and a fix with three passed 10 of 10.

The recognizer falls behind on such a machine too. VOCO stopped a recording that
was more than three seconds behind, which is right for text that should appear as
it is said. A fix is short, so it now waits, up to fifteen seconds behind, and
finishes late. Nor does it end because no new words came while the recognizer is
more than a second behind.

That was tested only in unit tests: the whole app with speech on a busy machine
needs the machine alone, and no such run came to its turn.

## Speed

KWin lets each new Wayland client in only after 0.1 to 0.4 seconds, and a fix
asked for its window 13 times, each over a connection of its own. It now keeps
one, opened as the fix shortcut is pressed.

From the end of the search for the field to the changed text, in milliseconds:

| Fixes | Before | After |
| --- | --- | --- |
| Kate, Writer, KWin 5.27 | 6,495–7,723 (4) | 772–805 with KWrite (9) |
| Qt 6 fields, KWin | 7,322–9,391 (4) | 983–1,059 (6) |
| Qt 6 fields, Kate, Writer, GNOME | 1,684–2,121 (8) | 376–612 (8) |
| Firefox and Chromium editors | 2,407–3,084 (11 of 12) | 798–1,774 (36 of 36) |
| Kate, Writer and Qt 6, X11 | 733–777 (6 of 8) | 752–787 (6 of 8) |

The number of fixes is in brackets. Under X11 the harness's own keys, through
`xdotool`, take most of the time; the 2 of 8 there were refused both times, untouched.

- Runs that needn't be apart were joined: the way back to the caret and the
  selection of the words are one.
- How long VOCO waits for an answer follows how long the app has taken so far.
- Where no window said it was active while the person spoke, VOCO doesn't look for
  0.4 seconds more before it asks with keys.

A fix whose place is known only by its sound, or at the text's edge, still waits
for two seconds of quiet, because the next word may show another place. In the 1,580
recorded phrases of `tests/fixtures/correction`, that was 23 of the 694 fixes, and 49
phrases would have made a wrong change had VOCO ended at some word before the last.
So that wait stays.

## What remains

- **Between the copy and the paste**, about 0.1 seconds, a click puts the paste
  where the person clicked. VOCO then says it isn't sure, unless the click was
  exactly at the words' start, where the result reads right.
- **Text after the caret** is selected from the first question until its answer
  comes, usually under 0.1 seconds, since VOCO doesn't know yet that it is a field
  and not a terminal. A key then replaces it, VOCO says it isn't sure, and undo
  brings it back.
- **What can't be told apart** stays as it is: an empty field may be another field,
  so VOCO puts words back there only within 0.7 seconds of having read them.
- **A second press of the fix shortcut** during a change does nothing, and a
  dictation started then is typed after the change is done.
- Not measured: a real uinput keyboard, Hyprland, Plasma 6, and GNOME's companion
  with a key within its run.

## Note, 24 December 2026: apps that answer late

Two changes had since made these fixes bear a slow app, one checking what each
answer can show, the other waiting for the app to take a paste. They are one
mechanism now, described in [the rules](../../.claude/rules/fixing-text.md#asking-with-keys).
A scripted app late in every way, with a random caret and a key pressed at a random
moment in half of the runs, `whatever_comes_late_no_wrong_text_is_called_right`:

| 200,000 runs each, the same delays | Called fixed, and wasn't | Damaged by VOCO, no key pressed |
| --- | --- | --- |
| Answers checked only | 45 | about 1,940 |
| Paste waited for only | 57 | 70 |
| Both, as one | 0 | 0 |

With an app that also stops again and again, 2 million more runs had none of either,
and 972 where VOCO said the text was unchanged though a key had replaced some of it.
Delays in these runs go up to 5 s. Not counted there are apps that answered nothing at
all while VOCO asked: they look like a password field.

In real fields on a busy four-core machine, with keys only:

| | Right | A fix took |
| --- | --- | --- |
| Textarea, editable field, Quill, Slate, CKEditor in Chromium and Firefox | 70 of 70 | 0.96–1.81 s, Quill in Chromium up to 2.45 s |
| Pages that copy up to 0.15 s late | 16 of 16 | 1.8–3.4 s |
| Kate, KWrite, Writer, Qt 6 fields, KWin 5.27 | 20 of 20, and 60 of 60 one build earlier | 1.1–1.7 s |
| Kate, KWrite, Writer and Kate's find bar, KWin 6.6.7 | 19 of 19 before time ran out | 0.75–0.87 s |
| Kate, Writer and a Qt 6 field stopped for 0.3 s after each 0.1 s, both KWins | 24 of 24, 12 of them one build earlier | 1.8–2.7 s |

- An earlier build called 9 of 40 refusals "not sure" on a busier machine, with the
  text whole. The rows above are after that was corrected.
- With stops of 1 s, Kate wrote the new words twice in 3 of 42 tries. VOCO had sent
  one paste, and said it wasn't sure. Probably Kate was stopped between Insert's
  press and release and repeated the key itself; that isn't shown.
- With three programs that never rest, 10 of 12 were right. One refusal was "not
  sure" with the text whole, and one field was never set up.

## Running it

```bash
VOCO_FIX_FIELDS=firefox-contenteditable VOCO_KINDS="after between click" \
  dbus-run-session -- /usr/bin/python3 research/fix-keys-robust-2026-12/meanwhile.py TEST_BINARY
VOCO_FIX_KEYS=1 VOCO_FIX_BUSY=5 VOCO_FIX_SESSION=bare VOCO_FIX_FIELDS=chromium-ck \
  VOCO_FIX_CASES="dictated typed-after" dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-browsers.py TEST_BINARY
xvfb-run cargo test --locked --lib no_key_comes_within_a_run -- --ignored --nocapture
```

`VOCO_FIX_PAGES` names the folder with the editors' own pages.
