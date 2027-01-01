# GNOME companion

`voco-panel@sergiopesch.com` is an optional GNOME Shell extension for GNOME 46,
48, 50 and 51, and the VOCO packages install it. While VOCO runs, the companion replaces VOCO's
tray icon with a pill in the top bar that shows a live microphone meter while
you dictate. In a Wayland session it also consumes VOCO's shortcut, so the
focused app never receives it. It keeps no recording state: VOCO decides, and
the companion shows what VOCO reports. [Platform support](../../docs/platform/README.md)
covers the other shortcut routes, and [Architecture](../../docs/architecture/README.md)
follows a recording.

## What it shows

The pill sits at the start of the top bar's right side and shows VOCO's icon.
It appears once VOCO answers, and stays hidden while VOCO isn't running. It adds
"Starting VOCO" while VOCO loads and runs its first checks, "Check setup"
when something needs attention, such as the microphone or the paste helpers,
and "Quit and reopen VOCO" when VOCO's window crashed so often that VOCO gave up
on it. The words are VOCO's own, the label beside its tray icon.
While you record, seven bars follow the microphone level; while VOCO processes,
they rest at about a third of their height and pulse. The bars are silver, or
graphite on a light top bar such as GNOME Classic's. The pill takes a light
tint whenever VOCO isn't idle.

The meter opens to the left of the icon, so the icon never moves, and only if
the right side of the bar still fits beside the clock with room for GNOME's
microphone privacy indicator, which the companion never touches. On a crowded
panel only the icon shows. When the Shell's animations are off, through
`enable-animations` in `org.gnome.desktop.interface` or while the Shell inhibits
them, the meter opens without motion and the bars don't pulse.

A primary click stops dictation while VOCO is starting or recording, and
otherwise opens Settings when VOCO allows it. With a menu of the top bar open,
from version 27, it stops too, and closes the menu. Other mouse buttons, the Menu key
or Shift+F10 open the menu, where **Settings**, **Review** and **Quit VOCO**
work only while you aren't dictating and **Stop dictation** shows only while
VOCO is starting or recording. **Quit VOCO** quits VOCO as its tray menu does.

The menu's items are made as it opens and change only while it is open. GNOME's
menu moves the Shell's keyboard focus when an item turns insensitive, open or
not, and from GNOME 49 an item the pointer was over as the menu closed turns
active again at its next change. Keyboard focus on a hidden item takes every
key from the focused app, VOCO's paste keys included, so a closed menu is never
touched.

## Set it up

The package installs the companion in
`/usr/share/gnome-shell/extensions/voco-panel@sergiopesch.com/`, and its scripts
never change user settings. Each user turns it on once, with `voco --setup-panel`,
which the guided installer runs, or with **Enable live panel** on VOCO's Help
page or last onboarding step. Setup turns on only this extension, asks the
running Shell first, and never restarts Shell or changes GNOME's switch that
turns off the extensions a user added. GNOME sets that switch by itself when Shell crashes
within a minute after sign-in, so setup then reports `blocked` and names the
command that undoes it. It also moves an enabled copy under the companion's
earlier UUID, `voco-panel@voco.local`, to this one, and takes this extension,
and only it, off `disabled-extensions`: Shell loads nothing on that list,
whatever `enabled-extensions` says, and `gnome-extensions disable` and the
Extensions app put the companion there. A companion on it reads as `disabled`,
never as `restart`. Where a policy locks the list with the companion on it,
setup changes nothing and reports `blocked`.

A Shell that started before the files arrived finds them at the next login, so
after installing, save your work and sign out and back in. After an upgrade
that changes the companion, Shell keeps the loaded copy until you do the same.
After a distribution upgrade to a newer GNOME, Shell marks the old copy out of
date; setup then turns the new one on if needed and reports `restart`.
`voco --check-panel` reports the status and changes nothing:

