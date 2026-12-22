---
paths:
  - "apps/desktop/src-tauri/src/{fix,fix_field,fix_field_tests,correction}.rs"
  - "apps/desktop/src/hooks/useFixText*.ts"
  - "apps/desktop/src/lib/fixListen*.ts"
  - "scripts/test-fix-*.py"
  - "scripts/{evaluate-fix-speech,generate-correction-cases}.py"
  - "tests/fixtures/correction/**"
  - "tests/fixtures/fix-speech/**"
---

# Fixing text

How a fix hears, decides and changes the field. What a fix may do at all is in
the product contract in [AGENTS.md](../../AGENTS.md#product-contract). Each rule
about an app or toolkit was measured there, so check a change against that app
with the harness that covers it.

## Hearing and deciding

- Models never decide: the rule is deterministic code, and its Rust port must
  give the research harness's decision on every case of
  `tests/fixtures/correction/rule-cases.json`, generated only with
  `scripts/generate-correction-cases.py`.
- `form` writes the decided words in the text's own form and never changes which
  words they are: a word in another's place takes its punctuation, a sentence
  keeps its capital and its stop when it gains or loses a word, a small word the
  recognizer capitalized after a pause loses the capital, and quotation marks
  stay in pairs.
- The fix's recording is local-only, like Say it: never pasted, copied,
  journaled or traced with its words. Its session start asks Rust to lean toward
  the last dictation's words (`fix_check`); Rust names them from what it pasted,
  never the webview, as `lean`, beside the user's whole My words list and never
  in it. The worker boosts them and writes them no other way: a word typed at a
  sentence's start must not capitalize the others.
- VOCO listens only when there is something to fix (`fix_problem`), and says
  otherwise at once. The recording ends by itself (`fixListen.ts`): 450 ms of
  quiet after words that Rust says would change the text (`fix_ready`), and 2 s
  after any others, which are more likely a pause in a sentence. A room that is never quiet ends it once no new
  words arrive. Its clock is the store's updates, one for each block of audio:
  VOCO's window is hidden then, and WebKit runs a hidden page's timers only once
  a second.
- The live words lag by up to a second, so after 250 ms of quiet the renderer
  asks the worker to `peek`: 0.56 s of silence brings out every word said, as
  `finish` would, with the session left open. Stop then has nothing to wait
  for. The renderer holds back the real quiet after a peek and, when the
  speaker goes on, sends it less that 0.56 s, so the recognizer hears the pause
  they made and VOCO never recognizes audio twice. Peek only for a fix: a
  dictation has no use for it, and it costs about what `finish` does.
- The dictation shortcut, the tray's Stop and a second fix press all end the
  listening, and what was heard is still fixed. The lock ends it too, and then
  nothing changes, logind's request to lock included, which leaves no state to
  read: `fix::note_lock` remembers it until the next press of the fix shortcut.
  Ask `fix::allowed` before listening, before looking for the field and last of
  all before a change.
- Where the desktop refuses VOCO Super+Z, because something else has it, VOCO
  says so once per installation (`command_binding::fix_taken`): from the X11
  grab, the companion's `fix-taken` or the snap's GNOME shortcut. VOCO never
  takes the keys from what holds them.
- Each fix says one thing, in one notification: what happened, and what to do
  next.
- The record of pasted text follows `correlated_desktop_paste`, by its
  recognition session: another dictation's first paste starts a new record, a
  `no-mutation` or `rejected` paste typed nothing and adds nothing, and an
  uncertain one refuses every fix until another dictation is typed. So does a
  fix whose result is uncertain; one that changed the field updates the record.
  A dictation the browser extension writes replaces the record with none, so a
  fix never reaches back past it.

## Changing the field

- The checks are made on the live field and nothing comes between the last of
  them and the change: the active window, no selection, the text before the
  caret, and offsets that read the pasted text and the span back in exactly one
  unit (code points or UTF-16). Two active windows that each hold a focused
  field refuse.
- What EditableText answers is never trusted and never asked twice: the text
  says what it did. New words go in only once the old ones read back as gone.
  Words removed with none inserted are pasted instead or put back, and an app
  that stops answering halfway gets 10 s to wake.
- The select-and-paste rung looks at the field again after the copy and the
  modifier wait, which can take seconds: still focused, in the active window,
  the same text, caret and no selection. It pastes only after the selection
  reads back three ways, and asks for the active window last of all. Its paste
  goes through `desktop_paste_after`, whose origin, lock and modifier checks
  still run. A paste that would be empty, or begin with a space, takes the word
  before along (`paste_over`). A rung that fails before its keys puts the caret
  and selection back or reports uncertain, and one whose keys may have gone out
  waits for them before it does.
- A change counts only when it still reads back 150 ms later. Typing as a paste
  goes in is reported as uncertain, and the caret returns to the end of the
  pasted text at once, so at most the keys already on their way fall beside the
  new words.

## Browsers

- Browsers keep a page's text to themselves until a client asks. VOCO never
  changes the session's accessibility setting (`org.a11y.Status`) or an app's: a
  fix listens for `window:activate`, without which Chromium and Electron don't
  say which window is active, and asks the active Chromium window, no other, for
  its attributes, which makes Chromium build its pages' trees. The app then
  keeps them until it closes. That starts at the key press (`fix::prepare`),
  since a long page takes seconds. It works only where the app started with
  `QT_ACCESSIBILITY=1`, which Debian and Ubuntu set in every login, or with
  IsEnabled on; Firefox needs IsEnabled or its own
  `accessibility.force_disabled` at -1. Elsewhere a fix refuses.
- A focused field in a Chromium page is no proof that it has the keys: it says
  it is focused while another window, the address bar or the find bar has them.
  Keep both the active-window check and `focus_elsewhere`, before the change and
  again between the copy and the keys.
- Never ask Chromium for the children of an object with many: its answer takes
  quadratic time on the thread that draws its windows, even after VOCO's call
  has timed out. In a page, follow the caret (`at_caret`).
- Chromium reads a selection back wrong after an emoji, by a rule
  `names_selection` inverts with proof. Never accept another unit or a selection
  that is merely near: that pasted one character off in the research.
- Firefox gets the select-and-paste rung with SetSelection: its AddSelection
  leaves the caret as a second range, and a rich editor then replaces the wrong
  text.
- A web editor may focus a hidden input a few pixels in size and draw its text
  elsewhere: Monaco, Ace, CodeMirror 5 and xterm.js do. `typed_in` refuses
  those, xterm.js as a terminal; CodeMirror 5's is wide in Chromium and refuses
  since it reads back empty. `typed_in` asks for the size alone: asking for a
  character's place switches on more of Chromium's accessibility, which Electron
  apps react to.
- A rich editor may replace the paragraph a paste lands in, so `settle` finds it
  again at the caret before it reads it back.

## Other toolkits

- Qt fields always take the select-and-paste rung, and so do Firefox's and a
  field that names no toolkit (`edits_through_interface`). Qt's EditableText
  sets a line edit's text anew, which clears its undo history and sends no
  `textEdited`, and a paste is one undo step where EditableText takes two.
  Firefox's answers that it made the change and makes none.
- Never list the children of a list or table with more than a thousand: a
  LibreOffice Calc sheet has two billion, and listing them froze LibreOffice
  (`children_to_search`).
- An app that hides its text is refused, and VOCO never makes it show it by a
  setting. In a Wayland session Qt apps, KDE's among them, hide theirs unless
  org.a11y.Status IsEnabled is on, which is off by default on GNOME and Plasma:
  Qt 6.4 reads it once, as the app starts, Qt 6.12 also while it runs, and Qt
  5.15 mostly fails to follow it at all. In an X11 session the accessibility bus
  puts its address on the root window, and Qt 5 and Qt 6.12 apps show their text
  unasked; Qt 6.4 apps don't.
- GTK 4 tells the interface nothing when an ordinary entry hides its text, so
  VOCO refuses its password entry but can't refuse that one.
- snapd's `desktop-legacy` interface lets the snap reach the accessibility bus
  and each app's root object, but not a window's state, a field's text or a
  change to it, so by its rules the snap refuses every fix and says it isn't
  allowed. No real snapd has measured it.

## Tests

- `fix_field_tests.rs` runs these moments in every `cargo test` against a
  scripted app that fails, lies, hangs, types or loses the focus at a chosen
  call. `scripts/test-fix-text.py` makes real fixes in a headless GNOME Shell on
  Wayland, in GTK 3 and GTK 4 entries and text views, gedit, GNOME Text Editor
  and a WebKitGTK textarea, and refuses in password and read-only fields. Its
  cases include text before the dictation in other scripts, repeated or long,
  turning away, typing or stopping the app during the fix, and undo after it.
- `scripts/test-fix-text-browsers.py` makes the same fixes in textareas, inputs,
  password inputs and editable elements in Chromium, Electron, Firefox and
  WebKitGTK, with the keys moved to another window, the address bar or the find
  bar too. A browser's page reports itself; never read a browser through AT-SPI
  there, since a reader can be what wakes it. `VOCO_FIX_SESSION` picks the
  session's accessibility.
- `scripts/test-fix-text-native.py` makes them in Qt 5, Qt 6 and Qt Quick
  fields, Kate, KWrite, FeatherPad, Konsole, and LibreOffice Writer and Calc, on
  GNOME Wayland, KWin's Wayland session or X11 (`VOCO_FIX_SESSION`), and undoes
  them, fixes twice and dictates into them again.
- Report each platform and accessibility condition apart: a pass under one is
  never a pass by default, and a safe refusal counts as a refusal, never a pass.
- The whole path, from the key to the changed field with real recognition, is
  proved by the full-application suite's `fix` case on X11 and by
  `scripts/test-fix-gnome.py` through the companion on GNOME Wayland.
  `scripts/evaluate-fix-speech.py` measures the leaned recognition and the rule
  on synthetic speech.
