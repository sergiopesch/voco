---
paths:
  - "apps/desktop/src-tauri/src/{lib,shortcut_arbitration,shortcut_chord,shortcut_readiness,gnome_shortcut,gnome_custom_shortcut,hotkey_state,hotkey_trace,trigger_socket,command_binding,ibus_shortcut}.rs"
  - "apps/desktop/src-tauri/resources/voco_ibus_*.py"
  - "apps/desktop/src/lib/{shortcutPresentation,dictationTrigger}*.ts"
  - "apps/desktop/src/hooks/useGlobalShortcut.ts"
  - "apps/desktop/src/components/recordedShortcuts.json"
  - "integrations/gnome/*/shortcut.js"
  - "vendor/global-hotkey/**"
---

# Shortcut

Every route a press of the dictation or fix shortcut can take to VOCO, and how
VOCO tells a press from a repeat.

- Toggles are debounced for 120 ms (`TOGGLE_DEBOUNCE_MS`).
- The fix shortcut, Super+Z (`FIX_HOTKEY`), has the dictation shortcut's routes
  but the IBus engine's, each its own: the X11 grab; the companion's grab, with
  a lease apart from the dictation shortcut's (`panel.rs`, `fixAccelerator`);
  passive evdev in any Wayland session outside the snap, whatever the dictation
  shortcut is, silent while the companion's lease is fresh; and `voco --fix` on
  its own socket, which a desktop binds as it binds `voco --toggle`.
  - A held key's repeats are told from presses as `voco --toggle`'s are, apart
    from them, and a `voco --fix` holds pastes back for its modifier as a toggle
    does, since a fix pressed while dictating first types the last words.
  - In the snap on GNOME Wayland the first start after setup is complete adds a
    second custom shortcut, "VOCO fix", once, never over keys something else
    uses, VOCO's own dictation shortcut included, and one removed in GNOME
    Settings stays removed; Reset removes both entries.
  - A dictation shortcut on the same keys takes them, and gives them back when
    it moves (`fix_has_its_keys`).
  - Two routes that report one press within 300 ms (`FIX_DEBOUNCE_MS`) make one
    fix.
  - It never starts anything behind a lock, and a press before the renderer is
    ready is dropped, not queued.
