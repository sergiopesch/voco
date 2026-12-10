# Changelog

This file records the notable changes in each VOCO release, newest first. It
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), but VOCO doesn't
use Semantic Versioning: a version has the form `YYYY.0.N`, the year and then a
number that grows with each release, and its signed Git tag is `voco.<version>`.
The [release process](docs/release-process.md) describes how a release is made.

## [2026.0.82] - 2026-12-11

Three faults found after 2026.0.81 shipped: a crash of VOCO's window in X11
sessions, screen lockers VOCO couldn't see, and modifier keys that still lost
words on Hyprland, Sway and KDE Plasma. The
[release notes](docs/releases/2026.0.82.md) explain the upgrade.

### Fixed

- In X11 sessions, the process that draws VOCO's window now and then crashed
  as a dictation stopped. VOCO loaded its window again, but the words not yet
  typed were neither typed nor copied, and Ubuntu's crash dialog took the
  keyboard. The window recorded the microphone through WebKit, whose capture
  pipeline can crash when a stream stops while its thread is stalled. The same
  recorder opened a stopped stream again when the default microphone changed,
  and kept a playback stream running while VOCO was idle. In X11 sessions
  with PipeWire, which the supported systems run, VOCO now records with its
  own recorder, as on Wayland. With PulseAudio itself the window records as
  before. In 20 dictations taking turns with 2026.0.81 in GNOME's X11
  session, it typed all 20 exactly against 19, reached recording in 41 ms
  rather than 58 to 71, and idle, WebKit's share of a processor fell from
  4.18% to 0.18% (#444).
- With the `.deb` and RPM, a dictation kept listening behind screen lockers
  that tell neither logind nor a screensaver on the session bus: swaylock,
  hyprlock, i3lock, light-locker's greeter and others. What it heard was typed
  into the lock screen or the session behind it. VOCO now stops a dictation
  when the session is no longer in front, when logind asks it to lock, and
  while one of these lockers runs in your login: swaylock, hyprlock, gtklock,
  waylock, i3lock, slock, xsecurelock, xtrlock, physlock, xlock and
  xscreensaver 6's lock programs. In 80 locked runs with real lockers on Sway,
  Hyprland, Xfce, GNOME on X11 and Fedora 44, every dictation stopped (#445).
- With the `.deb` and RPM on Wayland, where VOCO can read no keyboard, a
  modifier held while VOCO typed, such as the shortcut's Super let go late or
  Ctrl held for the next command, joined VOCO's Shift+Insert. The app got
  another chord, which pasted nothing, and VOCO counted the words as typed.
  On Hyprland VOCO now asks the compositor to send the keys, and in Sway it
  types with a keyboard of its own that the compositor never joins with
  yours. On KDE Plasma from 6.3, KWin tells VOCO which modifiers are held,
  and VOCO waits for them as it does where it reads the keyboard. With
  2026.0.81, Super let go late lost the last words in 6 of 12 stops on Sway,
  Hyprland and Plasma 6.8, and Ctrl held lost them every time; now 12 of 12
  and 5 of 5 (#390).

### Changed

- The `.deb` and RPM's launcher entry runs `/usr/bin/voco` and asks KWin for
  its keyboard-state interface, which KDE Plasma 6.3 to 6.5 give only to a
  program whose entry asks for it and names its path. The snap's entry is
  unchanged.
- `VOCO_WINDOW_CAPTURE=1` makes VOCO's window record in an X11 session, as
  before this release.

## [2026.0.81] - 2026-12-10

Five faults found while 2026.0.80 was checked as a new user: a microphone
that stayed on an earlier default on Wayland, a hidden window that held the
keyboard in X11 sessions, KDE Plasma's launcher, and what Sway and Hyprland
were told and shown. The [release notes](docs/releases/2026.0.81.md) explain
the upgrade.

### Fixed

- On Wayland, with no microphone chosen, VOCO could keep recording an earlier
  default microphone after the system's default changed, as when a headset
  connects after sign-in: every dictation typed what the earlier microphone
  heard, often nothing, until the default changed again or VOCO was restarted.
  VOCO asked for the default at every start, but on the one connection its
  capture worker keeps. PipeWire's Pulse server answers each connection from
  that connection's own copy of the default, and PipeWire sends a change of it
  to no connection that exists while another client is connecting. VOCO now
  asks a connection made for each start. With 2026.0.80 on Fedora 44, 3 of 99
  changes of the default made beside other connecting clients left VOCO on
  the earlier microphone (#431).
- In X11 sessions, VOCO's hidden window, which nobody can see, held the
  keyboard after VOCO started outside its launcher and after **Hide to tray**,
  Escape or setup's Done. What was typed next went nowhere, and a dictation
  pasted into VOCO's own window: nothing was typed while VOCO counted the
  words as typed, until a click in another window. On X11 the window stays
  mapped for the microphone, a window manager gives a window it maps the
  keyboard, and a window that had the keyboard when VOCO hid it kept it. The
  hidden window now gives the keyboard back: it is unmapped, which passes the
  keyboard on by the window manager's own rules, and mapped again as a window
  that asks for none. It was so on KDE Plasma, Xfce, Cinnamon, MATE and GNOME
  on Xorg alike (#437).
- On KDE Plasma, a click on VOCO in the application launcher while VOCO
  wasn't running started it in the tray with no window. Plasma starts programs
  through KIO, which names no desktop entry the way GIO does. VOCO now tells
  such a start by its startup ID and by the systemd scope Plasma moves it
  into, read when the window first asks: Plasma moves a program there some
  tens of milliseconds after it started it (#438).
- On Sway and Hyprland, the installer ended with "Your shortcut is Super+X",
  which reaches nothing there, and the notice, setup's last screen, Help and
  Settings said to bind `voco --toggle` "in your desktop's keyboard settings",
  which those compositors don't have. Each now gives the lines to add to the
  compositor's configuration, the one with Shift included, and the installer
  says to bind a key and that setup shows what to add (#433).
- Sway's own bar drew its missing-icon face in place of VOCO's microphone and
  meter. VOCO's tray exported each icon as the path of its file, which most
  trays load and swaybar never does. It now exports the icon's name with its
  folder as the theme path, which every tray tried draws: swaybar, waybar,
  GNOME's AppIndicator extension, KDE Plasma, Xfce, Cinnamon and MATE (#434).

### Changed

- In X11 sessions, VOCO's hidden window is unmapped and mapped again when it
  has the keyboard as it hides or gets it while hidden, never during a
  dictation (#437).

## [2026.0.80] - 2026-12-09

Three faults in X11 sessions, found while 2026.0.79 was checked on KDE Plasma
and in GNOME's X11 session, and their fixes. The
[release notes](docs/releases/2026.0.80.md) explain the upgrade.

### Fixed

- In X11 sessions, a first dictation now and then never began: VOCO's window
  answered nothing more, to the shortcut, the launcher or the tray, until VOCO
  was quit, and one microphone stream stayed open. With no microphone chosen,
  the first start opened a microphone only so that WebKit would name its
  devices, and stopped it at once. GStreamer's base source leaves the end of a
  flush to its streaming thread, with no lock against a flush that begins in
  between, so a stop at the moment of the start could leave that thread
  waiting for ever for a buffer, and WebKit's main thread waiting for it. VOCO
  now stops no microphone stream before it is 250 ms old. A page making the
  same requests in WebKitGTK alone, on Ubuntu 24.04, hung 5 of 603 times with
  the stop at once and 0 of 2,000 with it at 250 ms (#427).
- In X11 sessions, a popover opened from the launcher sometimes appeared
  squeezed into the hidden window's 200 px square: 8 of 184 under KWin and 12
  of 40 under Mutter with 2026.0.79. GTK took the window manager's answer to
  VOCO's move, which carries the size the window still has, for the answer to
  its resize, and a window that isn't resizable then told the window manager
  to keep the size it had. The popover's size is now the window's GTK size
  request for as long as the popover shows (#423).
- In X11 sessions, Settings opened from the popover stood right of the middle
  of its work area, and about one in forty opened large and shrank to its
  minimum size, which every later Settings window of that run kept. The window
  was centred from the size it still had, the same lost resize made GTK ask
  for the minimum, and the renderer remembered the minimum as the size the
  person chose. Settings is now placed from the size it asks for, Rust holds
  that size for a second while the resize settles, and the renderer takes no
  size the window reports in that second for the person's choice (#426).

### Changed

- In X11 sessions with no microphone chosen, the first dictation after VOCO
  starts has two microphone streams open for a quarter of a second: the one
  opened for the microphones' names, which nothing reads, beside the default
  microphone's. Before, the first was closed before the second opened (#427).
- Settings is asked to be no larger than its work area, and never smaller
  than its minimum size (#426).

## [2026.0.79] - 2026-12-08

VOCO ran as a new user in Xfce, Cinnamon, MATE and KDE Plasma X11 sessions, on
Sway and Hyprland, and with a real microphone for the first time, and this
release fixes what broke there. The
[release notes](docs/releases/2026.0.79.md) explain the upgrade.

### Fixed

- Under a window manager that puts every window in a frame, as Xfce's does,
  VOCO's windows took mouse clicks only in their top-left 200 px, so setup
  couldn't be finished with the mouse. The renderer removed the X11 input
  shape while the window still had its hidden size, and xfwm4 copies a
  window's shape to its frame only when the shape changes, at the frame's size
  of that moment. Rust now sets the pointer region: one pixel while hidden
  and, on X11, a region larger than any window while shown (#416).
- In X11 sessions a window VOCO showed got no keyboard after any earlier click
  in a VOCO window: the popover didn't close when the person turned away, and
  Settings opened behind the active window, on Xfce, Cinnamon and KDE Plasma.
  GTK presented the window with the program's last user time, and the X server
  ignores a focus request older than the last focus change. Rust presents the
  window with the X server's current time (#416).
- In X11 sessions, Settings' microphone list showed its first row only: the
  card it sits in clipped the open list (#416).
- On Xfce, Cinnamon and MATE, locking the screen didn't stop a dictation.
  Their screensavers never set logind's `LockedHint`, so VOCO kept listening
  and its pastes went to the lock screen's password field. The `.deb` and the
  RPM now follow `org.xfce.ScreenSaver`, `org.cinnamon.ScreenSaver` and
  `org.mate.ScreenSaver` on the session bus, and an active one counts as a
  lock. The snap can't reach them and still follows `LockedHint` alone (#418).
- On Wayland, VOCO recorded from the system's default microphone as it was at
  the first start until VOCO quit, so a headset that became the default later
  went unheard. Each Start test, Say it and recording with no microphone
  chosen reads the system's default again; a chosen microphone stays (#414).
- With a key bound to `voco --toggle` together with a modifier, where VOCO can
  read no keyboard, a modifier still down about 300 ms after the press that
  stopped a dictation lost its last words, which VOCO counted as typed. A
  paste now waits until 400 ms after the last `voco --toggle`; a modifier held
  longer still loses them (#417, for #390).
- On Sway and Hyprland, setup's last screen said VOCO "starts by itself each
  time you sign in", and neither runs startup entries. Setup and Settings now
  give the line to add to the compositor's configuration, and Settings shows
  no switch there (#417).
- Where only a desktop's own binding of `voco --toggle` reaches VOCO, the
  popover and Settings named Super+X as the shortcut and said to check the
  shortcut setup in Help, though the person's key worked. They name no keys
  there (#415).
- After a package install on GNOME, before the first sign-out, two notices
  asked for the same sign-in at the same moment. One now says both (#415).
- Notices and Settings showed the backticks around `voco --toggle` and
  `ibus restart`, Help asked for "a non-repeating shortcut", and the recovery
  panel spoke of a "hotkey" and a "config entry" (#415).

### Changed

- With a key bound to `voco --toggle`, a dictation's last words go out 400 ms
  after the press that stops it, 0.1 to 0.2 s later than before, with or
  without a modifier on the key: VOCO can't tell which key the desktop bound
  (#417).
- The install guide gives Sway's two binding lines and both of Hyprland's
  configuration forms, and the platform notes name the screen lockers VOCO
  can't see, with a lock script for Sway and Hyprland (#417, #418).

## [2026.0.78] - 2026-12-08

VOCO types on Fedora 44 and hears in Debian 13's X11 sessions, and tells a new
user the truth before the first sign-in. The
[release notes](docs/releases/2026.0.78.md) explain the upgrade.

### Fixed

- On Fedora 44 a dictation typed nothing from 2026.0.70 on, and Stop copied the
  words instead. Fedora's `xclip` is built from source later than the 0.13
  release Ubuntu and Debian ship: it never prints `Waiting for selection
  request number 1`, the line VOCO took as the helper owning its selection, so
  every copy timed out after 5 s, and it counts TARGETS queries as answered
  requests, so its count tells of no read. A helper now owns its selection
  from `Waiting for selection requests`, which both builds print, and only a
  helper that names request 1 is trusted to tell reads; with the other build a
  paste keeps the 150 ms wait (#404).
- In Debian 13's X11 sessions VOCO heard silence. Where the window captures,
  VOCO's microphone request named no sample rate, WebKit then names none to
  its capture source, and PipeWire 1.4's GStreamer source settles on 1 Hz.
  Every microphone request now asks for 44.1 kHz as an ideal constraint, also
  in the fallback requests; the plain request stays the last resort (#405).
- Where VOCO reads no keyboard and neither the panel nor IBus takes the chord,
  setup's last screen and Settings said the shortcut "also reaches the app you
  are dictating into" and the last screen said to press it, which did nothing:
  the state of every package install on GNOME Wayland until the first sign-in.
  They now say it doesn't reach VOCO yet, and the last screen puts Done before
  the sign-in (#408).
- The "VOCO has no icon in the top bar" notice named Enable live panel whatever
  the panel's state. It now says what the panel still needs: after the
  installer enabled it, only the sign-in that loads it (#408).
- On desktops where no panel can load, VOCO said "Your shortcut can't reach
  VOCO yet" at every start, whatever the desktop had bound to `voco --toggle`.
  It now notes, beside the config, the first toggle that arrives by the
  command, and from then on no longer reports the shortcut as unreachable
  there. Reset deletes the note. The remedy on those desktops no longer asks
  for another shortcut in VOCO (#408).
- The guided installer said "Ubuntu needs your permission to install" on every
  APT system. It reads the system's name from `os-release` (#406).

### Changed

- On Wayland, where Rust captures, Stop ends the capture in rounds with a
  20 ms wait between them, and most stops paid that wait for a second round
  that needed nothing but to be asked. A round that delivered the tail now
  goes straight to the next, and only a round that delivered nothing waits, so
  the last words arrive about 20 ms sooner (#411).
- The packages no longer depend on `xdotool`, and the snap no longer stages
  it: VOCO has not run it since 2026.0.77 (#407).

## [2026.0.77] - 2026-12-08

On X11, pressing the shortcut just as words are typed no longer loses them,
and `serde_json` moves past two advisories. The
[release notes](docs/releases/2026.0.77.md) explain the upgrade.

### Fixed

- On X11 the paste keys came from one `xdotool` run, which can read nothing
  between its Shift and its Insert. A modifier that went down between the two,
  as the shortcut's Super does when it is pressed to stop just as words go
  out, made the paste another chord, which types nothing, while VOCO counted
  the words as typed. VOCO now sends the keys itself, through the XTEST
  extension on its own connection to the X server, each answered by the
  server, and reads the modifiers once more just before Insert, with the
  shortcut's grab. With Control, Alt, Super or AltGr down, Shift comes back up
  alone and the paste is `no-mutation`, its text pending, as on VOCO's other
  keyboards. A modifier that lands in the one round trip after that read can
  still lose a paste (#387).

### Security

- `serde_json` 1.0.157, past RUSTSEC-2026-0649 and RUSTSEC-2026-0650, and
  `pin-project-lite` 0.2.19 in place of a yanked version (#396).

### Changed

- The X11 paste check asks the X server whether it takes VOCO's keys, without
  sending one: a server without XTEST or an Insert key refuses Start. It no
  longer asks for an `xdotool` command. The packages still carry `xdotool`,
  which VOCO no longer runs.
- The quality record's `paste_keys` says `xtest` where it said `xdotool`.
- A paste the GNOME panel refuses for a held modifier says that the panel
  sent no Insert; it said no paste keys were sent, though Shift may have gone
  out and come back up (#397).
- Dependency updates: Vite 8.4.1, `@vitejs/plugin-react` 6.3.1, Playwright
  1.65.2, `sha2` 0.11.3 and, in CI, `actions/setup-node` 7.2.0.

### Added

- CI's Application job runs the application delivery suite on X11 with VOCO's
  own paste keys, with a case that presses a modifier under VOCO's Shift: the
  field receives no Insert, and the next paste lands once.

## [2026.0.76] - 2026-12-03

Words VOCO could lose without saying so are typed, a screen lock just as a
dictation starts stops it, a held shortcut toggles once, and the snap carries
Ubuntu's fixed Python. The [release notes](docs/releases/2026.0.76.md) explain
the upgrade.

### Fixed

- When recognition fell more than three seconds behind or the worker stopped
  answering, VOCO only notified: it kept recording and showing Listening until
  Stop, and then dropped the words it had recognised but not typed, at least
  the last letter of every live paste. A recognition failure now ends the
  dictation at once, types what the pushes had returned, or copies it or keeps
  it in Review as after a failed paste, and reports the interruption once
  (#353).
- With the GNOME panel, a modifier pressed in the 12 ms before Insert made the
  paste another chord: nothing was typed, the panel reported it done and VOCO
  counted the words as typed. The panel now reads the modifiers again just
  before Insert and, with one down, sends no Insert, brings its Shift back up
  and refuses; VOCO keeps the text pending (`no-mutation`). The panel's
  version is 25 (#354).
- Outside the snap, a key bound to `voco --toggle` toggled on every repeat
  while held, about 13 times in two seconds. A run within 150 ms of the last
  is now a repeat, a run after 2 s of quiet toggles at once, and one in
  between toggles 150 ms later unless a repeat follows (#356).
- With VOCO's own virtual keyboard, a modifier that went down in the 12 ms
  between its Shift and its Insert, as the shortcut's does when it is pressed
  to stop just as words go out, made the paste another chord: nothing was
  typed and the words were counted as typed. The keyboard now reads the
  physical modifiers again just before Insert and, with one down, sends no
  Insert, lets Shift up and returns `no-mutation`, as the portal's keyboard
  (#308) and the panel (#354) do (#388). In a desktop with a modifier tapped
  around every paste, 2026.0.75 typed 5 of 12 dictations exactly and this
  keyboard 12 of 12. It needs readable keyboards: without them (#390) and on
  X11 (#387) the loss remains.
- A Stop that came after a start had begun and before "starting" was shown
  was dropped. The screen lock's Stop is sent once, so a lock in that moment
  left the recording to start and run behind the locked screen. A session
  that has begun now counts as active: the person's own Stop is queued and
  runs the moment the microphone is live, and the lock's cancels the start
  where it stands, before its typing session and its microphone open (#367,
  #378).
- An interrupted voice test or Say it check left its native capture. After a
  Stop whose drain failed, Rust refuses the next capture until that one is
  cancelled, so every later start failed and dropped the chosen microphone.
  Every interruption now cancels it (#368).
- On X11, a microphone stream opened ahead of a start, for a shortcut pressed
  while VOCO launched, stayed open while VOCO was idle when that start was
  refused or never came. A refused start closes it, and so does a timer five
  seconds after it opened (#369).
- A check for updates whose channel was no longer the selected one when
  GitHub answered left "Checking…" on screen with its button disabled (#370).
- A Cancel of Install update chosen while the release's signature and
  checksum were checked was answered yes, and the password prompt still came.
  After an install whose restart failed, a second install was admitted and
  its refusal let recognition start again in a VOCO already replaced on disk.
  The install's stage is now one state: Cancel counts until the prompt, and
  installed is final. After a failed helper VOCO compares the program that
  runs with the file at its path, and stays closed where a package manager
  had replaced it before failing (#372, #380).
- In the snap, when GNOME delivered a held shortcut's press twice, the chord's
  first repeat fell outside its window and toggled again: the dictation
  started and stopped half a second later (#373).
- The snap read GNOME's keyboard repeat once. After the delay was changed, a
  held press's first repeat was taken for a second press, so the dictation
  started and stopped: ten of ten held presses on 2026.0.75 with the delay
  moved from 500 to 250 ms. VOCO now follows the setting's changes (#383).
- With the Chromium extension, a receipt that arrived after VOCO had stopped
  waiting for it ended the browser connection, which stopped the recording
  and disarmed every tab. That one late receipt is now taken and changes
  nothing, for each of up to eight such requests at once (#375, #379).

### Security

- The snap is rebuilt with Ubuntu's fixed Python 3.12 (USN-9293-1). The
  speech worker has no network access and loads none of the affected modules
  (`ssl`, `tarfile`, `pyexpat`, `xml`).
- VOCO opened any address that began with its release-tag prefix, taken from
  GitHub's answer or the update cache, so a tag with `../` segments, a query
  or a fragment opened another github.com page under VOCO's name. The tag
  must now be `voco.` and a version, and the renderer builds the address
  itself (#371).
- The IBus engine's launcher ran Python with `PYTHON*` variables and the
  user's site-packages in effect, though the engine sees every key of IBus's
  clients. It now starts with `-E -s -B`, as the speech worker does. A
  request the decoder couldn't parse, or a reply it couldn't encode, no
  longer keeps the engine's one client slot taken (#374).
- `url` 2.5.9 (RUSTSEC-2026-0592) and `cookie` 0.18.3 (RUSTSEC-2026-0594),
  through Tauri; `minimatch` 11.0.10 and `cross-spawn` 7.1.2 in the
  development tools (#366).

### Changed

- A packet's samples go to the worker as little-endian float32 in base64
  (`audio_f32`), where they crossed the renderer, Rust and the worker as a
  JSON list of numbers ten times a second. The worker still takes the list,
  and recognition is the same push by push (#376).
- Dependency updates: Vite 8.4.0, ESLint 10.15.0, typescript-eslint 8.74.0,
  Vitest 5.1.2, Playwright 1.65.1, `@tauri-apps/api` 2.12.5, `env_logger`
  0.11.12 and `cc` 1.12.0.

### Added

- TLA+ models of six state machines in `specs/tla`: the dictation session,
  the native capture session, the update check, Install update, command
  shortcut calls and the snap's shortcut presses. `scripts/check-specs.sh`
  checks them with TLC, and CI's Rust job runs it with TLC pinned by its hash
  (#381).
- Full-application cases: `recognition-failure`, which pauses the worker once
  the first words are typed, and `held-command`, which runs `voco --toggle` as
  a desktop does for a held key.
- A race in the companion suite: a modifier pressed 2 to 10 ms after VOCO's
  answer, 40 times; every paste reported done must have typed.
- The worker protocol test pushes a clip to the real recognizer as packed
  samples and as a list, and compares every push.
- Renderer cases: a lock's Stop and the tray's during a start, and the
  five-second timer of a microphone stream opened ahead of a start.

## [2026.0.75] - 2026-11-15

On GNOME 50 and 51, a dictation started after the panel's menu was used types
again. The [release notes](docs/releases/2026.0.75.md) explain the upgrade.

### Fixed

- On GNOME 49 and later, with the VOCO panel attached, a dictation started
  after the panel's menu was used typed nothing, and the keyboard didn't reach
  the focused app until a click in a window. The panel set its menu items'
  sensitivity on every state, with the menu closed. From GNOME 49 an item the
  pointer was over as the menu closed turns active again, hidden, at its next
  change of sensitivity, an active item takes the Shell's keyboard focus, and
  GNOME's menu passes that focus on between its items. Mutter gives the
  focused app no key while a Shell actor has that focus. The panel now makes
  its menu's items as the menu opens and changes them only while it is open.
  The panel's version is 24.

### Added

- A case in the companion suite: after the menu was opened with the pointer,
  an item chosen and VOCO's state changed, the Shell's keyboard focus is on
  the stage and a paste lands.

## [2026.0.74] - 2026-11-13

On X11, the default shortcut works in GNOME's session, VOCO records from the
system's default microphone, and a slow app no longer gets the wrong text.
A live paste is faster on GNOME Wayland. The
[release notes](docs/releases/2026.0.74.md) explain the upgrade.

### Fixed

- In GNOME's X11 session, Super+X, the default shortcut, started nothing and
  typed an `x` into the focused app. GNOME's window manager grabs Super on the
  root window for the overview and replays the keys pressed under it, and the
  X server delivers a replayed key ignoring grabs on the root, where VOCO's
  only grab was. VOCO now also grabs its shortcut on every top-level window
  and follows windows as they appear.
- On X11, with no microphone chosen, VOCO showed **System default** and
  recorded from the first microphone in its list where WebKit lists PipeWire's
  devices, as on Ubuntu 24.04. It now asks the sound server for the label of
  its default source and opens the device with that label. A default the list
  doesn't offer, such as a virtual source, still leaves the choice to WebKit.
- On X11, an app that read the clipboard more than 150 ms after a paste's keys
  received the next copy's text: with Stop's space following the last words at
  once, the last letters were lost and the space arrived twice. The next copy
  now waits 150 ms after the keys and then for the app's read, at most 300 ms.
- After VOCO's window loaded again following a crash of its web process, a
  shortcut press in the first quarter of a second could be lost: VOCO had
  closed its channel to its input source, which stops taking the keys at once,
  while its own X11 grab stayed away for up to a second longer. The grab now
  comes back with the close, and a press while the window loads waits for it.

### Changed

- A paste starts its two clipboard helpers without forking VOCO, and in the
  snap the helpers' wrapper no longer starts two extra programs for each. With
  the snap in an Ubuntu 26.04 test machine on GNOME Wayland, a live paste
  takes a median 44 ms instead of 62, its copy step 6 ms instead of 24. The
  time from Stop to the last words is unchanged.
- On X11 the clipboard helpers are the ones GNOME Wayland uses, `xclip` in the
  foreground, which report each request they answer. A paste there takes as
  long as before.

### Added

- Four full-application test cases: a shortcut pressed while VOCO's window
  loads again, a field that reads the clipboard late, Super+X under a stand-in
  that keeps the Super key as GNOME's window manager does, and a silent
  microphone listed before the system default.

## [2026.0.73] - 2026-11-13

In the snap on GNOME, the shortcut works as soon as setup ends, and changing
it takes two steps with no GNOME dialog. The shortcut editor records Super
shortcuts. The [release notes](docs/releases/2026.0.73.md) explain the
upgrade.

### Changed

- In the snap on GNOME Wayland, the shortcut is VOCO's own entry in GNOME's
  custom keyboard shortcuts on every GNOME, as it was on GNOME 46. From
  2026.0.70 the snap held it on GNOME 48 and later through GNOME's
  GlobalShortcuts portal, which shows GNOME's dialog for every new set of
  keys. GNOME's keyboard shortcuts ask nobody. GNOME's media keys daemon
  grabs the keys and runs the entry's command, which calls the running VOCO
  (`com.sergiopesch.voco.Panel1.Toggle`). VOCO binds nothing through the
  portal any more.
- Setup adds the shortcut by itself on its last screen, and **Done** waits
  until GNOME holds it. It had offered an "Add Super+X" button that Done
  didn't wait for. When something else in GNOME uses the keys, setup says
  what, offers the same keys again and VOCO's other shortcuts, and only then
  **Finish without a shortcut**.
- A saved change of shortcut, from Settings or the tray's presets, moves
  VOCO's entry at once. Keys that one of GNOME's window shortcuts or another
  custom shortcut uses are refused with what uses them, and nothing changes;
  the tray says so in a notification.
- Settings' **Change shortcut** opens the editor already recording, and the
  keys pressed next are saved at once, in every package. Escape leaves
  recording for the field, where a shortcut can be typed and applied with
  **Apply shortcut**.
- GNOME reports no release of the shortcut's keys on this route. On GNOME 50
  its keyboard connection reports the modifiers, so a paste waits for the keys
  really held, as before: on Ubuntu 26.04 in a virtual machine a dictation's
  last words arrived 0.24 to 0.33 s after the press that stops it, where
  2026.0.72 measured 0.22 to 0.30 s. On GNOME 48 and 49, which report no
  modifiers, that paste now waits the keyboard's repeat delay plus 400 ms
  after the press, about 0.9 s, as on GNOME 46; the portal's release signal
  ended the wait sooner there. Ubuntu 24.04 is unchanged at 0.93 s.
- GNOME runs the shortcut's command again for every repeat of a held
  shortcut. VOCO tells those from presses by GNOME's repeat timing, as on
  GNOME 46, and during a dictation on GNOME 50 also by the keyboard
  connection's report that the modifier came up, so a dictation stopped half
  a second after it started still stops.
- VOCO's shortcut shows in GNOME's **Settings** → **Keyboard** → **View and
  Customize Shortcuts** → **Custom Shortcuts** as **VOCO**. A change of its
  keys there shows in VOCO; one removed there stays removed until **Add** on
  VOCO's **Shortcut** page or a change of shortcut. Resetting VOCO's settings
  removes it, and removing the snap doesn't.
- Beside its settings the snap keeps `gnome-shortcut`, a note that it added
  its entry, in place of `global-shortcut` and `global-shortcut-id`.
- The speech of the snap, the `.deb` and the RPM is unchanged, and so is how
  the packages hold their shortcut.

### Fixed

- In the snap on GNOME 48 and later, setup could finish with no shortcut at
  all: **Done** didn't wait for the "Add Super+X" button, and nothing else in
  the snap listens for the keys. Super+X then did nothing, and the app in
  front received the keys
  ([#325](https://github.com/sergiopesch/voco/issues/325)).
- Changing the snap's shortcut needed GNOME's dialog each time, and while it
  was open VOCO's editor was disabled for up to five minutes.
- **Record keys** never registered a shortcut with Super, VOCO's default
  included: WebKitGTK reports Super as a key of its own and never as a
  modifier of the keys pressed with it. The recorder now counts Super as held
  from that key's press to its release
  ([#326](https://github.com/sergiopesch/voco/issues/326)).
- An installation whose setup finished without the shortcut gets it at the
  first start of this version, once. One that held it through GNOME's portal
  is handed over the same way, with the keys it had.

### Added

- CI's **GNOME 50 Portals** job runs GNOME's media keys daemon and presses
  Super+X through it: VOCO's entry joins GNOME's keyboard shortcuts with no
  dialog, toggles through the entry's real command, holds a paste under the
  held shortcut until Super is up, toggles once for a held shortcut's
  repeats, moves three times in a row, and is refused keys another shortcut
  uses.

## [2026.0.72] - 2026-11-12

On GNOME 50 the snap types a dictation's last words sooner, and words typed
while a modifier key is held are no longer lost. The snap's shortcut changes
in VOCO's own Settings, and Help has **Report a problem**. The
[release notes](docs/releases/2026.0.72.md) explain the upgrade.

### Changed

- In the snap on GNOME 50, a paste waits for the modifier keys that are really
  down. The typing session asks GNOME for its own keyboard connection (the
  RemoteDesktop portal's `ConnectToEIS`), sends its paste keys through it, and
  reads from it whether Shift, Control, Alt, Super or AltGr is held; it learns
  nothing else about the keyboard. VOCO had waited out fixed times after the
  shortcut instead: 400 ms after GNOME reported the release, or about 600 ms
  after a press GNOME reported no release for. On Ubuntu 26.04 in a virtual
  machine, a dictation's last words now arrive 0.22 to 0.27 s after the press
  that stops it, where 2026.0.71 took 0.50 to 0.63 s.
- VOCO types through that connection only where GNOME reports the modifiers
  over it. GNOME 46 doesn't, so the snap on Ubuntu 24.04 still waits a fixed
  time after the shortcut.
- In the snap on GNOME 46, the shortcut calls the running VOCO over D-Bus
  (`com.sergiopesch.voco.Panel1.Toggle`, which the snap answers for any
  program of your session, as `voco --toggle` does) and only where that fails
  launches `voco --toggle`. Each launch took about 150 ms, and GNOME started
  one for every key repeat while the shortcut was held. On Ubuntu 24.04 in a
  virtual machine, recording starts 150 ms sooner, a dictation's last words
  arrive 0.93 s after the press that stops it, where they took 1.08 s, and a
  second press within 0.9 s of the first is no longer ignored. Where the
  keyboard doesn't repeat, every call is a press. VOCO gives the shortcut an
  earlier version added the new command at its first start.
- In the snap on GNOME, the shortcut changes on the **Shortcut** page of
  VOCO's Settings and from the tray's presets. Once GNOME held the shortcut,
  Settings had hidden its editor and sent people to GNOME Settings, and the
  tray's presets were disabled. On GNOME 48 and later VOCO proposes the new
  keys to GNOME under a new shortcut ID, GNOME shows them in its own dialog,
  and **Add** there makes the change; **Cancel** keeps the earlier shortcut.
  On GNOME 46 VOCO moves its own entry in GNOME's keyboard shortcuts. Any
  shortcut with Alt, Ctrl or Super and a key GNOME can name works, not only
  the three presets.
- Setup says "You can change it in VOCO's Settings, under Shortcut" about the
  shortcut GNOME holds.
- The speech of the snap, the `.deb` and the RPM is unchanged; the packages
  never typed through GNOME's portal.

### Fixed

- In the snap on GNOME 50, words VOCO typed while Control, Alt, Shift or Super
  was held on its own, such as Super pressed well before X, never arrived:
  the paste keys became another shortcut. The paste now waits up to 1.5 s for
  the key to come up, and keeps the words for the next paste when it doesn't.
- In the snap on GNOME 50, pressing the shortcut to stop in the same instant
  as VOCO typed could lose those letters: in a test, a dictation ended
  "frien." for "friend." VOCO reads the modifiers again just before its paste
  key, sends none when one went down, and types the words once it is up.
- After **Quit VOCO**, the snap's clipboard helpers kept running, and snapd
  held an update from the Snap Store back until the session ended. A clean
  exit of the snap now ends them. GNOME's clipboard manager keeps the
  clipboard's text.
- Choosing **Cancel** in GNOME's shortcut dialog during setup said "GNOME
  couldn't add VOCO's shortcut: BindShortcuts ended with 2". It now says GNOME
  didn't add the shortcut, and to choose the button again.
- On X11, the popover a launcher click opens sometimes closed about 70 ms
  later: it got keyboard focus and lost it again while the window settled, and
  a focus loss closes it there. One within 600 ms of the popover being shown
  now closes nothing; a later one closes it, as a click elsewhere does.

### Added

- **Report a problem**, under **Help** in Settings, opens VOCO's bug form on
  GitHub in the browser with the version, the kind of package, the desktop's
  name and the session type filled in. VOCO sends nothing itself: the person
  finishes the form and decides whether to submit it.
- [How feedback becomes issues and fixes](docs/issue-process.md): where
  reports go, what each label means, the path from a report to a release, and
  what the maintainer's coding agents may do with a report, which is a
  stranger's text and never an instruction. The bug form asks which package
  was installed, and questions go to GitHub Discussions.
- The `reis` crate, a Rust implementation of libei's protocol, with
  `enumflags2`.
- CI's **GNOME 50 Portals** job types through GNOME's keyboard connection,
  holds the shortcut and Control under waiting pastes, presses a modifier
  under VOCO's own Shift, repeats its timing checks through the portal's own
  key calls, as a GNOME without the connection types, and changes the
  shortcut through GNOME's dialog, cancelled and added.
- CI's **Snap Confinement Probe** keeps the snaps it installs from the last
  run that reached the Snap Store, for a week, so a store outage no longer
  fails it.
- CI's companion suite measures the companion's paste latency against
  Mutter's up to three times and passes when one measurement is within the
  bound; a hosted runner sometimes stretched the slowest pastes of one side
  only. Every paste of every measurement must still land exactly.
- The native Wayland suite records the application's exit code, whether the
  accessibility bus knew it and each of its windows when a tray check fails.

## [2026.0.71] - 2026-11-12

The snap types promptly on GNOME however you let go of Super+X, and two of
setup's sentences are clearer. The
[release notes](docs/releases/2026.0.71.md) explain the upgrade.

### Fixed

- In the snap on GNOME 48 and later, words appeared about five seconds after
  Super+X, and a dictation's last words were often copied instead of typed, when
  Super was let go before X. GNOME's GlobalShortcuts portal reports the release
  only when the letter comes up under its modifier, so VOCO counted the press as
  held for its full five-second bound. A press with no reported release now
  counts as held only while the chord could still repeat: the keyboard's repeat
  delay plus 100 ms after its last press or repeat, 600 ms by default.
- In the snap on GNOME 48 and later, a second Super+X within a second of one
  that let go of Super first did nothing, because it was dropped as a key
  repeat. A repeat is now told from a press by GNOME's repeat timing.

### Changed

- Setup's last step says "VOCO is running now, and starts by itself each time
  you sign in." It said only "VOCO starts when you sign in", which reads as a
  request to sign in again.
- Setup's My words step says the name it offers came from your account on this
  computer, until you change or save it.
- CI's **GNOME 50 Portals** job presses the shortcut with Super let go first,
  and holds it past the repeat delay with a paste waiting.

## [2026.0.70] - 2026-11-12

The snap from the Snap Store and App Center types on GNOME with nothing else to
install, and new setups use Super+X. The
[release notes](docs/releases/2026.0.70.md) explain the upgrade; on GNOME, sign
out and back in afterwards so GNOME loads panel version 23.

### Added

- The snap types on GNOME on Wayland through GNOME's RemoteDesktop portal, with
  nothing else to install. Setup's **Allow typing** shows GNOME's dialog once,
  and GNOME remembers the answer. VOCO opens the connection only while you
  dictate, so GNOME's orange remote-access icon shows only then; its **Stop**
  ends the dictation and copies the rest. The connection closes at a lock.
- The snap's shortcut is held by GNOME's GlobalShortcuts portal on GNOME 48 and
  later, added once in GNOME's dialog, so the focused app never receives it.
  VOCO follows a change made in GNOME **Settings** → **Apps** → **VOCO**. On
  GNOME 46 (Ubuntu 24.04), setup adds a GNOME custom shortcut that runs
  `voco --toggle`, when nothing else uses the chord.
- CI's **GNOME 50 Portals** job proves the portal path in a headless GNOME 50
  with the real portal: the dialogs, exact pastes on Wayland and XWayland, the
  session's lifetime, GNOME's Stop, the shortcut and the paste's wait for its
  release.

### Changed

- **Super+X is the default shortcut for new setups.** With Alt+D, apps with a
  menu bar, among them Firefox, Thunderbird, LibreOffice and VS Code, saw a lone
  Alt and opened the menu bar, which swallowed VOCO's pastes. Alt+D and
  Alt+Shift+D remain presets, and a saved shortcut never changes.
- The VOCO panel is optional for the snap: setup no longer asks for it, and Help
  offers it as live bars and Stop without GNOME's orange icon. The panel is
  version 23 and accepts Super+X.
- With the panel attached, the snap's setup still asks GNOME for the shortcut
  when the panel doesn't hold it: a panel before version 23 holds only Alt+D and
  Alt+Shift+D.
- The Snap Store description says the snap types on GNOME after you allow it
  once in GNOME's dialog, with nothing else to install.
- A paste through GNOME's portal checks the connection before it changes the
  clipboard, so a connection that isn't ready types nothing and changes nothing.
- The microphone label reads "System default" when VOCO uses the system's
  default microphone.

### Removed

- The snap setup's panel step and its **Install without the website** command.

## [2026.0.69] - 2026-11-11

VOCO starts when you sign in, and the snap's first minutes get simpler. The
[release notes](docs/releases/2026.0.69.md) explain the upgrade: from 2026.0.66 to
2026.0.68 on Debian 13, Ubuntu 26.04 and Fedora 44, use the guided installer
once; on GNOME, sign out and back in afterwards.

### Added

- VOCO starts when you sign in, without opening a window, so the shortcut works
  straight after a restart. It does so once setup is complete, in the packages
  and the snap, and that includes setups finished with an earlier VOCO. To open
  it yourself instead, turn off **Start VOCO when you sign in** on the
  **Settings** page. VOCO keeps one entry, `voco-login.desktop`, in your startup
  apps folder, and the snap's recipe names it for snapd. Setup's last step says
  VOCO starts when you sign in. A source build doesn't.

### Changed

- The GNOME panel, now version 22 and on
  [extensions.gnome.org](https://extensions.gnome.org/extension/11710/voco/),
  is split into small modules, each of which cleans up after itself, as its
  reviewers ask. It reads reduced motion from GNOME Shell itself, so it also
  stays still while the Shell holds animations back. It tries again when VOCO
  turns it away because the desktop was too busy to confirm it, where it used
  to stay hidden until VOCO restarted, and offers Stop only once there's a
  dictation to stop. After upgrading, sign out and back in to load it.

### Fixed

- On a processor without AVX2, FMA or F16C, VOCO now says so when it starts and
  names what's missing, with the guided installer's words, instead of
  **Speech model needs attention** or a voice test that couldn't finish. The
  tray and panel read **Processor not supported**, and dictation, the voice test
  and Say it explain why they can't start, without opening the microphone. The
  snap and a package installed with APT or DNF skip the installer's check, so
  this is where they learn it. The store and package descriptions name the
  requirement too.
- The snap's setup continues by itself once the VOCO panel is installed, without
  **Check panel again**. It no longer says to sign out and back in after
  installing the panel, which GNOME loads at once; that's only needed when an
  older copy of the panel is already running.
- The snap's panel step can install the panel without GNOME's browser
  integration, which stock Ubuntu lacks: **Install without the website** copies
  a command that opens GNOME's own install prompt.
- On X11 the snap calls the VOCO panel optional, since it types without it. It
  used to say it types through the panel.
- Setup's last step says to choose **Done** before pressing the shortcut, and,
  where VOCO won't start when you sign in, to open it from your app launcher
  then. It used to say VOCO stays in the tray, which it doesn't while the panel
  shows it.
- In the snap, Help's setup instructions open the snap's own guide, Help no
  longer lists the IBus input source or the Chromium shortcut, which the snap
  doesn't have, and the notice for a missing top bar icon points to **Get the
  VOCO panel**.
- The snap's messages about a turned-off permission also name where to allow it
  in Settings: **Apps**, then **VOCO**, beside the `snap connect` command.
- In the snap on GNOME, when the VOCO panel is missing, setup shows only the
  panel step: what's needed, **Get the VOCO panel** and **Check panel again**.
  It used to add a general setup guide and a Details note repeating it. The
  panel step's buttons are spaced like setup's own.
- Panel setup names an older or newer copy of the VOCO panel in your home
  folder, such as one from extensions.gnome.org, which GNOME loads instead of
  the one the package installed. It used to ask you to sign out and back in
  every time, while GNOME kept loading that copy.
- Install update works on Debian 13, Ubuntu 26.04 and Fedora 44. Their pkexec
  passes the desktop session's umask, usually `0002`, on to VOCO's helper, so
  the folder it copies the release into came out group-writable, and its own
  check refused it. Ubuntu 24.04's pkexec resets the umask, so it wasn't
  affected. The helper now sets its umask itself, and accepts the folder an
  older helper left behind. VOCO 2026.0.66 to 2026.0.68 still run their own
  helper, so on those three systems upgrading from them takes the installer
  command once.

## [2026.0.68] - 2026-11-09

VOCO and its GNOME panel get ready for the Snap Store and extensions.gnome.org.
The [release notes](docs/releases/2026.0.68.md) explain the upgrade: on GNOME,
sign out and back in afterwards.

### Changed

- VOCO and its GNOME companion now talk over `com.sergiopesch.voco.Panel`
  instead of `org.voco.Panel`, a name under the maintainer's own domain, as the
  Snap Store asks of the snap's D-Bus slot. After upgrading, sign out and back
  in: until then the companion stays detached, and VOCO pastes and takes the
  shortcut as it does without it.
- The GNOME panel now releases everything it holds when it's turned off, as
  extensions.gnome.org asks of every extension.

### Removed

- The compatibility paths for a companion older than version 17
  (`ReserveStopShortcut`, the `Changed` signal and `ModifiersClear`). Neither
  side can reach a copy from before the new name, so they could no longer run.

## [2026.0.67] - 2026-11-05

The first release that VOCO 2026.0.66 can install for you with **Install
update**. The [release notes](docs/releases/2026.0.67.md) explain how.

### Fixed

- The release notes, the scope page and the brand guide said nothing is
  downloaded after installation. **Install update** downloads a release when you
  choose it, and they now say so.

## [2026.0.66] - 2026-11-05

**Install update** now updates VOCO for you, after your password, and VOCO
restarts on the new release. This release installs the usual way; the
[release notes](docs/releases/2026.0.66.md) explain how.

### Added

- **Install update** in Settings, under Updates, for the `.deb` and the RPM. It
  downloads the newer release's package and signed checksums from GitHub, checks
  the signature with VOCO's release key and the package's SHA-256, name, version
  and architecture, then installs it with APT or DNF through `pkexec` and a
  packaged helper, after an administrator's password. VOCO then restarts. A
  failure installs nothing and says why. It never runs on its own, never while
  you dictate, and no dictation starts until VOCO restarts. The snap still
  updates through the Snap Store.
- The packages depend on `pkexec` and `gpgv` (`polkit` and `gnupg2-verify` on
  Fedora) and carry the helper `/usr/libexec/voco-update-helper` with its polkit
  action, `com.sergiopesch.voco.update`.

### Changed

- The notification about a new release says to open Settings, then Updates, to
  install it.

## [2026.0.65] - 2026-11-04

Recognition looks further ahead before it writes each word, so VOCO writes fewer
wrong words and uses less processor time, for words that appear a little later.
The [release notes](docs/releases/2026.0.65.md) explain how to upgrade.

### Changed

- Recognition looks 560 ms ahead instead of 160 ms. On VOCO's public test
  clips it wrote a third fewer wrong words and used about a third less
  processor time, and words show about 0.1 s later. Punctuation changed in both
  directions, and sentence ends after a pause are unchanged. My words helps as
  much as before, but a word the recognizer now hears differently may need its
  taught version checked again with **Say it**.
- typescript-eslint 8.72.1, ESLint 10.14.0 and log 0.4.35. For development,
  ESLint's minimatch is now 11.0.3, which fixes
  [GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249);
  VOCO doesn't ship it.

## [2026.0.64] - 2026-10-29

On GNOME Wayland the GNOME panel now presses VOCO's paste keys from inside GNOME
Shell, and its menu can quit VOCO. VOCO can be built as a strict snap for the
Snap Store, the microphone setting shows the system default it uses, and an X11
paste no longer swallows a shortcut pressed just then. The
[release notes](docs/releases/2026.0.64.md) explain how to upgrade.

### Added

- VOCO can be built as a strict snap, `voco`, for the Snap Store, from the same
  staged tree as the `.deb` and the RPM. It types through the VOCO panel on
  GNOME Wayland and through `xdotool` in X11 sessions, has no network access,
  and is updated by the store. Until the store connects them on its own, VOCO
  names the `snap connect` commands for its microphone (`audio-record`) and for
  checking the session it types into (`login-session-observe`); each counts as
  soon as it's connected, except the microphone in an X11 session, where VOCO
  asks to be restarted. The Snap Store gets it on its `edge` channel first.

### Changed

- On GNOME Wayland, the GNOME companion now presses VOCO's paste keys from
  inside GNOME Shell while it's attached, rather than VOCO's own virtual
  keyboard. It sends the same Shift+Insert, refuses while a modifier is held,
  and GNOME turns it off at the lock screen. The companion now asks VOCO for
  its work, so a strictly confined VOCO can use it too, and is version 18:
  after upgrading, run `voco --setup-panel` and sign out and back in. Until
  GNOME loads it, VOCO pastes through its own keyboard.
- The GNOME companion is now `voco-panel@sergiopesch.com`, a name
  extensions.gnome.org can publish. `voco --setup-panel` moves an enabled
  `voco-panel@voco.local` to it; sign out and back in afterwards.
- The companion's description now says what it does on Wayland: it holds VOCO's
  shortcut and presses VOCO's paste keys, Shift+Insert, only when VOCO asks. Its
  metadata names its version in `version-name`, which extensions.gnome.org
  keeps, so panel setup counts a copy from the site as current.
- The GNOME panel's menu ends with **Quit VOCO**, as the tray's does, so VOCO
  can be quit without a terminal while the panel hides the tray. It is greyed
  out while you dictate.
- On Wayland the microphone selector shows **System default (current
  device)** until you choose a microphone, which is the one a recording uses,
  rather than **Choose a microphone**.
- serde_json 1.0.154, icu_normalizer and icu_properties 2.4.0, tauri-build 2.7.2,
  tauri-plugin-global-shortcut 2.4.1, sha2 0.11.1 and cc 1.10.0; @tauri-apps/api
  2.12.4, React 19.3.1, zustand 5.0.16 and Vite 8.3.5; and, for development,
  Playwright 1.64.1, ESLint 10.13.0, typescript-eslint 8.72.0 and Vitest 5.0.5.
- CI caches the system packages it downloads, runs the GNOME companion's suite
  on each Shell with the new paste protocol, proves the confinement it relies on
  with a test snap, and traces the IBus engine's shortcut decisions in the case
  that sometimes loses an Alt+D after WebKit reloads.

### Fixed

- On X11, pressing the shortcut just as VOCO pasted could do nothing: the Shift
  of VOCO's Shift+Insert turned Alt+D into Alt+Shift+D, which isn't the
  shortcut. A paste now waits while Shift, Control, Alt, Super or AltGr is held,
  as it already did on Wayland, and no longer releases and presses a held Alt
  around the paste.

## [2026.0.63] - 2026-10-25

VOCO can check how it hears each word on your My words list and learn the
versions it gets wrong, and setup offers My words after the voice test. Browser
address bars keep every space, GNOME apps get each paste sooner, and the guided
installer finishes on Ubuntu 26.04. The [release notes](docs/releases/2026.0.63.md)
explain how to upgrade.

### Added

- Say it checks a word on the My words page: say it, and VOCO shows what it
  heard, in its own window only. When VOCO heard it wrong, Teach VOCO saves that
  version, and dictation writes your word wherever the recognizer writes it, or
  the one word of a longer entry it misheard. VOCO keeps up to five versions of
  each word and warns before teaching one made only of everyday words. Taught
  versions are never boosted, so recognition doesn't change.
- Setup offers My words after the voice test, with the name on your account
  as the first word to check. Anything else is yours to add, and if you skip
  it, setup says where to find My words later. Four marks beside Setup show the
  step you're on.
- Two commands rerun the evidence behind VOCO's claims.
  `scripts/check-privacy.sh` runs a release build twice in a throwaway Ubuntu
  26.04 container and dictates a public clip each time: offline with update
  checks off, where no process may reach the internet or DNS, and online with
  them on, where only `api.github.com` may be reached and the speech worker
  reaches nothing. In both, a microphone stream may exist only while dictation
  runs. `scripts/check-speech.sh` measures recognition through the real worker:
  the accuracy gate, word error rate, latency and My words, and with `--against`
  another commit's worker beside this one.
- The [pause study](research/pause-sentence-ends-2026-10/README.md), with its
  pre-registration, harness and every run's results, measures why VOCO doesn't
  end sentences where you pause.

### Changed

- On GNOME, dictation types sooner. VOCO used to wait 150 ms after each paste
  before the next one, in case the app was slow to take it; now it sees when
  the app has read each paste and pastes the next words straight away. It still
  waits the 150 ms on other desktops, and on GNOME when it can't tell.
- The README qualifies its claims, and a new page,
  [What VOCO doesn't do](docs/scope.md), lists what VOCO leaves out on purpose
  and the limits it has today.
- VOCO's own copy of the My words rules uses icu_normalizer 2.1.1 and
  icu_properties 2.1.2 for Unicode's composition and letter categories.
- Tokio 1.51.6 and mio 1.2.4, past the AsyncFd I/O-safety advisory
  RUSTSEC-2026-0386. VOCO's code never creates an AsyncFd, and inotify, the only
  dependency built to use one, does so only in a stream API VOCO doesn't call.
- CI runs the speech worker from exactly the files a package ships, pulls its
  Debian 13 image and the privacy check's image from Microsoft's mirror of
  Docker's images, retries downloads for a minute and stops a package
  installation after 10 minutes. Two tests wait for what they check rather than
  a fixed time, and the xclip stand-in tests no longer fail now and then with
  "Text file busy".

### Removed

- The macOS and Windows icons left over from the app template. VOCO builds only
  Linux packages.

### Fixed

- A second dictation into the same field ran into the first, as in
  "friend.Go". When a dictation ends a sentence and VOCO typed all of it, Stop
  now adds one space after it, so what comes next starts apart. Rich-text fields
  may keep that space as a no-break space.
- On a heavily loaded GNOME desktop, a paste could carry the phrase before it.
  VOCO now waits, at most 100 ms, until GNOME has taken the new text before it
  pastes.
- In Chromium's address bar, in Chrome, Brave, Edge and the like, words you
  said after a pause ran into the previous word, because the address bar strips
  the spaces around pasted text. VOCO now ends each paste inside your words, so
  the address bar keeps every space, and Chromium's rich-text fields, such as an
  email body, get an ordinary space between words and at most one no-break
  space after a pause. While you speak, the last letter waits for your next
  words, or appears when you pause for about a second.
- If VOCO's window crashed (WebKit runs it in a process of its own), VOCO
  stayed at Listening and the shortcut did nothing until VOCO was restarted.
  VOCO now loads the window again within a second, says so if you were
  dictating, and keeps what it heard in Review. If it crashes again after three
  reloads in five minutes, VOCO leaves it closed and asks you to open VOCO again.
- My words accepts a name with accents that have no letter of their own, such
  as the Yoruba Adéṣọ̀lá, with up to three on a letter. Settings, VOCO and the
  speech worker now also agree on which characters are letters, and on an
  accent stored as a separate mark, as a hand-edited settings file can hold:
  each composes accents (NFC) before it checks a word.
- On Ubuntu 26.04 the guided installer stopped at "Package setup" and never
  finished. Ubuntu 26.04's sudo, sudo-rs, runs a command whose output feeds a
  pipe in the background of its own terminal and passes it no input. APT reads
  the terminal just before dpkg starts, so its child was stopped (SIGTTIN), and
  sudo-rs continued only the command it started. Under sudo-rs APT now reads
  nothing from the terminal, so the installer keeps its display: debconf takes
  its defaults and dpkg keeps a configuration file someone changed. If APT
  fails, it runs again on the terminal, where it can ask.
- Sway and other compositors started from a text console report their session
  as tty, and VOCO took the X11 route there, asking for xclip and xdotool. It now
  takes the Wayland route and types into that console's login, and the guided
  installer opens VOCO afterwards. With no desktop session at all, VOCO says so
  instead of asking for the X11 helpers.
- The installer's display no longer gives way to the routine messages of
  update-alternatives and needrestart. They go to the installation log; their
  warnings, a pending kernel or services to restart, still show.
- Going back to an earlier release and upgrading again no longer loses
  settings. An earlier release removes the settings it doesn't know: 2026.0.62
  the taught versions, and 2026.0.61 also My words, the spelling and the update
  check choice, so update checks came back on. VOCO now keeps a copy of its
  settings, `config.json.last`, and brings them back from it, unless you reset
  the settings in between. A taught version that no longer fits the list is
  left out. Reset now also deletes that copy and the backups of earlier resets.
- After a fresh install on GNOME, setup's last step said to press Alt+D. Until
  the GNOME panel loads at the next login, though, Alt+D also reaches the app
  you dictate into: a browser moves to its address bar and a terminal deletes a
  word. While that's so, the step now leads with VOCO's note to sign out and
  back in.

## [2026.0.62] - 2026-10-11

VOCO introduces itself as the voice layer for Linux, starting with dictation. It
writes British or American spelling and the names and terms you list in My
words, and the installer opens with VOCO's microphone and name. Locking the screen now stops dictation, the speech worker
can't open sockets, update checks can wait until you ask, and the GNOME
panel runs on GNOME 51. VOCO's app framework and build tools are up to date. The
[release notes](docs/releases/2026.0.62.md) explain how to upgrade.

### Added

- VOCO follows the screen lock of the session it started in, through logind's
  `LockedHint`. Locking the screen stops a dictation with "Dictation stopped",
  and while the screen is locked VOCO sends no paste keys and no shortcut starts
  dictation.
- The speech worker runs confined. Python starts with `-E -s -B`, so it ignores
  `PYTHON*` variables and the user's site-packages and writes no bytecode; every
  descriptor beyond the worker's standard streams closes on exec; it starts with
  only the environment variables it reads; and a seccomp filter refuses every
  socket and socket pair, Unix ones included, and io_uring. The
  full-application test checks the running worker's filter and environment.
- **English spelling.** Setup first asks which English you write, with British
  preselected, and the **Settings** page can change it to American or leave
  words as recognised. The speech worker changes only VarCon 2020.12.07's
  unambiguous forms, never names or words whose spelling depends on meaning, and
  pastes only text that can no longer change, so dictation stays append-only.
  Earlier setups spell British too, and the popover says so until they choose.
- **My words**, a Settings page for up to 100 names and terms. The recognizer
  leans toward them through NeMo-Speech.cpp's word boosting, at a pinned
  strength, and the speech worker writes each occurrence as listed, matching
  without case or accents and joining words it split. Spelling never converts a
  listed word, an empty list leaves recognition unchanged, delivery stays
  append-only, and the list never reaches logs, metrics or Review.
- **Update checks** on the **Updates** page: **When VOCO starts**, the default,
  or **Only when I choose**, which asks GitHub only when you choose **Check for
  updates**.
- The GNOME panel supports GNOME 51, which Fedora 45 ships. Its code is
  unchanged; the metadata and setup admit the new major after the companion
  suite passed on GNOME Shell 51.0. A GNOME 51 Companion CI job builds that Shell
  from a digest-pinned Fedora 45 image and runs the suite in rootless Podman, and
  AGENTS.md now asks for each new GNOME major within four weeks of its release.
- The [engine benchmark](research/engine-benchmark-2026-10/README.md) behind
  VOCO's choice of Nemotron English at a 160 ms step: the report, the harness
  and every run's per-utterance results, on 311 public utterances.

### Changed

- In terminals with 24-bit colour, the guided installer opens with VOCO's
  microphone and name on a graphite card: the microphone, drawn from the brand
  symbol, appears behind a silver line, the letters glide in and the tagline
  writes itself in, while the checks and the download carry on. Terminals that
  show kitty graphics, such as Ghostty, show the microphone as a picture; others
  draw it in the block symbols they draw best. Other terminals keep the compact
  view.
- VOCO's message is "Dictation is the first step. We're building the voice layer
  for Linux: private, local, and under your control.", followed by where VOCO is
  today: private dictation. The README, the banner, the installer header, the
  release page and the package, AppStream and desktop entry descriptions use it,
  and the desktop entry gains search keywords: dictation, voice, speech,
  speech-to-text and typing.
- The space that joins a phrase to the previous one is pasted with the words,
  not sent as its own Space key, so VOCO's virtual keyboard declares only Shift
  and Insert. A Space key press can activate a focused button or checkbox; a
  paste can't. Chromium's address bar trims the pasted space, so there a
  continuing phrase now joins the previous word.
- The model file carries the SentencePiece tokenizer from NVIDIA's checkpoint
  of the same model, as its `asr.tokenizer.spm_model` entry, which the
  recognizer needs to boost phrases. The weights and every other entry are
  NVIDIA's, and recognition is unchanged.

- Tauri 2.12.2, tauri-build 2.7.1 and tauri-plugin-global-shortcut 2.4.0. Tauri
  2.12 uses tray-icon 0.25 and muda 0.20, so the vendored tray-icon is now 0.25.1,
  with the same patch for fixed, caller-owned icon files.
- Rust 1.99.0, CI's toolchain, and Tauri CLI 2.12.1, which builds the Debian
  package.
- `@tauri-apps/api` 2.12.1, Vite 8.3.3, `@vitejs/plugin-react` 6.1.2, ESLint
  10.12.0, typescript-eslint 8.71.1 and Vitest 5.0.3.
- CI pulls its Debian 13 image from Docker's mirror on Amazon ECR Public, because
  Docker Hub rate-limits hosted runners, and Frontend Checks and GNOME 50 Companion
  allow for a slow apt mirror.

### Fixed

- Opening VOCO from the app menu when it isn't running shows its popover, as it
  does when VOCO is running. Before, VOCO started silently in the tray, so the
  click seemed to do nothing. A start from a terminal or a login autostart still
  stays in the tray.
- VOCO asks GitHub about releases once at startup. With nothing cached, it used
  to ask twice: when it finished starting and again a moment later.

## [2026.0.61] - 2026-10-09

VOCO types on Wayland through its own virtual keyboard and supports Ubuntu 24.04
and 26.04, Debian 13 and Fedora 44. This release also brings the changes prepared
for 2026.0.60, which wasn't published: dictation pastes into the focused app, and
Review keeps a dictation VOCO couldn't finish. The
[release notes](docs/releases/2026.0.61.md) explain how to upgrade.

### Added

- Fedora 44 support: `voco-<version>-1.x86_64.rpm`, built from the same files as
  the Debian package and covered by the same signed checksums. The guided
  installer installs it with DNF.
- Ubuntu 26.04 and Debian 13 support, alongside Ubuntu 24.04.
- VOCO's own virtual keyboard for Wayland paste keys, "VOCO virtual keyboard".
  The package installs a udev rule that gives the person at the computer access
  to `/dev/uinput`, so there is no input service, daemon or group to set up.
- Before copying and sending Wayland paste keys, VOCO checks its originating
  desktop session and stops the paste if logind reports it inactive. Unavailable
  status permits pasting; a switch after the check can still redirect keys.
- **Your shortcut can't reach VOCO yet**, once per launch on Wayland, when no
  keyboard is readable and neither the GNOME panel nor the IBus input source
  takes Alt+D. It names the fix.
- **VOCO has no icon in the top bar**, once per launch, when neither the GNOME
  panel nor a tray host is running, as on stock Debian 13 and Fedora 44 GNOME.
- CI runs the companion regression on GNOME 50, the speech runtime, IBus and
  worker tests and the speech baseline in Debian 13 and Fedora 44 containers,
  and both GNOME Wayland delivery suites through the real virtual keyboard.
- **Review**, in the tray menu and the GNOME panel menu. While you dictate, VOCO
  keeps a private copy of the text and deletes it when the dictation ends normally.
  After an unexpected exit, the next start lists it as an **Interrupted dictation**
  with **Copy transcript** and **Discard**. Review keeps the five most recent
  entries, takes keyboard focus when it opens, and its Copy also sets the primary
  selection.
- **Settings** in the tray menu.
- A clipboard fallback when a paste fails. VOCO shows **VOCO stopped typing** and
  keeps listening; at Stop it copies the words it didn't type, with the space that
  joins them to the rest, and says whether some may already be in the app. If the
  copy fails too, the dictation goes to Review. A Chromium field that loses focus
  keeps the words it took, and Stop copies the rest the same way.
- **Crash recovery unavailable**, once per launch, when VOCO can't keep its copy of
  the text. Dictation continues.
- **Your shortcut also reached the app**, once per launch on Wayland, when Alt+D or
  Alt+Shift+D also acted in the app you were typing in. It names the fix: enable or
  reconnect the GNOME panel, or bind another shortcut to `voco --toggle`.
- `/usr/share/doc/voco/copyright` in the package: VOCO's MIT License, with a pointer
  to the runtime, model and patched-library notices beside it.
- CI installs its packages without Recommends, and the application suites
  start as soon as VOCO reports ready rather than after a fixed wait.
- A CI job, Application, that runs the release build of `voco` and
  `voco-browser-host` with the speech runtime through the GNOME panel,
  full-application, Wayland, Chromium field and toolbar suites. The delivery suites
  also run on a nested GNOME Wayland desktop, and the speech baseline checks a Stop
  packet of one sample.

### Changed

- Dictation pastes into the app that has keyboard focus. VOCO puts each phrase on
  the clipboard and the primary selection and presses Shift+Insert, with `xdotool`
  on X11 and its own virtual keyboard on Wayland, so terminals, browsers and native
  text fields take the same path and text follows focus. A paste VOCO can't
  confirm stops live typing and is never replayed as keys.
- GNOME companion 15, for GNOME 46, 48 and 50. It is one pill that shares GNOME's
  hover, focus and open-menu highlight and carries VOCO's tint, with even margins
  in both text directions. A primary click anywhere on it stops dictation or opens
  Settings; other buttons, the Menu key and Shift+F10 open the menu. On Wayland it
  keeps Alt+D and Alt+Shift+D out of the focused app at every status, idle
  included, and it is recommended rather than required. After upgrading, run
  `voco --setup-panel` again, then sign out and back in.
- The guided installer installs only the VOCO package, with APT or DNF, then
  checks the paste prerequisites without sending keys. It no longer writes or
  migrates VOCO's settings: VOCO creates `~/.config/voco/config.json` at first
  launch and copies an older `~/.config/voice/config.json` then. Before it
  downloads anything, it refuses glibc older than 2.39 or a processor without
  AVX2, FMA or F16C, and names what is missing.
- A recording that stops before any words were recognized says **Nothing was
  typed** and why, instead of that some words may be missing. VOCO logs the reason
  capture stopped.
- Before it pastes, VOCO waits up to 1.5 seconds for the shortcut's keys to be
  released, so a held Alt can't turn Shift+Insert into another shortcut. On X11 the
  shortcut acts when you release it.
- At launch the tray reads "VOCO — Initializing…" with the busy icon until the
  first desktop check finishes, instead of flashing a setup warning. If that check
  fails, the tray reads "VOCO — Desktop setup needed" and VOCO checks once more
  after 2 seconds.
- The tray menu is in sentence case: Start dictation, Stop dictation, Change
  shortcut and Custom shortcut…. While VOCO transcribes, the status line says so
  and Start dictation is disabled.
- Notices say what VOCO did. A recording VOCO can't confirm is complete is announced
  once, at Start, as **Dictation won't be typed**, and is discarded. A live failure
  isn't repeated at Stop, Hide to tray notifies once per launch, a new dictation
  clears earlier notices, and an interruption is announced even after an earlier
  notice.
- Messages send you to "VOCO's menu", which is the tray or the GNOME panel, and a
  denied microphone names **Retry microphone access**.
- The startup notice for an invalid shortcut names the shortcut VOCO fell back to,
  Alt+D. If VOCO can't load your settings or save the reset, it says dictation is
  paused and to open VOCO.
- A failed voice test reads **Needs attention** with the reason, and Test again
  records a new sample.
- On Wayland, choosing a microphone in Settings uses it at once, with no separate
  confirmation.
- On Wayland, VOCO no longer registers a custom shortcut through XWayland, which
  reported it as working when the desktop might never deliver it. Bind a custom
  shortcut to `voco --toggle` in your desktop's keyboard settings; Settings and
  **Help** say so.
- VOCO wakes less often. Each speech request reaches the worker in one write
  rather than thousands of small ones, and with `VOCO_PERFORMANCE_LOG` and
  `VOCO_HOTKEY_TRACE` unset the window no longer sends diagnostics that VOCO
  discarded. Each paste notices its clipboard and key helpers exit within 1 ms
  rather than 5 ms. Idle native capture polls the sound server every 250 ms
  rather than 5 ms; the desktop check reuses a GNOME companion check for up to
  20 seconds, or 2 seconds after a failure, and isn't run at all outside GNOME; the tray meter ticks every 90 ms rather
  than 33 ms, and only while the tray icon is visible; and the window doesn't
  re-render for each audio level, recognition update or unchanged status poll.
- Settings → Updates gives instructions for GitHub Release and Source installs. An
  install channel saved as AppImage, Flatpak or Snap reads as GitHub Release.
- `apt show voco` describes VOCO as the AppStream listing does.
- Releases are assembled, verified and signed on the maintainer's computer with
  `scripts/assemble-release.sh`, from a signed tag whose commit passed CI. It writes
  provenance and validation records and signed checksum manifests for both
  packages, and uploads nothing.
- `bash scripts/setup.sh --install` checks the provisioned speech runtime, never
  downloading one, then builds, assembles, verifies and installs the complete
  package with APT. Setup installs the worker's NumPy and the C compiler the build
  needs, installs Tauri CLI 2.10.1 when it is missing and warns about any other
  version, and names rustup rather than piping its installer into a shell. It asks
  for the sudo password before its progress line, shows APT's errors when APT
  fails, skips APT when nothing is missing in development mode, and no longer
  writes a linker override into the checkout.
- `npm test` runs `scripts/test-unit.sh`. `package.json` and `Cargo.toml` declare
  the MIT license and the repository, and `Cargo.toml` sets `rust-version` to
  1.94.0, CI's toolchain.
- Tauri 2.11.6 and Vite 8.3.1.
- The third-party notices name the vendored tray-icon 0.24.2 and global-hotkey
  0.8.0.

- The VOCO window no longer holds global-shortcut and window-decoration
  permissions it never used, and the VOCO Dictation input source accepts requests
  of up to 64 KiB rather than 4 MB.
- `report-speech-performance.py` names speech worker failures with the same codes
  in both record types, and still counts older logs' codes.
- `VOCO_SILENCE_GATE` accepts only `off` and `zero`. Any other value stops the
  speech worker at startup instead of reporting Ready and failing every Start.

### Removed

- Wayland paste through ydotool: `voco-ydotoold.service`, its launcher and
  migration, the private legacy `ydotoold`, `voco --setup-desktop-input`, and the
  `ydotool` and `ydotoold` package recommendations. On its first Wayland launch
  after the upgrade, VOCO removes its own old service's enablement and stops it.
- The `procps` and `python3-psutil` dependencies. The speech worker's opt-in
  performance log reads CPU and memory use from the kernel.
- The Flatpak, Snap, AppImage and Arch recipes, the previous RPM recipe and the
  SentencePiece companion recipes. VOCO ships the Debian package and the Fedora
  RPM, both from one staged tree, and keeps its libsentencepiece0 dependency.
- The hosted release workflow and the signing wizard. `ci.yml` is the only
  workflow, and it never assembles or signs a release.
- The output settings `insertionStrategy`, `transcriptTarget`, `liveCursorMode`,
  `transcriptEnhancement` and `voiceProfile`. An older config still loads, the next
  save drops them, and changes that name them are rejected.
- Per-app routing: the focus probe, the desktop target helper, target observation
  and the X11 focus lease in the vendored shortcut crate.
- IBus text mutation, which the engine's protocol always rejected. The IBus engine
  only watches for the shortcut.
- Code nothing could reach: the second recognition pass over kept audio, the debug
  capture that saved a WAV and a transcript timeline, the Moonshine research
  adapter, the OpenMP worker backend and the evaluation scripts for removed worker
  modes.
- AT-SPI from the package dependencies, and `docs/guide`, `docs/testing` and
  `docs/release-assets` from the package.
- The dated test reports, audits, decision records and benchmark assets in `docs/`,
  and the release notes before 2026.0.61. Each release's tag keeps the documents
  its notes link to.
- ripgrep from CI and the scripts.
- The undocumented `VOCO_TRAY_DEBUG` and `VOICE_TRAY_DEBUG` variables. The tray's
  update line is logged at `RUST_LOG=debug`.
- The popover's Cancel dictation button and in-dictation cues, which no way of
  opening the popover during a dictation could reach.

### Fixed

- Opening VOCO from the app menu left GNOME's busy cursor spinning for about 15
  seconds after every start, because the desktop entry asked for startup
  notification, which a tray app that starts without a window never completes.
  The entry now turns it off.
- After a distribution upgrade to a newer GNOME, panel setup reported the old
  copy GNOME had marked out of date as **GNOME could not load the VOCO panel** and
  couldn't turn the panel on, so setup had to be run again after signing in. It now
  turns the panel on and says to sign out and back in.
- After an upgrade to Ubuntu 26.04, whose `ydotool` package starts its own
  `ydotool.service`, VOCO's input service could restart in a loop and VOCO
  refused to start, saying the service had a pending transition. VOCO no longer
  uses that service.
- With no microphone chosen, the tray and the GNOME panel said **Microphone setup
  required** and the tray disabled Start until you chose one, although Start
  uses the system default microphone. VOCO now reads **Ready · microphone checks
  on first use**.
- In the GNOME top bar, the microphone stays still when the live bars open or close,
  and the tint fades in and out. GNOME's own privacy indicator can still shift the
  icons.
- The tray icon no longer changes size when dictation starts or stops, because
  Ready has no label either.
- Native capture fails a recording that loses a material amount of audio, or gets
  no audio within 5 seconds, instead of losing it silently.
- Messages no longer mention a Retry transcription control, or recovery after a
  stalled capture, that doesn't exist. A stalled capture ends the dictation and
  clears its audio and text.
- An empty or relative `XDG_STATE_HOME` is ignored, as the XDG spec requires, so
  the crash journal and logs no longer land in the working directory.
- The installer keeps its log, and says where it is, when it finishes but desktop
  setup still needs you (exit status 2).
- On Wayland, the Alt+D shortcut could miss a press while VOCO looked for an IBus
  input source that wasn't running, or waited for a slow one to answer.
- Unplugging a keyboard while VOCO resynchronized it could leave the Alt+D
  shortcut dead on the other keyboards.
- A shortcut press through the IBus input source while the window reloaded was
  lost. It now applies once the window is ready, as on every other route.
- While a VOCO window was open, VOCO reset the permissions of `~/.config/voco` and
  `config.json` every second, so a private settings folder or file that was
  read-only failed to load. VOCO now changes a mode only when it isn't private.
- Saving the update check's cache blocked the tray and the window while the file
  synced to disk.
- The GNOME panel looked ready while the speech model was still warming up. It
  now reads **Starting VOCO** until the model is ready.
- Each launch left about 70 tray icon files in `$XDG_RUNTIME_DIR/voco` until
  logout. VOCO now removes the folders earlier runs left there.
- If VOCO couldn't write its tray icons at startup, it failed later, when its
  window loaded. It now says **VOCO could not start** with the reason.
- On X11 the microphone meters read nearly flat for ordinary speech. They now use
  the same scale as on Wayland.
- In a Chromium exact field, Stop reported **Dictation interrupted** when every
  word was typed and the field then lost focus or changed.
- Opening VOCO from the app menu, the tray or Review just as a dictation started
  could show a window over it.
- After a microphone failed to start, choosing a microphone from the old list
  seemed to work, then the next Start failed. The choice now fails at once with
  **Source selection is stale**.
- When restoring the previous shortcut also failed, the error said "the previous
  hotkey" instead of naming it.
- **Record keys** in Settings saved a shifted digit or symbol, or a letter on a
  non-Latin layout, as the typed character, which the shortcut check rejects. It
  now records the key you press, such as Ctrl+Shift+1 or Ctrl+Alt+D on a
  Cyrillic layout.
- When a shortcut or microphone couldn't be saved, Settings said only that VOCO
  could not save those settings. It now gives VOCO's reason under the field.
- After an upgrade from 2026.0.59 with the GNOME panel on, the installer showed a
  generic warning that said the tray menu remains available, which isn't true on
  Debian 13 or Fedora 44. It now says to sign out and back in to load the panel.
- The docs said plain PulseAudio is enough. On Wayland VOCO needs PipeWire's
  PulseAudio service, `pipewire-pulse`, which all four supported systems use by
  default.

## Earlier releases

The [GitHub releases](https://github.com/sergiopesch/voco/releases) page lists the
releases before 2026.0.61, each with its signed tag and assets.

[2026.0.82]: https://github.com/sergiopesch/voco/compare/voco.2026.0.81...voco.2026.0.82
[2026.0.81]: https://github.com/sergiopesch/voco/compare/voco.2026.0.80...voco.2026.0.81
[2026.0.80]: https://github.com/sergiopesch/voco/compare/voco.2026.0.79...voco.2026.0.80
[2026.0.79]: https://github.com/sergiopesch/voco/compare/voco.2026.0.78...voco.2026.0.79
[2026.0.78]: https://github.com/sergiopesch/voco/compare/voco.2026.0.77...voco.2026.0.78
[2026.0.77]: https://github.com/sergiopesch/voco/compare/voco.2026.0.76...voco.2026.0.77
[2026.0.76]: https://github.com/sergiopesch/voco/compare/voco.2026.0.75...voco.2026.0.76
[2026.0.75]: https://github.com/sergiopesch/voco/compare/voco.2026.0.74...voco.2026.0.75
[2026.0.74]: https://github.com/sergiopesch/voco/compare/voco.2026.0.73...voco.2026.0.74
[2026.0.73]: https://github.com/sergiopesch/voco/compare/voco.2026.0.72...voco.2026.0.73
[2026.0.72]: https://github.com/sergiopesch/voco/compare/voco.2026.0.71...voco.2026.0.72
[2026.0.71]: https://github.com/sergiopesch/voco/compare/voco.2026.0.70...voco.2026.0.71
[2026.0.70]: https://github.com/sergiopesch/voco/compare/voco.2026.0.69...voco.2026.0.70
[2026.0.69]: https://github.com/sergiopesch/voco/compare/voco.2026.0.68...voco.2026.0.69
[2026.0.68]: https://github.com/sergiopesch/voco/compare/voco.2026.0.67...voco.2026.0.68
[2026.0.67]: https://github.com/sergiopesch/voco/compare/voco.2026.0.66...voco.2026.0.67
[2026.0.66]: https://github.com/sergiopesch/voco/compare/voco.2026.0.65...voco.2026.0.66
[2026.0.65]: https://github.com/sergiopesch/voco/compare/voco.2026.0.64...voco.2026.0.65
[2026.0.64]: https://github.com/sergiopesch/voco/compare/voco.2026.0.63...voco.2026.0.64
[2026.0.63]: https://github.com/sergiopesch/voco/compare/voco.2026.0.62...voco.2026.0.63
[2026.0.62]: https://github.com/sergiopesch/voco/compare/voco.2026.0.61...voco.2026.0.62
[2026.0.61]: https://github.com/sergiopesch/voco/compare/voco.2026.0.59...voco.2026.0.61
