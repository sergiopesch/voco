---
paths:
  - "apps/desktop/src-tauri/src/{virtual_keyboard,hyprland_keys,wayland_keyboard,wayland_wire,kwin_keystate,x11_keyboard,portal_keys,portal_eis,portal_fixture,panel}.rs"
  - "integrations/gnome/*/paster.js"
  - "packaging/udev/**"
  - "scripts/test-gnome-{panel,portals}*"
  - "scripts/test-sway-keyboard.sh"
---

# Paste keys

Each way VOCO sends Shift+Insert. All of them send only Shift, Insert and their
releases. Clipboard, timing and failure rules are in [delivery](delivery.md).

## The GNOME companion

- On GNOME Wayland, while the companion is attached and GNOME has loaded a
  version that asks VOCO for work, the companion types the paste keys.
  - VOCO never calls the Shell, because a confined VOCO can't: snapd's `dbus`
    slot lets a snap receive from unconfined peers on classic systems, never
    send to them. So the companion keeps one
    `com.sergiopesch.voco.Panel1.NextRequest` call pending and re-arms it as
    soon as VOCO answers. VOCO answers it with each paste, modifier check and
    change of its state, in order, or with nothing after 20 s.
  - For a paste the companion types from inside the Shell with one Clutter
    virtual keyboard per enable: no device to settle, no portal dialog and no
    screen-sharing indicator.
  - It refuses while a modifier is held or another paste is in flight. Otherwise
    it sends Shift, Insert and their releases, 12 ms apart and never another
    key, then reports the Insert press's monotonic time with `PasteDone`; a
    refusal reports its reason with `PasteRefused`.
  - From version 25 it reads the modifiers once more just before Insert, as the
    portal's keyboard does: one that went down under its Shift would make the
    paste another chord that types nothing while VOCO counted the words as
    typed. Shift then comes back up alone and the paste is refused.
  - VOCO accepts a report only from the attached Shell and only for its open
    request. A refusal, a companion that isn't attached, or one without a
    pending request, sent no Insert: `no-mutation` though the clipboard changed,
    its text pending like any other.
  - No report within 1 s, or a gesture cut short when the companion is disabled,
    is uncertain; disabling releases any key it holds.
  - GNOME disables the companion at the lock screen, since its metadata names no
    session modes and `ScreenShield.activate()` pushes `unlock-dialog`. VOCO's
    origin and lock checks still run before the copy and before the request.

## GNOME's RemoteDesktop portal, in the snap

- In the snap on GNOME Wayland without that companion, the keys go through
  GNOME's RemoteDesktop portal (`portal_keys.rs`), in a keyboard-only session
  with `persist_mode` 2 so GNOME asks once.
  - VOCO opens the session when desktop dictation starts and closes it when that
    dictation ends, after Stop's last paste and space, at a lock, when the
    renderer is replaced and at quit; it never holds one while idle.
  - GNOME shows its orange remote-access icon while a session exists, at least
    5 s, and its Stop closes the session: VOCO then stops the dictation as Stop
    does, copying the rest.
  - On GNOME 48 and later, which VOCO tells by the GlobalShortcuts portal that
    came with it and binds nothing through, the session asks for GNOME's
    keyboard connection with `ConnectToEIS` (`portal_eis.rs`, libei's protocol
    through the `reis` crate), as a sender that binds only the keyboard. The
    paste keys go through it, and it carries back which modifiers are down,
    never a key. VOCO types through it only where GNOME reports them, as GNOME
    50 does when the keyboard resumes.
  - A connection GNOME refuses, whose keyboard isn't ready within 2 s, or that
    has reported no modifiers 300 ms after that, isn't asked for again by that
    process: the session, opened again if it had connected, sends its keys with
    the portal's `NotifyKeyboardKeycode`, as on GNOME 46.
  - Either way each paste sends Shift, Insert and their releases, 12 ms apart,
    never another key. Through the keyboard connection it reads the modifiers
    once more just before Insert: one that went down under its Shift, as the
    shortcut's does when it is pressed to stop just as words go out, would make
    the paste another chord that types nothing while VOCO counted the words as
    typed. Shift then comes back up alone, and the paste is `no-mutation` though
    the clipboard changed, its text pending like any other.
  - A paste before the session has started, a session that failed to start, or
    one GNOME closed, typed nothing: `no-mutation`. A key that fails after Shift
    went out is uncertain, and VOCO then releases Shift.
  - Only setup's and Settings' explicit button starts a session without a
    restore token, which shows GNOME's dialog; dictation without a token is
    refused with that remedy. Each Start's new token replaces the saved one.
  - A session that waits for GNOME's dialog, because the user revoked the
    permission, types nothing until the user answers.