| Status | Meaning | Exit status |
| --- | --- | --- |
| `active` | Loaded and current. | 0 |
| `other-desktop`, `unsupported` | Not GNOME, or a GNOME other than 46, 48, 50 or 51. VOCO uses its tray where the desktop shows one. | 0 |
| `disabled`, `restart` | Off, or turned on or upgraded but not loaded yet. | 2 |
| `missing`, `blocked`, `error`, `pending`, `unavailable` | Files missing, extensions off or forbidden, a load failure, activation in progress, or no answer. The message says which. | 2 |

It exits 1 when its helper can't run. To turn the companion off, run
`gnome-extensions disable voco-panel@sergiopesch.com`; VOCO shows its tray
again, and says once if that leaves the shortcut reaching nothing.

## The shortcut on Wayland

In a Wayland session the attached companion grabs VOCO's shortcut at every
status, idle included, when it is Super+X, the default, Alt+D or Alt+Shift+D.
Each press, autorepeat ignored, calls `Action('shortcut', '')`, which toggles like any other route. It
works in windows, full screen included, and the overview. From version 26:

- From version 27 it also works with a menu of the Shell's or its screenshot tool
  open. The words wait until an app has the keyboard again, and a press that stops VOCO copies
  them.
- From version 27, in a dialog of the Shell's, it only stops, while `GetState` says `canStop`. The
  dialog may ask for a password, and a dictation started there would type into
  it.
- While VOCO is starting, recording or processing, the companion grabs the same
  shortcut with Shift too: a press that lands during a paste beside a screen
  reader, or from another keyboard of VOCO's, can find the paste's Shift down, and
  was lost before.

It does nothing on the lock screen, or while the Shell switches or moves windows.

GNOME 46 shows each key to the input method before its own shortcuts. Under a
layout without Latin letters, such as Russian or Greek, IBus types Super with a
letter's key into the text field, so no such shortcut works while a field has the
keyboard. From version 27, while the companion holds Super+X there, IBus is told
of a Latin X when Super is down and that key goes down, through the Shell's
`InjectionManager`, and leaves the key alone. The press still takes its turn in
IBus: past it, it would overtake the Insert of a paste that IBus still holds, and
the app would paste nothing. Every other key, and GNOME's own Super shortcuts,
stay as GNOME has them. GNOME 48 and later need none of it.

VOCO accepts the grab only while the companion renews it: a `ReserveShortcut`
call every second, one at a time, holds a 2.5-second lease. While the lease is
fresh, VOCO's passive evdev listener ignores the chord and the companion's
press toggles; otherwise VOCO refuses that press and evdev decides, so each
press toggles once. The lease ends when the shortcut changes or the companion
detaches, not when VOCO loads its window again: the grab is still held then, and
a press waits for the window. When VOCO refuses a renewal, for example after you change
the shortcut, the companion releases the grab, and when a call fails, it
detaches and attaches again at once, or up to 2 seconds later when calls keep
failing. A VOCO that stands still, as on a busy computer, keeps no key: the
companion lets go within 2.5 seconds, and its next `Attach` waits up to 30
seconds for the answer, so the shortcut works again the moment VOCO goes on. On
X11 the companion grabs nothing, because VOCO's own grab consumes the chord.

## D-Bus interface

VOCO owns `com.sergiopesch.voco.Panel` on the session bus and serves
`com.sergiopesch.voco.Panel1` at `/com/sergiopesch/voco/Panel`. The name sits
under the maintainer's own domain, as the Snap Store requires of the snap's
`dbus` slot. A VOCO or companion from before version 19 speaks only
`org.voco.Panel`, so neither reaches the other: after an upgrade, a companion
GNOME loaded earlier stays detached until you sign out and back in.

| Member | Behaviour |
| --- | --- |
| `Attach() → b` | True only when the caller owns `org.gnome.Shell`. Hides VOCO's tray and clears any lease. |
| `GetState() → s` | The state as JSON. Each call keeps the attachment alive. |
| `ReserveShortcut(s) → b` | Holds the 2.5-second lease when the argument is the configured accelerator. |
| `Action(s, s) → b` | `shortcut` with an empty token, `stop` with `stopSession`, or `settings`, `open`, `review` or `quit` with `token`. Each Stop token works once. |
| `Detach()` | Drops the lease and shows the tray. |

