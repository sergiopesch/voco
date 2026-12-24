---
paths:
  - "apps/desktop/src-tauri/src/{fix,fix_hearing,fix_field,fix_field_tests,fix_keys,fix_keys_tests,chord_keys,focused_window,correction,by_sound,text_sharing}.rs"
  - "apps/desktop/src-tauri/src/{pronunciations,same-sounding}.txt"
  - "apps/desktop/src/lib/everyday-words.txt"
  - "apps/desktop/src/hooks/useFixText*.ts"
  - "apps/desktop/src/lib/fixListen*.ts"
  - "apps/desktop/src/components/TextSharing*.tsx"
  - "runtime/speech/{fix_graph,fix_search,test_fix_graph,test_worker_fix}.py"
  - "runtime/speech/fix_search.cpp"
  - "scripts/{test-fix-*.py,test-text-sharing.sh,fix_text_session.py}"
  - "scripts/{evaluate-fix-speech,generate-correction-cases,generate-word-sounds}.py"
  - "tests/fixtures/correction/**"
  - "tests/fixtures/fix-speech/**"
---

# Fixing text

How a fix hears, decides and changes the field. What a fix may do at all is in
the product contract in [AGENTS.md](../../AGENTS.md#product-contract). Each rule
about an app or toolkit was measured there, so check a change against that app
with the harness that covers it ([proof](#proof)).

## Hearing

- The fix's recording is local-only, like Say it: never pasted, copied,
  journaled or traced with its words.
- Its session start asks Rust to lean toward the last dictation's words
  (`fix_check`). Rust names them from what it pasted, never the webview, as
  `lean`, beside the user's whole My words list and never in it: the worker
  boosts them and writes them no other way, since a word typed at a sentence's
  start must not capitalize the others.
- A fix is also heard as what its text makes likely
  ([study](../../research/fix-hearing-2026-12/README.md)). The recognizer writes a
  short phrase without context word by word and often settles on one that the
  whole phrase makes unlikely.
  - Rust names the text's last 30 words and, for each, the everyday words that
    sound like it (`fix_hearing::listened_for`, the start's `fix`). The worker
    makes them a graph of what people say to fix a text (`fix_graph.py`), and
    `fix_search.cpp` searches the encoder's output over it while the person
    speaks. The sound is encoded once: never recognize it a second time.
  - `peek` and `finish` then answer with `hearings` beside the recognizer's own
    text. Rust picks one (`choose`) and takes the rest out before the webview
    sees the answer. Neither may reach a log.
  - It replaces the words heard, nothing else: `correction.rs` decides as before.
    Hearings that would do the same to the text count together.
  - Words beside the graph compete at a cost (`NOTHING_LIKE_IT`). Where they win,
    or the recognizer wrote a word from My words that the text hasn't, its own
    text stands: the search knows none of the user's words.
  - The costs were chosen so that no more text that is right changes than
    without the search. Cheaper changes fix more and break more: for a change
    here run the study's three kinds of trial, not only the fixes.
  - A dictation never loads the library or its weights, and a missing library
    leaves a fix heard as a dictation is.
- VOCO listens only when there is something to fix (`fix_problem`), and says
  otherwise at once.
- The recording ends by itself (`fixListen.ts`): after a short quiet once Rust
  says the words would change the text (`fix_ready`), and after a longer one
  otherwise, which is more likely a pause in a sentence. In a room that is never
  quiet it ends once no new words arrive, unless the recognizer is more than a
  second behind: on a busy machine words come late, and ending then would cut the
  person off (`behindMs`).
- The short quiet is as short as it can be. People pause between two mistakes in
  one phrase, and after the first the words would already change the text: at
  0.3 s instead of 0.45 s, a pause of 0.4 s there left the second mistake.
- Its clock is the store's updates, one for each block of audio: VOCO's window
  is hidden then, and WebKit runs a hidden page's timers only once a second.
- The live words lag by up to a second, so after a moment of quiet the renderer
  asks the worker to `peek`: 1.12 s of silence brings out every word said, as
  `finish` would, with the session left open. The renderer holds back the real
  quiet after a peek and, when the speaker goes on, sends it less that 1.12 s,
  so the recognizer hears the pause they made and VOCO never recognizes audio
  twice. Peek only for a fix: it costs about what `finish` does. Half as much
  silence left out last words that `finish` had: 34 of 99 synthetic fixes were
  right instead of 41.
- A fix's words leave `dictationStream.ts` only once its recording has ended,
  since the last answer may replace what the pushes showed.
- The dictation shortcut, the tray's Stop and a second fix press all end the
  listening, and what was heard is still fixed.
- A lock ends it too, and then nothing changes. logind's request to lock leaves
  no state to read, so `fix::note_lock` remembers either until the next press of
  the fix shortcut. Ask `fix::allowed` before listening, before looking for the
  field and last of all before a change.

## Deciding

- Models never decide: the rule is deterministic code, and its Rust port must
  give the research harness's decision on every case of
  `tests/fixtures/correction/rule-cases.json`, generated only with
  `scripts/generate-correction-cases.py`.
- People say more than the words. `fix` takes hesitations, openings such as "no,
  I meant", a false start and a closing "not beach" away before the rule sees
  them (`located`): left in, the rule typed "should be" over other words in 53
  of the research's 1,480 collateral trials and made none of its 740 fixes. A
  listed opening is written only in the place of a word like it, and one typed
  as heard refuses where the words fit both with and without it. A hesitation
  where a typed word stood is a search for that word, never a wish to have it
  gone. A change here
  runs all of it: `evaluate-fix-speech.py` with `--says`, and the collateral of
  the research's trials must not rise.
- Two typed words anchor a change (`located`). Only where they find no place does
  `at_edge` look for the first or last word, beside two typed words heard as
  typed and typed together nowhere else. A clipped word, heard as one letter,
  is never written there: that was a new collateral change on those trials. A
  fix that ends with the new words is never `settled`: "on the old" would
  otherwise change "on the beach" while the person draws breath for "pier".
- Once a place is found, `Both` decides which of its words are written.
  - A small word heard as another small one (`WEAK`: "a" for "the") stays as typed
    where a word that says something changes. "A" for "the" and nothing else is
    offered like a word that sounds the same, and written when said again
    (`only_article`): at the first asking it was no fix in any set and 12 changes
    to text that was right.
  - A second mistake in the phrase is fixed too (`further`) while the words
    between are heard as typed and the heard word sounds like the typed one.
    Between two typed anchors that excludes names, words that only gained or
    lost an ending, and twins past the first word: with those, collateral on
    the research's trials rose from 5 to 11.
- The spelling refuses where it dropped a heard word that fits its neighbour
  better than the words it would change (`doubtful`): "please have the cereal"
  is about "add the serial", not about "add".
- Letters said one by one count as a word only where they have no place as heard,
  and only as an everyday word (`spelled_out`): the recognizer drops letters, and
  the pronunciation list knows "lader" and "shep".
- Where all of that refuses, `by_sound.rs` asks how alike the words sound. It
  only ever adds: never let it decide before the spelling has refused. Its limits
  were measured ([first study](../../research/fix-by-sound-2026-12/README.md),
  [second](../../research/fix-placement-2026-12/README.md)): on the research's
  trials it makes 5 collateral changes of 1,480, all in text that was right
  already and misheard when said again. Looser limits damage more than they fix,
  also when the same fix is said twice, so run every set of the second study for
  a change here.
  - Most harm is a word misheard, not misplaced, so a heard word that may only be
    the typed one is never written: one cut off at the end of the hearing, one
    without its last t, d, s or z, a small word for a small word, a name in
    another spelling, and letters such as "P.R.".
  - After an opening alone, nothing says the place but the sound. There a word
    people seldom fix, a common word, or one that begins with other sounds costs
    more (`UNLIKELY`, `COMMON_GOES`): "No, John" changed "on" in other texts.
  - The recognizer mishears the words that open or name a fix as well: "I met
    pier", "we place base with bass", "nut beach pier". Then the word named as
    wrong must be heard just as it is typed.
  - One word that is all the person said, without an opening, may be a stray one.
    It must sound much more alike (`ALONE_UNOPENED`): at the limit for an opened
    word, words that weren't about the text changed it ten times as often.
  - A fix placed by sound is never `settled`: the next word may show another place.
  - A single word said without an opening never goes in where it may be a stray
    one (`stray`): a small word for a small one, a word the dictionary doesn't
    know, the typed word without its start or end, or one word for two.
  - A word that sounds like the typed one is heard as typed, so VOCO can't know
    that the person wants the other. The record keeps the swap it offered
    (`Pasted::offered`), any other fix clears it, and only the same swap asked for
    next is made. Swapped at the first asking, it made 75 collateral changes. A
    fix that names one word twice, as "change sales to sails" is heard, is offered
    the same way (`named_twice`). Never take the word beside it away for that:
    "change keyboard to keyboard" once made "the keyboard a friend" "the keyboard
    friend".
  - Generate both word lists only with `scripts/generate-word-sounds.py` from the
    pinned CMUdict, and keep their notices and those in
    `vendor/THIRD-PARTY-NOTICES.txt`.
- `form` writes the decided words in the text's own form and never changes which
  words they are: punctuation, a sentence's capital and stop, and pairs of
  quotation marks survive a word gained or lost, and an everyday word the
  recognizer capitalized after a pause loses the capital. A name keeps it.
- The record of pasted text follows `correlated_desktop_paste`, by recognition
  session. Another dictation's first paste starts a new record; a `no-mutation`
  or `rejected` paste typed nothing and adds nothing; an uncertain paste, or a
  fix whose result is uncertain, refuses every fix until another dictation is
  typed; a fix that changed the field updates the record.
- A dictation the browser extension writes makes a record of its own from the
  field's receipts, so a fix never reaches back past it: a phrase the field
  refused adds nothing, and one without a sure receipt is uncertain.

## Telling the person

- While a fix listens, the tray and the panel's accessible name say so
  (`fixing` in `tray.rs`), beside the same moving bars as a dictation's.
- The popover, Settings' **Shortcut** page and setup's last screen name the fix
  shortcut only while a press of it reaches VOCO (`fix_shortcut_reaches_voco`),
  by the keys KDE Plasma holds for it where it does: never keys that do nothing
  or type a z.
- Each fix says one thing, in one notification: what happened, and what to do
  next. The texts are in `fix.rs`, `Refusal::message` and `useFixText.ts`;
  [troubleshooting](../../docs/troubleshooting.md#a-fix-changed-nothing) quotes
  them, so change both together.
- Where the desktop refuses VOCO Super+Z because something else has it, VOCO
  says so once per installation (`command_binding::fix_taken`), from the X11
  grab or the companion's `fix-taken`, and never takes the keys from what holds
  them.

## Changing the field

- A change and a dictation's paste never overlap (`fix::typing`): a change moves
  the caret to the words and back, and a dictation started meanwhile would type
  there.
- The checks are made on the live field: the active window, no selection, the
  text before the caret, and offsets that read the pasted text and the span back
  in exactly one unit (code points or UTF-16). Reading a field can take seconds,
  so on both rungs `changed_since` asks again whether the keys would still go
  there, whether the screen is unlocked and, last, whether the text, caret and
  selection are the same, and nothing comes between that and the change.
- `fix::prepare` finds the field at the key press, while the person speaks, so a
  fix needn't search for it after they stop. It keeps only where the field is,
  for `KEEP_PREPARED` at most. `find_field` looks there first and still asks
  every window which is active, and every check of the text and the focus is
  made anew. Never keep text, a caret or an answer about a password from it.
- A field's questions are what a fix takes its time for: an app answers each on
  the thread that draws it, and Chromium answers one about the caret or the
  selection in time that grows with the page. Ask independent ones at once
  (`Bus::ask_all`), and none whose answer a later check asks for anyway.
- An app that doesn't answer may only be late, on a busy machine: VOCO looks again
  for `TREE_DEADLINE` before it says so, and a dictation's text found meanwhile is
  fixed at once.
- Two active windows that each hold a focused field refuse. Look for the field
  twice, `ACTIVE_DEADLINE` apart: a window can go on calling itself active, with
  nothing focused in it, while the one that has the keys hasn't said so yet.
- A field is a password's until its role says otherwise. A walk that ran out of
  time, or an answer that never came, inside or about a focused field refuses
  it, since what wasn't seen may be a password's (`Walk::focused_field`).
- What EditableText answers is never trusted and never asked twice: the text
  says what it did. New words go in only once the old ones read back as gone.
  Words removed with none inserted are pasted instead or put back, and an app
  that stops answering halfway gets `WAKE_DEADLINE` to wake.
- The select-and-paste rung makes the same checks again after the copy and the
  modifier wait, which can take seconds. It pastes only after the selection
  reads back three ways, and asks for the active window last of all.
  - The selection must still stand `KEPT` later, and is made once more if it
    doesn't: WebKitGTK in KWin 6.3 and 6.7 dropped one moments after reading it
    back, and the paste then left the old word beside the new.
  - Its paste goes through `desktop_paste_after`, whose origin, lock and
    modifier checks still run.
  - A paste that would be empty, or begin with a space, takes the word before
    along (`paste_over`).
  - A rung that fails before its keys puts the caret and selection back or
    reports uncertain, and one whose keys may have gone out waits for them
    before it does.
- A change counts only when it still reads back a moment later (`STEADY`).
  Typing as a paste goes in is reported as uncertain, and the caret returns to
  the end of the pasted text at once, so at most the keys already on their way
  fall beside the new words. A field that still reads as before the paste is
  never taken for one where the paste landed beside typing: "beaches" already
  holds a new "beach".

## Asking with keys

Where a refusal means the app shares nothing (`Refusal::unread`), and the person
has turned on **Fix text with the clipboard** (`fixWithClipboard`, off by
default), `fix_keys.rs` asks the field itself, through the clipboard.
Accessibility always comes first: it changes less and proves more. `advice` in
`fix.rs` names that switch only where these keys could reach the window.

- Ask only with Shift+Page Up, Shift+Page Down and Ctrl+Insert until a copy has
  ended with the pasted text. xterm.js keeps all three from its program; it
  passes on Shift+Left, Ctrl+Shift+Left and Right, and a shell types a "D" for
  the first. hterm, Chrome's Secure Shell, passes on Ctrl+Insert, as `ESC[2;5~`,
  which nothing here can see beforehand: about five of them for one fix, and
  then it refuses. Ctrl+C interrupts a program, and Ctrl+Shift+C opens developer
  tools.
- A native terminal does pass them on, so know the window first
  (`focused_window.rs`). A terminal is known by the pseudo-terminal
  (`/dev/ptmx`) its process holds open, which needs no list; names and menu
  categories only add to that. A window whose process can't be read refuses.
- Hyprland names its active window over its command socket and Sway over its own,
  and VOCO never reads the title that comes along. KWin lists its windows in
  `org_kde_plasma_window_management`: ask for each by its uuid
  (`get_window_by_uuid`, version 13), never by its number. KWin 6's answer to a
  number makes two objects under one id, so that window's events never come and
  no window ever counts as the active one; Plasma 5.27 answers both.
- Qt's own fields (`Toolkit::Qt`, by the libraries the process has loaded, with no
  web engine among them) get Shift+Home and Right in the question. There
  Shift+Page Up keeps its column, so in a short text it selects nothing.
- Kate, KWrite, KDE's other editors of that library and LibreOffice Writer
  (`Toolkit::LeavesCaret`) don't come back to the selection's end on Right: Kate
  leaves the caret where it is, Writer goes one beyond that. They
  are windows of their own, so VOCO selects back there by as many characters as it
  pasted and comes back with as many the other way.
  - Never copy there with nothing selected: Kate then copies the line and takes the
    caret to its start.
  - One step is one character only in plain text, so a combining mark or an emoji
    in the dictation refuses.
  - Coming back that way selects text where the keys back had gone nowhere, or
    fewer steps than the keys forth: at the text's very start, all that the
    dictation is long, which the next dictation then replaced. So there, and in
    Qt's own fields, VOCO asks for one character first (`starts_unselected`),
    `at_the_start` lets go of what that selected, and a run comes back by as many
    characters as it copied (`come_back`).
  - A Qt password field answers neither: a step back and Right leave nothing
    selected in it. With the caret before all of it, the caret ends up behind the
    first character.
  - LibreOffice's windows share one process: a window that doesn't say it is
    Writer's refuses, since it may be a spreadsheet.
- Never leave a page selected while VOCO waits: a key pressed then replaces it.
  A page is selected, copied and let go of in one run of keys, and each keyboard
  sends a run as one piece that no other key can come within (`chord_keys.rs`):
  one write to uinput or the Wayland socket, or requests to an X server held
  meanwhile. At most `BURST` keys go in one: the kernel drops every event of a
  reader more than 64 behind.
- Only the words about to be written again stay selected while VOCO waits. A key
  that takes them after they were copied is put right by the paste. Before that,
  in the wait of `FOLLOWS`, `mend` writes them again after what was typed, and
  never calls that fixed. It writes only where the text says where they go, since
  the person may have clicked elsewhere meanwhile:
  - What stood before the words shows, at least `SHOWN` characters of it or all
    there was, then at most four typed ones, and nothing of the words after the
    caret.
  - Words that would fit at two places stay out, and so does what VOCO can't have
    had selected where nothing was typed: the person deleted that.
  - A field with nothing but the typed characters may be another one, so it is
    mended only within `SOON` of VOCO reading its words there.
  - Anything less clear stays, and undo brings the words back.
- Use the clipboard, never the primary selection. Chromium puts a password's own
  letters there when keys select them, and Firefox puts nothing there for a
  selection made with Page Up. Ctrl+Insert copies nothing from a password field
  in either.
- With nothing selected, most apps copy nothing, but Monaco, VS Code and
  CodeMirror copy the whole line, and Quill an empty text. So a first copy that
  holds the dictation may be no selection of the person's. Two other things look
  the same:
  - A terminal on a page where the person selected the dictation copies it again
    and again. A question that copies exactly what copied before it therefore
    proves nothing and refuses: before, the program inside got Right and
    Ctrl+Shift+Left. The first bare copy gets `FIRST_ANSWER` for this alone. A
    page that takes longer than that to copy can't be told from a field.
    CodeMirror 6 copies its line without the break, so a text of that one line
    refuses with it.
  - A spreadsheet on a page copies its chosen cell, and the column above it ends
    with the dictation as a text would. One step back selects one character in a
    text and another cell there (`moves_by_characters`).
- In a one-line `<input>`, Chromium selects with seven chords, and xterm.js sends
  each of them to its program ([every key tried](../../research/fix-more-apps-2026-12/README.md#one-line-fields)).
  So no chord can ask that field, and it refuses.
- Pages may give Shift+Page Up a meaning of their own: Discord does, and editors
  that draw on a canvas mostly ignore it. Those refuse. Never add a chord for
  them that a terminal on a page passes on.
- Every question starts from a marker VOCO put on the clipboard, so an answer is
  never what was there before.
- After the paste the new words stay on the clipboard for the first look, unless
  the app has asked for them: an app that reads its paste late got the old words
  again when they were there already. From the second look on the marker is the
  old words, so a paste later still writes them back as they were.
- Before the text counts as fixed, the old words must no longer copy, and the
  text before the caret must end with the fixed text after the same beginning.
  Then look once more (`still_there`) at the last word: only a keyboard that lets
  a key into a run could have lost the page the question held. That look writes
  nothing. A paste there, to restore one character, went to where the person had
  clicked by then.
- Slate and CKEditor follow the page's selection a moment later (`FOLLOWS`). A
  copy in the same run as the keys that select may read an earlier selection, and
  a paste then replaces more than was read: "the beach pier". So the words to
  change are selected in one run, and copied in another after that wait. Only the
  question, which must let go at once, copies in its own run, and it changes
  nothing.
- On a busy machine such an editor may copy nothing in that run. Never hold the
  page longer for it: VOCO asks again with `COPIES` copies in the run, which gives
  the editor its time while no key can come between. Where one of those shows
  something else than the dictation, a key may have taken the page the first one
  held, so VOCO says it is moved only where a part of the dictation shows.
  The run that goes back to the caret has the same copies before Right: Slate
  takes Right itself, by its own selection, and with text after the caret went to
  that text's end in 11 of 36 tries without them and in none of 36 with four.
- An app works through VOCO's keys in order, but may do it late, and it reads the
  clipboard only when it gets to a paste. So what copies now may answer an earlier
  question, and a paste may read what VOCO put there since. No text may be lost or
  written twice however late it is:
  - Every answer is checked against what its question can show, by its length
    where the question selected so many characters, and `read_past` passes over
    what an earlier copy may still bring, such as the question's page. While such
    an answer shows, the app is behind, and the wait starts again.
  - The first answer that shows the dictation may be an editor's line, copied late,
    or the text after the caret, which the question before left selected and
    CKEditor still copies. Where a question went unanswered, the app is slow or a
    line break ends the copy, VOCO copies again with no key between: what is
    selected copies each time, and late copies run out.
  - The words to change must copy as nothing else could. Where they are all of the
    text, its page and an editor's line copy the same, so VOCO selects and copies
    them without their first character before it takes that along.
  - After a selection was corrected, or a copy went unanswered, the words must
    copy twice: the first may be a selection from before.
  - After a paste no key goes out until the app has asked for its text
    (`Field::paste`, `last_paste_taken`), for up to 5 s: GTK asks and goes on,
    and carries out keys that come before the text first. In LibreOffice Writer
    the words then went in elsewhere, or over what those keys had selected. An app
    that hasn't asked by then gets no more keys. With `wl-copy`, or Fedora's
    xclip, nothing tells, and 150 ms must do.
  - Until the text shows that a paste came, whatever VOCO puts on the clipboard
    must do no harm when that paste reads it (`Field::pending`): the old words, or
    the text's end with one space more. A fix that ends then leaves that there,
    never the whole dictation, which would be written a second time inside the
    first.
  - Unanswered copies are counted (`owed`), and in Kate and Writer VOCO asks as
    many times again before it believes an answer. Never undo a selection on one
    that may be late, nor mend: Shift+Right there selected the text after the
    caret, and the next dictation replaced it.
  - A refusal says the text is as it was. A key the person presses while the app
    is behind may replace a page a question had selected, so in a slow app that
    left a question unanswered VOCO looks again, also at what follows the caret
    (`anything_follows`), and says it isn't sure where that is gone. Where the
    text shows whole, say what it is: "not sure" on every busy machine is wrong.
    An app that empties the clipboard with nothing selected (`empties`) answers
    always, so silence is no answer there. One that answered nothing at all looks
    like a password field or a terminal and refuses: what such a key took then
    can't be known.
  - `whatever_comes_late_no_wrong_text_is_called_right` draws the app, the delays
    of its keys, copies and pastes, the caret and a key's moment at random. When
    you change this code, raise its count to a million and change its seed too.
- How long an answer may take follows the slowest one so far (`pace`), whatever
  it held, and how long VOCO's own copies take (`putting`), which says that the
  machine is slow before the app has answered at all: a fixed time long enough
  for a busy machine would slow every refusal.
- Select the words by characters where the text is plain, in the run that lets go
  of what the question left selected: what a word is differs between browsers.
- Quill in Chromium leaves a last space it doesn't draw out of a copy and stands
  before it, so VOCO pastes the space again (`write_the_end`), only where a copy
  showed that the space was missing.
- KWin takes up to 0.4 s to let each new Wayland client in, and a fix asks for its
  window a dozen times, so `focused_window.rs` keeps one connection for a fix and
  opens it at the key press (`fix::prepare`).
- Each run asks first whether the same window still has the keys, the screen is
  unlocked and no modifier is held, and the last two again before each chord
  where the keyboard can say.
- What a run leaves behind: where nothing answers, as in a password field, the
  selection the person had is gone, and with text after the caret that text is
  selected instead. Never "repair" that with Right: nothing says it isn't a
  terminal. Where the field did copy what follows the caret, `unselect_what_follows`
  lets go of it with the question's own keys.

## Whether an app shares its text

- Browsers keep a page's text to themselves until a client asks. A fix listens
  for `window:activate`, without which Chromium and Electron don't say which
  window is active, and asks the active Chromium window, no other, for its
  attributes, which makes it build its pages' trees and keep them until it
  closes. That starts at the key press (`fix::prepare`), since a long page takes
  seconds.
- A page that has built nothing yet is `blank` and gets `PAGE_DEADLINE`, since a
  long one takes seconds; a page that shows its parts and no field gets
  `TREE_DEADLINE`.
- That works only where the app started with `QT_ACCESSIBILITY=1`, which Debian
  and Ubuntu set in every login, or with `org.a11y.Status` IsEnabled on. Firefox
  needs IsEnabled, or its own `accessibility.force_disabled` at -1. Nothing else
  starts either's: they ask only an environment variable, IsEnabled and GNOME's
  toolkit-accessibility key. Chromium asks when it starts, and Firefox also when
  the person comes back to its window; either goes on sharing, once it does,
  until it is closed.
- In a Wayland session Qt apps, KDE's among them, hide their text unless
  IsEnabled is on: Qt 6.4 reads it once, as the app starts, Qt 6.12 also while
  it runs, and Qt 5.15 mostly fails to follow it. In an X11 session the
  accessibility bus puts its address on the root window, and Qt 5 and Qt 6.12
  apps show their text unasked; Qt 6.4 apps don't.
- IsEnabled is off by default on GNOME and Plasma. VOCO changes it only when the
  person moves **Fix text in more apps** (`text_sharing.rs`), never on its own,
  never off under a screen reader, and never an app's own setting. at-spi2-core
  keeps it in GNOME's `toolkit-accessibility` key, so it lasts past the login.
- Where no window says it is active a fix refuses with `NotShared`, and where one
  does and shows no field, as Firefox's first does, with `NoField`; while the
  switch is off, both name it.
- Settings says one thing under the switch at a time: a second line stood below
  the window's edge, unseen, when it told the person to open their apps again.
- The snap has no switch and refuses every fix before it listens: snapd's
  `desktop-legacy` interface lets it reach the accessibility bus and each app's
  root object, but not a window's state, a field's text or a change to it. That
  is from snapd's rules; no real snapd has measured it.

## Browsers

- A focused field in a Chromium page is no proof that it has the keys: it says
  it is focused while another window, the address bar or the find bar has them.
  Keep both the active-window check and `focus_elsewhere`, before the change and
  again between the copy and the keys.
- Never ask Chromium for the children of an object with many: its answer takes
  quadratic time on the thread that draws its windows, even after VOCO's call
  has timed out. In a page, follow the caret (`at_caret`).
- A dictation ends in a space, which Chromium leaves out of the text it tells
  where a line's spaces are kept and the last isn't drawn, as in Quill, Slack's
  editor (`as_shown`). It clamps every offset before that space, so the fix
  pastes the words through the end of the dictation with a space of its own: the
  caret then stands where the next dictation belongs, and the old space, unseen,
  stays after it. An editor may drop that space instead: the paste brings it
  back, and the text counts as fixed with or without it. Test with text as a
  dictation leaves it, in pieces and with that space (the harnesses' `dictated`
  case).
- Chromium reads a selection back wrong after an emoji, by a rule
  `names_selection` inverts with proof. Never accept another unit or a selection
  that is merely near: that pasted one character off in the research.
- Firefox gets the select-and-paste rung with SetSelection: its AddSelection
  leaves the caret as a second range, and a rich editor then replaces the wrong
  text.
- A web editor may focus a hidden input a few pixels in size and draw its text
  elsewhere: Monaco, Ace, CodeMirror 5 and xterm.js do. `typed_in` refuses
  those, xterm.js as a terminal; CodeMirror 5's is wide in Chromium and refuses
  since it reads back empty. It asks for the size alone: asking for a
  character's place switches on more of Chromium's accessibility, which Electron
  apps react to.
- Monaco before it used `EditContext`, still on many pages, draws its copy one
  pixel wide at its own caret. The copy's place then says what the editor heard,
  but not which character it is at: `Mirror::follow` makes the editor go to the
  words' start, their end and back before it trusts the selection. An editor that
  wraps its lines keeps the copy in one place and refuses, and so does a copy of
  `SLIVER_CHARS`, which moves its text along with the caret.
- MarkText takes its caret from the keys pressed in it, so a paste goes in at the
  old caret whatever is selected: `typed_in` refuses it by its editor's id.
- A page's paragraph may end in a line break that is never drawn and that the
  editor drops or adds with a change: `read` leaves it out unless the caret is
  after it.
- VS Code's editor with `editor.accessibilitySupport` on, class
  `native-edit-context`, shows a copy of its text and follows a selection made
  there, but passes over one made within 100 ms of its own writing. The copy
  reads as selected either way, and a paste then goes in at the editor's own
  caret, and one the paste left in the middle of the text stays there. So
  `Mirror` takes a selection or a caret only once the status bar
  (`status.editor.selection`) says the editor has it, and refuses without that
  bar. EditableText does nothing there.
- A rich editor may replace the paragraph a paste lands in, so `settle` finds it
  again at the caret before it reads it back, and `edit_text` puts the new words
  in the paragraph it found, never in the one that is gone.

## Other toolkits

- Qt fields always take the select-and-paste rung, and so do Firefox's and a
  field that names no toolkit (`edits_through_interface`). Qt's EditableText
  sets a line edit's text anew, which clears its undo history and sends no
  `textEdited`, and a paste is one undo step where EditableText takes two.
  Firefox's answers that it made the change and makes none.
- Never list the children of a list or table with more than a thousand: a
  LibreOffice Calc sheet has two billion, and listing them froze LibreOffice
  (`children_to_search`).
- GTK 4 tells the interface nothing when an ordinary entry hides its text, so
  VOCO refuses its password entry but can't refuse that one.
- A WebKitGTK page edited as a whole, as Evolution's mails are, has the focus on
  its document, which has no text, and in WebKitGTK 2.52 its parts don't say
  they can be edited: `text_of_page` takes the one with the caret, and only when
  its text attributes say `editable`.
- Fields no accessibility client can see: the search in GNOME Files 46, whose
  entry offers no text, LibreOffice's find toolbar (its Find and Replace dialog
  works) and AbiWord's page. They refuse.

## Proof

[Fix suites](../../docs/testing/README.md#fix-suites) says what each harness
covers and needs, and how to run one field or case of it.

- `fix_field_tests.rs` and `fix_keys_tests.rs` run in every `cargo test`,
  against a scripted app that fails, lies, hangs, types or loses the focus at a
  chosen call: add the moment there first, then prove it in the real app.
- `VOCO_FIX_KEYS=1` lets the browser and native harnesses ask with keys too, and
  `test-fix-text-terminals.py` shows what that does to terminals.
- Report each platform and accessibility condition apart: a pass under one, such
  as with IsEnabled on, is never a pass by default, and a safe refusal counts as
  a refusal, never a pass.
- Never read a browser through AT-SPI in a harness, since a reader can be what
  wakes it: the page reports itself. Never kill VS Code in one: GNOME Shell 46
  crashed.
