---
paths:
  - "apps/desktop/src-tauri/src/{gnome_shortcut,gnome_custom_shortcut}.rs"
  - "packaging/snap/schemas/**"
---

# The snap's shortcut

VOCO's entry in GNOME's keyboard shortcuts, the snap's only route on GNOME
Wayland without the companion. The other routes are in [shortcut](shortcut.md),
and how long a paste waits for its modifier is in
[delivery](delivery.md#waiting-for-modifiers).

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