Every method but `Attach` and `CompanionAsking` returns
`com.sergiopesch.voco.NotAttached` to anyone other than
the attached connection. VOCO also drops the lease and shows its tray when no
`GetState` arrives for more than 5 seconds, and shows its tray when it loses its
bus name.

`GetState` returns `version` (1), `status` (`initializing`, `starting`,
`recording`, `processing`, `attention` or `idle`), `description` (the tray
menu's status line), `label` (the pill's words, empty for none), `token`, `stopSession`, `canStop`, `canOpen`, `canQuit`, `level` (0
to 1, only while recording, 0 after 250 ms without a new level),
and `shortcutAccelerator`. The accelerator is `<Super>x`, `<Alt>d`,
`<Alt><Shift>d` or null, and null on X11; a companion from before version 23
grabs no `<Super>x`, and VOCO then takes the shortcut as it does without one. The companion polls every 50 ms while recording, every
1.5 seconds otherwise, and at each `changed` request below.

The companion asks VOCO for work, because a confined VOCO can answer GNOME
Shell but not call it. After `Attach` it keeps one
`NextRequest() → (s, u)` call pending, with a 30-second timeout, and calls it
again as soon as VOCO answers. VOCO answers with a kind and a request id, or
with `idle` after 20 seconds:

- `paste`: the companion types VOCO's paste keys from inside the Shell, through
  one Clutter virtual keyboard per enable, so there's no device to settle, no
  portal dialog and no screen-sharing indicator.
  - While a modifier is held it sends no key and calls
    `PasteRefused(id, "ModifiersHeld")`. VOCO keeps a refused paste's words and
    types them once the modifier is up.
  - Otherwise it sends Shift, Insert and their releases, all in one turn of the
    Shell's main loop, and then calls `PasteDone(id, t)` with the Insert press's
    monotonic time in microseconds. VOCO waits up to 1 second for it.
  - From version 26 it presses the right Shift while GNOME's keyboard option
    `grp:lshift_toggle` is on, which makes the left one switch layouts. The left
    one would then switch the layout and give the app a plain Insert.
  - Mutter's input thread takes keys that wait together before it reads the
    keyboards again, so a key you press during a paste never gets its Shift.
    Before version 27 the keys came 12 ms apart, and Super+L pressed among them
    was Super+Shift+L, which locks nothing.
  - It reads the modifiers as the last thing before the keys, and again after
    them. One that went down in between may have made the paste another chord,
    which types nothing, so it then calls `PasteRefused(id, "ModifierWentDown")`,
    which VOCO treats as uncertain.
  - From version 26 it looks, just before the modifiers, whether the Shell has the
    keyboard itself: an open menu, a dialog or the overview, or a window or
    text being dragged. An app would get no key, so it sends none and calls
    `PasteRefused(id, "ShellHasKeyboard")`. A text field of the Shell's, such as
    the overview's search, Alt+F2 or a password prompt, takes the paste as an
    app's does.
  - From version 27 it sends none either where nobody would get the keys, and
    calls `PasteRefused(id, "NoWindow")`: no window has the keyboard, as before the
    first one opens or after the last one closes, or only the window of Ubuntu's
    desktop icons has it. An app's open popup gets its paste even then. VOCO keeps
    the words for the next window, and Stop copies what still waits.
  - From version 27 it presses Insert twice while a screen reader has GNOME
    keep keys for it: `org.gnome.Orca.KeyboardMonitor` has an owner then, from
    GNOME 48 on Wayland. Orca keeps Insert, with its desktop keys, and the app
    gets only a second press. With its laptop keys the app would get both, so for
    the first one the companion has the Shell hold Shift+Insert as a shortcut.
    The Shell must handle that one before the second goes out, so only here Shift
    stays down between two turns of the main loop, 12 ms apart, and a key you
    press meanwhile gets it. Shift comes up before the second Insert does: Orca
    answers two whole presses in a row with one of its own. `PasteDone` names the
    second press. The Shell gives its input method each key first, so where the
    Shell took the last paste's first press, the shortcut stays until it has this
    one's, up to 200 ms. With Bounce Keys on, the second press waits until its
    delay is over. Another paste meanwhile is refused with
    `PasteRefused(id, "Busy")`, and disabled in between the companion releases
    Shift and calls `PasteRefused(id, "Disabled")`, which VOCO treats as
    uncertain. A window that inhibits the Shell's shortcuts gets both presses from
    Orca's laptop keys, and from GNOME 51 from either.
  - Its metadata names no session modes, so GNOME disables it at the lock
    screen, where it can't type.
