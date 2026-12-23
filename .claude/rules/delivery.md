---
paths:
  - "apps/desktop/src-tauri/src/{insertion,selection_owner,wayland_clipboard}.rs"
  - "apps/desktop/src-tauri/src/browser_*.rs"
  - "apps/desktop/src-tauri/src/bin/voco-browser-host.rs"
  - "apps/desktop/src/lib/{dictationStream,dictationRecording,dictationSession,browserStreamDelivery}*.ts"
  - "apps/desktop/src/hooks/useDictation*.ts"
  - "integrations/chromium/**"
  - "scripts/test-application-delivery.*"
  - "scripts/test-browser-delivery.mjs"
---

# Delivery

What VOCO types, when, and what happens when it can't. Which keyboard sends the
keys is in [paste keys](paste-keys.md), and the screen lock is in
[session and lock](session-lock.md).

## The paste

- Each chunk pastes into whatever has keyboard focus when it is ready. There is
  no destination token, focus probe, terminal detection or per-app route.
  Desktop setup checks the paste prerequisites, never a caret or an app.
- Copy CLIPBOARD, then PRIMARY (best effort; a failure only warns; on GNOME
  Wayland PRIMARY goes first, as the next rule says), then send one
  Shift+Insert: toolkits paste CLIPBOARD and terminals paste PRIMARY.
  - Spaces travel inside pasted text, never as a key or at a paste's edge:
    Chromium's address bar strips the spaces around pasted text, and its
    rich-text fields turn a space pasted alone into a no-break space. So each
    live desktop paste ends between two graphemes without whitespace
    (`desktopChunk`, with one `Intl.Segmenter`, so a letter keeps its combining
    marks) and the rest waits for the next hypothesis.
  - After 0.75 s of audio with no new hypothesis (`QUIET_RELEASE_S`, above
    recognition's usual gaps), the held text goes out through `deliver()`, but
    not a trailing space and never after Stop or cancel; the next words then
    begin with their space, pasted alone, which the address bar keeps, so a
    rich-text field gets at most one no-break space after each pause.
  - The final text, which nothing extends, goes out whole after such a space.
  - Browser field delivery appends exactly, but a trailing space waits for the
    words it joins: the extension refuses a url field left with one.
  - ASCII controls become spaces. Never send Enter and never restore the
    previous clipboard.

## Time for the app to read

- Give the app time to read a paste before the next copy replaces it. On GNOME
  Wayland (`selection_owner.rs`) each copy runs xclip in the foreground with
  `-verbose`, which reports every request it answers except TARGETS, and keeps
  the selection until the next copy.
  - A helper outlives VOCO holding the text, as a forked xclip does: the pipe it
    reports on always has a reader, the helper itself, which holds a read end as
    the standard output xclip never uses, so a report written after VOCO has
    gone can't kill it, and the write end never blocks.
  - Never give a helper a step between fork and exec, such as ignoring the
    signal there: the standard library then forks all of VOCO for each helper
    instead of spawning it, about 10 ms a paste.
  - A helper reports owning its selection just before the X server gets its
    request, and until the server has it an app pastes the previous copy. So
    before the keys VOCO waits up to 100 ms for Mutter's clipboard manager,
    which reads each new CLIPBOARD once through the server: the new helper
    answering it proves the switch. Nothing reads PRIMARY that way, so PRIMARY
    is copied first and its request is usually out well before CLIPBOARD's, but
    that isn't proof. Without the read in time the keys go anyway.
  - A CLIPBOARD helper that never starts is a `no-mutation` failure whose error
    says when PRIMARY already holds the text.
  - The keyboard that sends the keys reports when its Insert press went out.
    When Mutter's read is in by the Insert press, the next answer after the
    press, on either selection, is the app's read: the paste ends there, or
    300 ms after the press with none, and then the next copy waits for it until
    1 s after the press (`LATE_READ`). A read before it, during the wait for a
    young keyboard or the gap after Shift, never counts.
  - Otherwise, and with wl-copy, the next copy waits until 150 ms after the
    keys.
  - Where VOCO holds the clipboard itself, below, it then waits for the first
    request since the keys were started, as long as on X11,
    and no longer once another program has taken the clipboard, as a clipboard
    manager may: that one answers the app, and VOCO never hears. Without that
    wait an app that stalled for 0.3 s lost one piece and typed the next twice.
  - On X11 the copies run the same foreground xclip, CLIPBOARD first, but
    nothing there reads each new CLIPBOARD once, so a clipboard manager's read
    can't be told from the app's and a read only ever lengthens the wait: the
    next copy waits 150 ms after the keys and then for the first request a
    helper answers since the keys were started, at most 1 s after that. An
    app that reads later than 150 ms would otherwise paste the next copy's text.
    Helpers that lost their selection hold back nothing.
  - A read is not proof of insertion, and never changes a paste's outcome.
  - All of that is xclip 0.13 as released, which Ubuntu and Debian ship. Fedora
    builds xclip from later source, which never says it waits for request number
    1, the line 0.13 prints before any request arrives, and counts TARGETS
    queries as answered requests. So a helper owns its selection once it says it
    waits for selection requests, as both do, and only one that then names
    request 1 tells of reads. Another's answers still prove the X server has the
    new owner, but none is taken for a read: each of its pastes is followed by
    the 150 ms wait alone, on GNOME Wayland and on X11. Waiting for request 1
    from an xclip that never names it timed out every copy after 5 s, and
    nothing was typed on Fedora.
- On Hyprland, Sway and KDE Plasma from 6.4, VOCO holds and reads the clipboard
  itself (`wayland_clipboard.rs`), through wlroots' data-control protocol or its
  successor `ext_data_control_v1`, and runs neither `wl-copy` nor `wl-paste`.
  - `wl-copy` doesn't say when an app has read the text. And Plasma from 6.4
    offers the successor only, which wl-clipboard knows from 2.3: an earlier one,
    as Ubuntu 26.04's, opens a window for each copy and each read and takes the
    focus, so VOCO's keys went to that window, and the field lost its selection.
  - KWin before 6.4 keeps `wl-copy` (`PLASMA`): it takes 0.1 s over each new
    connection and more the larger the program is, and VOCO opens one for each
    copy. A piece took 0.7 s there, and a fix 6 s. GNOME has neither protocol.
  - The text stays only while VOCO runs, so a clean exit and a signal hand it to
    `wl-copy` (`leave_the_clipboard`), where that knows the protocol. On Plasma
    from 6.4 only the desktop's own clipboard keeps it, and nothing does after a
    crash.

## Waiting for modifiers

- Wayland paste keys are raw key events, so wait at most 1.5 s for the
  shortcut's modifiers to be released (evdev, else the companion's modifier
  check, else KWin's: [paste keys](paste-keys.md)).
  - Unknown state doesn't block; a timeout sends no keys.
  - Outside the snap, where neither answers, a desktop shortcut's
    `voco --toggle` is all VOCO learns of the keys, a press and no release: its
    modifier counts as held for 400 ms after the last call, a held key's repeats
    included (`COMMAND_MODIFIER_GRACE`). Stop's last words go out about 300 ms
    after the press, and under a Super still down they were Super+Shift+Insert,
    which pastes nothing, while VOCO counted them as typed. A modifier held
    longer than that still loses that paste, which a key bound without one
    can't, except where the compositor sends the keys or KWin says what is held
    ([paste keys](paste-keys.md)).
  - On X11 the passive grab takes every key while the chord is held, so a paste
    waits for its release, at most 1.5 s after the press.
  - In the snap's portal session, GNOME's keyboard connection
    ([paste keys](paste-keys.md)) reports from GNOME 50 which modifiers are
    down, and the same 1.5 s wait sends no keys while Shift, Control, Alt, Super
    or AltGr is: keys sent under Super or Alt make another chord, which pastes
    nothing.
  - Until GNOME reports them, which GNOME 46 never does, VOCO can't read
    modifiers there, and the snap's shortcut, a GNOME keyboard shortcut, reports
    no release of either key: its press reaches the snap as a `Toggle` call over
    D-Bus, within a few milliseconds and again at GNOME's own timing for each
    repeat while the chord is held. With no repeat the letter came up within the
    repeat delay, and the modifier, which people often let go of a moment after
    the letter, gets 400 ms after that, so a paste waits the repeat delay plus
    400 ms after the last call, 900 ms by default, or 400 ms when the keyboard
    doesn't repeat; then the chord reads as unknown and holds back no paste.
  - After a `voco --toggle` in the snap, which that shortcut falls back to and
    which is a snap launch of about 150 ms, a paste waits 400 ms, or the repeat
    delay plus 400 ms when it is longer, after the last one, its repeats
    included.
  - An X11 paste also waits, at most 1.5 s, while the X server's pointer state
    holds Shift, Control, Alt, Super or AltGr: VOCO's Shift under a shortcut
    being pressed makes it another chord, which neither IBus nor the grab takes,
    and the press is lost.

## Refusals and failures

- The paste check opens `/dev/uinput`; it never creates the device, sends keys
  or starts a process. The evdev listener ignores the virtual keyboard by name
  (and another tool's `ydotoold virtual device`), so its keys never count as the
  shortcut or a held modifier.
- Start is refused while paste is unavailable, and when `VOCO_DESKTOP_PASTE=0`
  or `VOCO_DESKTOP_STREAM=0` is set.
- Only a `no-mutation` failure, which typed nothing, keeps its text pending for
  the next chunk, a quiet release, or Stop's bounded retries (three, 250 ms
  apart). A rejected or uncertain paste stops automatic delivery; recognition
  keeps running until Stop. A paste rejection keeps microphone readiness; only a
  capture failure clears it.

## Stop

- Stop copies the undelivered remainder, what waited included, with
  `copy_desktop_text`, then notifies. It never replays that text as keys. If the
  copy fails too, `keep_crash_journal` moves the text into Review; only if the
  journal can't keep it does Stop report an interruption. A Chromium exact-field
  session whose field stopped taking text ends the same way.
- A recognition failure ends the dictation as a Stop does, and only then is
  reported. What the pushes had returned before it is final, so the part still
  untyped, at least the letter each live paste holds back, goes out first as the
  final text does, without its trailing space; what can't be pasted is copied,
  or kept in Review, as above. Words recognition revised are the exception: they
  stay untyped and uncopied. An answer that arrives after the failure adds no
  words.
- When a desktop dictation's whole final text went out, with no cancel or failed
  or uncertain paste, and it ends a sentence (`endsSentence`: . ? ! or …,
  perhaps before closing quotes or brackets), Stop pastes one space on its own
  after it, through the same desktop paste, so the next dictation or typing
  starts apart. Never in a browser field, the voice test or Say it. It passes no
  correlation, so it reaches no hypothesis and no quality record; only
  `dictation_desktop_stop_space_dispatched` or `_failed` traces it. A failed
  space loses no words, so Stop says nothing and copies nothing.

## Browser fields

- Closing or navigating an enabled browser tab, or losing its native connection,
  stops that tab's recording. Field focus loss revokes delivery but keeps the
  session's explicit Stop; stale tokens can't stop a newer session. VOCO stops
  waiting for an append's receipt when its field is revoked or after 2 s, and
  reports that delivery uncertain. The browser may still answer it: that one
  late receipt is expected and changes nothing, for each of up to eight such
  requests at once, where any other receipt without a request ends the
  connection.
