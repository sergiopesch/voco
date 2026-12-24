---
paths:
  - "apps/desktop/src-tauri/src/{lib,shortcut_arbitration,shortcut_chord,shortcut_readiness,hotkey_state,hotkey_trace,trigger_socket,command_binding,ibus_shortcut,kde_shortcut}.rs"
  - "apps/desktop/src-tauri/resources/voco_ibus_*.py"
  - "apps/desktop/src/lib/{shortcutPresentation,dictationTrigger}*.ts"
  - "apps/desktop/src/hooks/useGlobalShortcut.ts"
  - "apps/desktop/src/components/recordedShortcuts.json"
  - "integrations/gnome/*/shortcut.js"
  - "vendor/global-hotkey/**"
---

# Shortcut

Every route a press of the dictation or fix shortcut can take to VOCO, and how
VOCO tells a press from a repeat. The snap's route through GNOME's keyboard
shortcuts is in [the snap's shortcut](snap-shortcut.md).

- Toggles are debounced for 120 ms (`TOGGLE_DEBOUNCE_MS`).
- The fix shortcut, Super+Z (`FIX_HOTKEY`), has the dictation shortcut's routes
  but the IBus engine's, each its own: the X11 grab; the companion's grab, with
  a lease apart from the dictation shortcut's (`panel.rs`, `fixAccelerator`);
  KWin on KDE Plasma; passive evdev in any Wayland session outside the snap, whatever the dictation
  shortcut is, silent while the companion's lease is fresh or KWin has the keys; and `voco --fix` on
  its own socket, which a desktop binds as it binds `voco --toggle`.
  - A held key's repeats are told from presses as `voco --toggle`'s are, apart
    from them, and a `voco --fix` holds pastes back for its modifier as a toggle
    does, since a fix pressed while dictating first types the last words.
  - The snap takes no keys for it on any route, since its confinement refuses
    every fix, and a `voco --fix` there says so without listening
    ([fixing text](fixing-text.md#whether-an-app-shares-its-text)).
  - A dictation shortcut on the same keys takes them, and gives them back when
    it moves (`fix_has_its_keys`).
  - GNOME keeps a companion from before version 26 running until the next
    sign-in, and it leaves Super+Z to the app. A companion that has read VOCO's
    state for 10 s and neither held the fix's grab nor said that it is taken is
    one of those (`leaves_the_fix` in `panel.rs`), and VOCO says to sign out.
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

- VOCO's own paste keys hold Shift for 36 ms, and the desktop adds that Shift to
  a chord pressed meanwhile: the grab then didn't match, the press was lost and
  its letter typed into the app. So X11's actor (`under_shift` in
  vendor/global-hotkey) and the companion (`typing()` in `shortcut.js`) hold the
  chord with Shift too, only around a paste, and count it only under VOCO's own
  Shift. `VOCO_FIX_RACE` in `test-fix-gnome.py` presses fast chords as VOCO's
  Shift goes down.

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

## KDE Plasma on Wayland

- KWin holds both shortcuts for VOCO (`kde_shortcut.rs`, KGlobalAccel's D-Bus
  service), any valid chord, and consumes them; evdev then ignores them. X11
  sessions use VOCO's grab, and the snap can't reach the service.
- Ask who has a chord before setting it, and never take one from anything:
  KWin stores a refused chord as none, for good. So an action that comes back
  without keys was cleared by the person in System Settings, and stays off
  until they choose a shortcut in VOCO, the same one included (`choose_again`).
  Keys changed there become VOCO's setting, as GNOME's do for the snap; Settings
  refuses keys something else has.
- VOCO's setting is also the action's default in KWin, which System Settings
  doesn't change: where the two differ at a start, the setting moved in VOCO
  where KWin couldn't hear of it, as in an X11 session, and wins (`moved_in_voco`).
- KWin gives none of VOCO's two actions the other's keys either: keys chosen for dictation
  that the fix has, as its shortcut in System Settings or as its Shift twin,
  leave the fix first, which then takes Super+Z again without that twin.
- Each chord is held with Shift too, for VOCO's own Shift. Plasma returns an
  action's keys in no particular order: `shown` tells the shortcut from its
  Shift twin, or VOCO's setting would become the twin.
- VOCO gives the keys back when it quits (`setInactive`). KWin doesn't notice a
  VOCO that died, so its keys do nothing until VOCO runs again. VOCO's signal
  handler is installed before any other thread starts, since a thread without
  the blocked signals would take a SIGTERM and end VOCO with nothing cleaned up.
- KWin's service can come after VOCO and come back after a crash: each time its
  name appears VOCO asks again.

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
- The grab is on the key that types the letter in the layout in use, and moves
  when the layout changes; without the letter in any layout, as a Russian one
  alone, it is the key that has it on every other keyboard
  (`Layout` in vendor/global-hotkey).
- The X11 actor polls for events again after any request it waits on: the answer
  can bring a press into x11rb's buffer, and the wait sees only the socket. The
  first press after a keyboard change was lost that way until the next X event.
  The full-app `fix` case opens with one.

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