## VOCO's uinput keyboard

- Otherwise, outside the snap, Wayland keys go through VOCO's own uinput device,
  "VOCO virtual keyboard" (`virtual_keyboard.rs`). Keep one device per process,
  created at startup and reused for the process lifetime, never one per paste:
  the compositor adds a new device late and could lose its first keys, so a
  device younger than 500 ms waits before its first key.
  - It declares only Shift and Insert and sends each event in its own report,
    12 ms apart.
  - It reads the physical keyboards' modifiers once more just before Insert, as
    the portal's keyboard and the companion do: one that went down under its
    Shift would make the paste another chord, so Shift comes back up alone and
    the paste is `no-mutation`, its text pending. Where no keyboard is readable
    it asks KWin (below); elsewhere there is nothing to read, and a modifier
    that lands there loses that paste.
  - Ensure it exists before the clipboard copy, so a missing device is a
    `no-mutation` failure; after an emit error, release Shift and drop it so the
    next paste recreates it.
- `/dev/uinput` access comes only from the packaged `uaccess` udev rule: the
  user of the active local session, with no group, daemon, socket or service.
  Package hooks apply it only by loading `uinput` and reloading and
  re-triggering udev; they never touch users, groups or session services.
- At a Wayland start, retire only VOCO's own `voco-ydotoold.service` enablement:
  remove the link only if it points at the old packaged unit and that file is
  gone, then stop the unit and reload the user manager off the startup path.

## Hyprland and Sway

- On Hyprland and Sway the compositor sends those keys instead, so no modifier
  held on a keyboard can join them.
  - Hyprland's `sendshortcut` dispatcher, asked over its command socket
    (`hyprland_keys.rs`), tells the focused window Shift is down, sends Insert
    and tells it no modifier is down. A Hyprland configured in Lua reads a
    dispatch as Lua and refuses the words, and the other way round, so VOCO asks
    in the form that worked last, the words first; one refused in both typed
    nothing, and that process pastes through uinput from then on. Without an
    answer the paste is uncertain.
  - In Sway VOCO makes a `zwp_virtual_keyboard_v1` keyboard on the seat
    (`wayland_keyboard.rs`), which Sway never groups with another keyboard, so
    the window is told that keyboard's modifiers alone. It takes the seat's
    keymap only where Shift and Insert sit at a keyboard's own codes with their
    symbols, by name or by number as Debian 13's Sway writes them, and gives
    back the `wl_keyboard` it read it from: Sway sends a keymap to each at every
    change of keyboard, and VOCO reads its connection only when it pastes.
  - Both routes wait only for a modifier read on a keyboard, never one guessed
    from the shortcut's timing.
  - Hyprland's last word to the window is that no modifier is down, so a key
    pressed under a modifier held across a paste arrives without it until that
    modifier is pressed again: accepted, since no paste is lost to it. Sway has
    no such effect.
  - The Wayland client is VOCO's own (`wayland_wire.rs`), with no crate; CI's
    Rust job types with it in Ubuntu's Sway (`scripts/test-sway-keyboard.sh`).

## KWin's modifiers

- On KDE Plasma from 6.3, KWin says which modifiers are held, never a key,
  through `org_kde_kwin_keystate` version 5 (`kwin_keystate.rs`).
  - Before 6.6 KWin offers it only to a program whose desktop entry lists it in
    `X-KDE-Wayland-Interfaces` and names the program's own path in `Exec`, so
    the packages' VOCO.desktop runs `/usr/bin/voco`; snapcraft writes the snap's
    entry with `voco`, and the snap asks no compositor.
  - KWin sends every change to each object of the interface unasked and never
    frees one, so VOCO makes one, on one connection, at the first paste that
    asks, and a thread keeps the last state; a paste reads that.
  - It answers the shortcut's modifier check where no keyboard is readable, and
    the read before Insert without Shift, which KWin counts for VOCO's own key.
    A connection that ends is opened again at most every 5 s.
  - Where no keyboard is readable, GNOME without the companion, Plasma before
    6.3 and other compositors still lose the paste a modifier lands in.