- `modifiers`: it calls `ModifiersState(id, b)`, true when the compositor
  reports no modifier held. VOCO asks before a Wayland paste when it can't read
  the keyboards, with a 150 ms limit. From version 26 it calls
  `ShellHasKeyboard(id)` instead while the Shell has the keyboard, and from version
  27 `NoWindow(id)` while nobody has. VOCO asks
  before each paste's copy, in X11 sessions too, and waits up to 3 seconds for an
  app to have it again; in an X11 session it asks the X server whether nobody has.
  A VOCO without that method answers with an error, and
  the companion then reports a modifier held, for which it waits too.
- `changed`: it polls `GetState` at once.

VOCO accepts a report only from the attached Shell and only for its open
request. `CompanionAsking() → b`, true while the attached companion asks for
work, is the one method any caller may use: the snap's
`voco --check-desktop-input` and `--check-panel` run apart from VOCO and ask
it. Until the attached companion's first `NextRequest`, the `.deb` and RPM
paste through VOCO's own uinput keyboard, and the snap refuses the paste.

## Files and tests

`voco-panel@sergiopesch.com/` holds `extension.js`, which only creates and
destroys a `Companion`; `companion.js` (VOCO's bus protocol); `indicator.js`
(pill, meter and menu); `paster.js` (Shift+Insert through the Shell's virtual
keyboard); `shortcut.js` (the grab and its reservation); `version.js` (the Shell
major); `model.js` (state checks, shared with Node tests); `metadata.json`,
`stylesheet.css` and `voco-symbol.png`, a copy of `assets/voco-symbol-ui.png`.
Each class removes what it created, and the modules follow
[GNOME's extension best practices](https://gjs.guide/extensions/review-guidelines/best-practices.html)
for review on extensions.gnome.org.
In `apps/desktop/src-tauri/`, `src/panel.rs` serves the bus, `src/tray.rs` builds
the state and `src/panel_setup.rs` runs `resources/voco_gnome_panel.py`. A change
that needs Shell to load new code raises both `version-name` in `metadata.json`
and `COMPANION_VERSION` in `voco_gnome_panel.py`. The metadata has no `version`,
because extensions.gnome.org replaces it with its own upload number; it keeps
`version-name`, so a copy from the site and the packaged copy read alike. `scripts/package-gnome-panel.py`
writes a reproducible archive of these ten files, attached to each release.

- `node --test scripts/test-panel-model.mjs` checks state validation, meter
  bounds and accelerator filtering.
- `python3 scripts/test-panel-setup.py`, part of `npm test`, checks the setup
  statuses, that the two version numbers match and, against a stand-in for
  Shell and its two lists, what setup changes.
- `scripts/test-gnome-panel.sh` runs the installed GNOME Shell on Wayland in
  bubblewrap, with its own D-Bus, XDG directories and display, against a
  synthetic VOCO service. The Shell runs headless on a virtual monitor of
  800×600, driven through Mutter's RemoteDesktop API and captured with GNOME's
  own screenshot API; its panel also shows GNOME's screen-sharing indicator.
  A nested Shell would not do: GNOME 46 leaves the input method out of the keys
  it reads there, so a shortcut the input method swallows would still pass.
  The Shell runs XWayland from the start, and the paste checks type into a
  GTK 3 field in its own process (`scripts/fixtures/paste-field.py`), on Wayland
  and under XWayland:
  - every paste lands exactly;
  - each paste reports its Insert press with `PasteDone`;
  - over 200 rounds taking turns with Mutter's RemoteDesktop API, the
    companion's median from VOCO's answer to the Insert press is no more than
    1 ms above Mutter's, and its p99 no more than 2 ms above;
  - no key arrives from a paste answered with a modifier held,
    in the `unlock-dialog` session mode or after disabling, and
    each refusal reports why;
  - a letter typed at 40 moments up to 39 ms after VOCO's answer never comes out
    as a capital;
  - with no window open, and at a window made what Ubuntu's desktop icons are, a
    paste is refused as `NoWindow` and sends no key, and the next one lands in the
    window that opens or comes back;
  - an app's open popup gets a paste even while no window has the focus, and a
    window gets one while the Shell still counts a dialog that is gone;
  - with Alt pressed at a spread of moments after VOCO's answer, every paste
    reported done has typed its text, and a refused one sent no key, but for
    `ModifierWentDown`;
  - no key arrives from a paste with VOCO's menu, the calendar, quick settings or
    the overview open, the top bar focused or the app's text being dragged, each
    opened with the pointer where a person would; each says so, and a paste lands
    once it is over;
  - the overview's search and Alt+F2 take a paste, and the companion still types
    with the app's own menu open;
  - beside a stand-in for Orca that has GNOME 48 or later keep Insert, or Caps
    Lock, each of 24 pastes lands once, and none has Orca type an Insert, and so
    do five each with Bounce Keys on, with the Shell busy drawing and with an input
    method that answers after 40 ms;
  - Super+X pressed 32 times over the 8 ms after VOCO's answer toggles
    each time and costs at most two of the pastes;
  - a press of the shortcut toggles with VOCO's menu, the calendar, quick
    settings, the overview or the screenshot tool open, only stops in a dialog or
    Alt+F2, and does nothing on the lock screen, and a click on the pill stops with
    VOCO's menu or the calendar open;
  - a modifier request reports the compositor's held modifiers;
  - after the menu was opened with the pointer, an item chosen and VOCO's state
    changed, the Shell's keyboard focus is on the stage and a paste lands;
  - Super+X, Shift+Super+X and Alt+D still toggle where the focused field's
    layout is Russian, and type nothing.

  Set `VOCO_PANEL_EVIDENCE_DIR` to a new directory.
  `VOCO_PANEL_APP_BINARY` adds a real `voco`, whose shortcut must also reach it
  as soon as its window has loaded again after a crash, and
  `VOCO_PANEL_PACKAGE_ROOT`, an extracted package, adds setup and an upgrade; with either,
  `VOCO_PANEL_SUITE=bridge` skips the synthetic cases. CI runs it with the
  `--gnome-panel` option of `scripts/test-private-ibus-engine-hosted.sh`, which
  runs only on GitHub Actions.

## Known limits

- Only GNOME 46, 48, 50 and 51 load the companion. Elsewhere VOCO uses its tray,
  which on GNOME needs an AppIndicator extension.
- The grab covers Super+X, Alt+D and Alt+Shift+D only, and Super+Shift+X or
  Alt+Shift+D beside the first two while VOCO dictates. It takes the letter, so
  with an Alt chord the focused app sees Alt pressed and released alone, and
  Firefox, Thunderbird, LibreOffice and VS Code open their menu bar, which takes
  VOCO's pastes. That is why Super+X is the default. Apps that inhibit system
  shortcuts, such as virtual machines and remote desktops, receive the chord.
- Only the companion can tell that the Shell has the keyboard. Without it, as on
  GNOME 49, a paste sent while a menu or the overview is open reaches no app.
  VOCO then holds back the next words, as where no text field is focused.
- The tests use a synthetic VOCO service in a headless session, not
  other themes, other panel extensions or physical displays.