- The presets (`Preset` in `lib.rs`, in the tray's order) are Super+X, the
  default for a new setup and for a reset or repair, then Alt+D and Alt+Shift+D;
  any other valid chord is custom.
  - Never migrate a saved shortcut.
  - The companion's grab and GNOME's keyboard shortcuts take only the chord's
    letter, so the focused app sees its modifier pressed and released alone. A
    lone Alt opens the menu bar in Firefox, Thunderbird, LibreOffice and VS
    Code, and the menu swallows the pastes that follow, so the default never
    pairs Alt with a letter.
  - Passive evdev and the IBus engine match the shortcut with exactly its own
    modifiers held, on any keyboard: Super+X never with Alt, Control or Shift,
    Alt+D never with Super or Shift.
- Settings' Change shortcut opens the editor already recording, and the keys
  pressed next are saved at once, with no second step. Escape leaves recording
  for the field, where a shortcut can be typed and applied, and Tab leaves the
  field as it always does. WebKitGTK reports the Super key only as a key of its
  own, never as a modifier of the keys pressed with it, so the recorder counts
  Super as held from that key's press to its release. A save the shortcut's
  route refuses says why and keeps the editor open.

## The companion's grab

- The companion grabs the configured preset, Super+X, Alt+D or Alt+Shift+D, at
  every status, idle included; each press sends `Action('shortcut', '')`.
  `ReserveShortcut` holds a 2.5 s lease for the exact `shortcutAccelerator` that
  only the authenticated Shell can renew, about once a second. While it is
  fresh, passive evdev ignores the chord and the action toggles through the
  `gnome_panel` backend; otherwise the action is refused and evdev toggles.
  Release the grab on rejection, disconnect or disable; late replies about an
  earlier grab never act on a newer one.
- The GNOME Wayland companion is recommended, not required. Without it the
  focused app also receives the chord (on Alt+D browsers focus the address bar
  and terminals delete a word; few apps act on Super+X), and an evdev toggle
  while the chord leaks sends one notification per launch with the panel remedy,
  which Settings also shows.
  - When no keyboard is readable and neither the panel nor IBus takes the chord,
    it does nothing at all: 20 s after the listener starts, VOCO notifies once
    with the same remedy, and setup's last screen and Settings say the shortcut
    doesn't reach VOCO yet, never that it also reaches the app.
  - After a fresh package install on GNOME that lasts until the next sign-in
    loads the panel, so setup's last screen puts Done before the sign-in and
    names the shortcut for afterwards.
  - Where no panel can load, on another desktop or an unsupported GNOME, only
    the desktop's own binding of `voco --toggle` reaches VOCO: the remedy names
    no other shortcut, the last screen no keys, and the first toggle that
    arrives by the command is noted beside the config (`command_binding.rs`).
    With that note VOCO no longer says the shortcut can't reach it, which it
    otherwise said at every start to someone whose binding works.
  - Reset forgets the note. VOCO never learns which key the desktop bound, so
    there the shortcut's route is `desktop-binding` and the popover and Settings
    name no keys: the saved shortcut isn't what the person presses.
  - Sway and Hyprland have no keyboard settings, so wherever VOCO asks for that
    binding there, it gives the lines for the compositor's configuration, for
    each of the two files Hyprland reads (`bind_step` in `command_binding.rs`
    and `BIND_BY_HAND` in `shortcutPresentation.ts`, the lines of
    `docs/install.md`).
  - Every such text gives all of a file's lines, the one with Shift included: a
    person who adds only the first can't stop a dictation with a press that
    lands while VOCO holds Shift.
  - The installer names no shortcut there and no line, which its terminal would
    cut in two: it says to bind a key and that setup shows what to add.

## X11

- On X11 the shortcut is grabbed on the root window and on every child of it,
  and the actor follows windows as they become children of the root or leave it
  for a frame. A window manager that keeps a modifier key, as Mutter keeps Super
  for the overview, replays the keys pressed under it, and the X server delivers
  a replayed key ignoring grabs on the root: with the root grab alone, Super+X
  did nothing in GNOME's X11 session and its x reached the app. Only the root
  grab decides whether a registration succeeded; the others' errors are ignored,
  and unregistering removes them all. The full-app `super-key` case covers it
  with a stand-in that keeps Super the same way.

## IBus

- A completed IBus decision differs from a poll in flight. Consuming X11
  callbacks go through the debounce; passive evdev keeps its duplicate guard.
  The listener posts fallback arbitration only when the config revision or the
  decision changes, otherwise once a second, and the main-thread closure
  re-checks its inputs.
- The IBus lease never outlives VOCO's channel to the engine. Closing that
  channel disarms the engine at once, so `close_ibus_channel` ends the lease
  with it and, on X11, registers VOCO's grab again before it returns; a poll
  that went out before the close renews nothing. VOCO closes the channel when it
  sees the web process gone and at each page load, so a press while the window
  loads waits for the next renderer. Left to run out, the lease kept the grab
  away for up to a second in which the engine took no chord either.
- IBus protocol 6 is shortcut-only; older helpers must reconnect after an
  upgrade. Never restore text mutation there.

## `voco --toggle` and desktop bindings

- `voco --toggle` connects once to the owner-only socket. Don't add retries or
  launch/focus side effects; it doesn't prove a compositor binding exists.
  Document modifier-independent Hyprland bindings, or explicitly checked
  Ctrl/Shift variants on other compositors, and never silently overwrite desktop
  shortcuts.
- Outside the snap, a desktop shortcut runs `voco --toggle` for the press and
  again for each repeat while its key is held, within a few milliseconds each,
  and reports no release.
  - VOCO can't read every desktop's repeat delay, so it tells a repeat by what
    follows (`CommandCalls` in `shortcut_arbitration.rs`): a call within 150 ms
    of the last is a repeat; one after 2 s of silence is a press and toggles at
    once; one in between is a press or a held key's first repeat, and toggles
    150 ms later unless a repeat follows it.
  - So one key toggles once however long it is held, and only a press within 2 s
    of the last call waits those 150 ms.
  - A press is taken for a repeat only within 150 ms of a held key's last one: a
    repeat can run that late on a busy desktop, and one taken for a press would
    start or stop a dictation by itself, where a press lost that way is pressed
    again. The full-app `held-command` case covers it.

## The snap's GNOME shortcut

- In the snap on GNOME Wayland, GNOME's own keyboard shortcuts hold the shortcut
  (`gnome_shortcut.rs`): one custom shortcut named VOCO with the saved chord
  (`<Super>x` for Super+X), which GNOME grabs.
  - GNOME's keyboard shortcuts ask nobody. Setup adds VOCO's by itself, and a
    saved change of shortcut, from Settings' editor, the tray's presets or
    setup, moves it to the new keys first, adding it where GNOME lists none.
  - It is added or moved only when neither GNOME's window shortcuts nor another
    custom shortcut uses the keys: otherwise the change is refused with what
    uses them, nothing is saved, and no other shortcut is ever changed.
  - VOCO notes beside the config that it added its entry, and a start adds none
    after that: one removed in GNOME Settings stays removed until the person
    chooses Settings' Add button or changes the shortcut.
  - GNOME Settings, under Keyboard, changes its keys too: once setup is complete
    VOCO saves the keys GNOME holds as its shortcut when it can take them, at a
    start and whenever they change, so its labels name the keys GNOME listens
    for.
  - Reset removes VOCO's entry and only it.
  - GNOME's schema for those keys isn't in the snap's runtime, so the snap
    carries one with the same IDs, paths and types (`packaging/snap/schemas`).
- That shortcut's command calls the running VOCO's
  `com.sergiopesch.voco.Panel1.Toggle` with `dbus-send` and waits for the
  answer, and only where that fails runs `voco --toggle`: a system without
  `dbus-send`, or a VOCO from before `Toggle` after a revert.
  - A start gives a shortcut an earlier VOCO added, whose command was
    `voco --toggle` alone, this command, and touches nothing else of it.
  - GNOME runs the command for the press and again for each repeat while the
    chord is held, about every 30 ms after the keyboard's repeat delay, and
    reports no release of either key.
  - A `Toggle` call is therefore told from a press by GNOME's repeat timing:
    after a press, a call within 100 ms of one repeat delay later is its first
    repeat and one at once is the same press, which leaves that first repeat due
    from the press itself, and so is each call that follows the last as closely:
    a repeat that came outside its window reads as a press and toggles, and the
    train behind it never toggles again; after a repeat, a call sooner than a
    first repeat could come is the next. Any other is a press, and VOCO answers
    the call whatever it did, so a repeat never falls back.
  - That timing alone can't tell a second press that comes about one repeat
    delay after the first. While a dictation's typing session is open, GNOME's
    keyboard connection says from GNOME 50 whether every modifier was up since
    the last call, and one that was makes the call a press whatever its timing:
    a dictation stopped half a second after it started still stops.
  - Where the keyboard doesn't repeat, every call is a press: no repeat can
    come, and this route reports no release that would end a held one.
  - In the snap a `voco --toggle` within the keyboard's repeat delay plus 400 ms
    of the last one is a repeat and toggles nothing: each is a snap launch, so
    repeats arrive late and unevenly.
  - VOCO reads GNOME's repeat setting at startup and follows its changes: a
    repeat that came when an earlier delay said none could would be taken for a
    second press.
- VOCO before 2026.0.73 added the snap's shortcut only from a button its setup
  didn't wait for, and from 2026.0.70 held it on GNOME 48 and later through
  GNOME's GlobalShortcuts portal, which shows GNOME's dialog for every new set
  of keys. So a start whose setup is complete, and that finds neither VOCO's
  note nor an entry of VOCO's in GNOME's keyboard shortcuts, adds one for the
  saved chord, once, and deletes that VOCO's records; with the keys taken it
  notifies with what uses them, and the next start tries again. On GNOME 46 that
  VOCO recorded the custom shortcut it added: where GNOME lists none now, the
  person removed it, and the start only notes that. VOCO binds nothing through
  the portal.