## X11

- On X11 the keys go through the XTEST extension on VOCO's own connection to the
  X server (`x11_keyboard.rs`): one connection per process, opened by its first
  use and dropped after an error.
  - Never a helper program, which costs a program start for each paste and can
    read nothing between its keys. Each paste sends Shift, Insert and their
    releases, each answered by the server, 12 ms apart, never another key.
  - It reads the server's modifiers once more just before Insert, with the
    shortcut's grab: Control, Alt, Super or AltGr down under its Shift would
    make the paste another chord, so Shift comes back up alone and the paste is
    `no-mutation`, its text pending. A modifier that lands after that read, in
    the one round trip before Insert, still loses that paste.
  - A server that doesn't answer, or has no XTEST or no Insert key, typed
    nothing: `no-mutation`, and the paste check, which sends no key, refuses
    Start there. A key that fails after Shift went out is uncertain, and VOCO
    then releases Shift and drops the connection.

## What CI proves

- CI's companion suite proves this protocol on each Shell it runs. Every paste
  lands with its exact text in a GTK field on Wayland and under XWayland. From
  VOCO's answer to the Insert press reaching the field, taking turns with
  Mutter's RemoteDesktop API sending the same gesture over at least 200 pastes
  each, the companion's median is at most 1 ms, and its p99 at most 2 ms, above
  Mutter's. A hosted runner sometimes stretches the three slowest pastes of one
  side while the medians agree, so the suite measures up to three times: every
  paste of every measurement must land, and one measurement within the bound
  passes. A paste answered with a modifier held, while another is in flight, in
  the `unlock-dialog` session mode or after the companion is disabled sends no
  key. A modifier pressed under the companion's Shift gets no Insert and a
  refusal, never a paste reported done that typed nothing. A paste lands after
  the menu was opened, an item chosen and VOCO's state changed, with the Shell's
  keyboard focus left on the stage. The application job's GNOME Wayland delivery
  runs through the companion as well as through uinput. CI's snap probe proves
  the confinement the protocol relies on: a strict snap with a session `dbus`
  slot answers an unconfined caller's pending call and receives its calls, and
  its own calls to that caller are refused.
- CI's portal suite proves the snap's path in a headless GNOME 50 with the real
  xdg-desktop-portal, its GNOME backend, which names VOCO by the snap's app ID,
  and GNOME's media keys daemon, which runs custom shortcuts: the first typing
  session shows GNOME's dialog and later ones restore without it; every paste
  lands with its exact text in a GTK field on Wayland and under XWayland;
  dictation opens a session and its end closes it; the indicator's Stop stops
  the dictation with no key after it; VOCO's shortcut joins GNOME's keyboard
  shortcuts with no dialog, and Super+X then toggles through GNOME's daemon, the
  shortcut's command and VOCO's `Toggle`, and never reaches the focused app; a
  paste under the held chord, or under Control alone, waits until GNOME's
  keyboard connection says the modifier is up, and types nothing when it stays
  down past 1.5 s; with Super let go first the paste goes out at once; a chord
  held past the repeat delay runs the command again for each repeat, toggles
  once and keeps its paste waiting; a press half a second after the last, during
  a dictation, toggles; a saved change moves the shortcut at once, time after
  time, and only the new keys toggle; keys another custom shortcut or a GNOME
  window shortcut uses are refused; and Reset removes VOCO's entry and only it.
  With the connection turned off, as on a GNOME that gives none, the same pastes
  go through the portal's key calls and wait by the timing of the shortcut's
  calls; and a connection taken as reporting no modifiers closes its session,
  and a plain one types. A modifier pressed under VOCO's Shift gets no Insert,
  and the same text lands once it is up.
