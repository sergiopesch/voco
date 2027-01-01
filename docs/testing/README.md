# Testing

VOCO's automated tests never touch the desktop you work in: renderer suites mock
the microphone, desktop suites play public speech into private audio servers and
displays, and speech suites feed audio straight to the worker. `npm test` runs
the quick checks and the rest are separate steps. A person with a physical
microphone finishes with the [manual acceptance](#manual-acceptance) check.
[CONTRIBUTING.md](../../CONTRIBUTING.md#prerequisites) lists the tools.

## npm test

`npm test` runs `scripts/test-unit.sh`, which needs no microphone, speech model
or desktop session and stops at the first failure:

| Group | Steps |
| --- | --- |
| Source provenance | `verify-speech-engine.py`, which finds no second speech engine in shipping source or dependency metadata; `verify-tray-backport.py` and `verify-shortcut-backport.py`, which check the vendored tray and shortcut crates against upstream and that the app resolves only those copies |
| Speech reports, the package assembler and the speech runtime | `test:dictation-quality`, `test:dictation-quality-events`, `test:speech-report`, `test:speech-package` (the package assembler, the model's tokenizer, the Debian maintainer script, the systemd drop-ins, and the RPM and snap checks), `test:speech-runtime` (the worker's unit tests), `test-report-performance.py` and `test-check-privacy.py` |
| Capture and desktop integration | `test-panel-setup.py`, `audio-worklet-capture.test.mjs`, `test:native-capture-audit`, `test:ibus`, `test-native-kde-identity.py` and `test-speech-worker.py` |
| Dictation scoring and evaluation tools | `comparative-dictation.test.mjs`, `test-audio-continuity.py`, `speech-score.test.mjs`, `speech-integrity.test.mjs`, `speech-continuity.test.mjs`, `browser-long-accuracy.test.mjs`, `browser-capture-lifecycle.test.mjs` and `test:dictation-evaluation` |
| The desktop app | Vitest, as `vitest run` in `apps/desktop` |

Names with a colon are npm scripts; the others are in `scripts/`. The worker's
tests run under `/usr/bin/python3` with NumPy, and `test:ibus` needs
python3-gi and gir1.2-ibus-1.0. The evaluation tests make no network requests.

## Types, lint and Rust

`npm run check` runs `tsc --noEmit` and `npm run lint` runs ESLint, both in
`apps/desktop`. `npm run verify:devops` checks script syntax, package metadata,
the CI workflow rules and the installer, then rehearses a release, as the
[release process](../release-process.md#what-ci-checks) describes. Clippy with
every feature embeds the built interface, so build that first:

```bash
npm --workspace @voco/desktop run build:frontend
cd apps/desktop/src-tauri
cargo fmt --check
cargo clippy --locked --all-targets --all-features -- -D warnings
cargo test --locked --all-targets --features update-helper
```

A release build fails to compile without the `custom-protocol` feature, which CI
and `scripts/build-desktop.sh` turn on. `python3 scripts/verify-glib-backport.py`
checks that `vendor/glib` is the upstream release plus one upstream fix and that
the app resolves only that copy; `scripts/test-glib-variant.py --output NEW-DIR`
tests it with release optimization. `cargo test` runs no test of the vendored
crates, so `python3 scripts/test-shortcut-actor.py` runs those of
`vendor/global-hotkey`: the X11 shortcut actor and how it finds a shortcut's key
in a keyboard layout. It leaves out the crate's examples with their windowing
libraries, takes only versions the app's `Cargo.lock` has and needs no display.
All three work offline, from crates Cargo has fetched.
`npm run test:native-capture-callbacks` compiles VOCO's C capture code against
libpulse, with `CC` or `cc`, and runs its callbacks with no audio server.

## Renderer suites

These load VOCO's interface from a local Vite server into Playwright's Chromium,
which `npx playwright install --with-deps chromium` installs. The dictation,
microphone and native-capture suites run the real app, hooks and store with every
microphone, clipboard and native call mocked; none opens a microphone.

| Command | Covers |
| --- | --- |
| `npm run test:dictation-renderer` | Recording into native and browser fields, progressive paste, Stop, cancellation and paste failures, including five minutes of simulated audio in 100 ms packets with a paste failure at two minutes |
| `npm run test:microphone-renderer` | Microphone permission, device discovery, retries and the level preview |
| `npm run test:native-capture-renderer` | Native source selection, capture-failure recovery, and Review from the menus, Help, the popover and setup; with `VOCO_RENDERER_SUITE=onboarding`, the setup voice test |
| `npm run test:english-spelling-renderer` | The English spelling choice in setup and Settings, and the voice test's sentence |
| `npm run test:my-words-renderer` | My words in Settings: entries, the rules checked before saving, a full list, and Say it with its taught versions |
| `npm run test:setup-words-renderer` | Setup's My words step: the account's name, Say it, everyday words, skipping, and setup put away in it while My words changes; and its last screen, with Done after a dictation, a microphone that failed and a save that failed |
| `npm run test:update-checks-renderer` | The startup update check's switch, Check for updates and Install update; the Shortcut page, with the snap's shortcut and what **Record keys** keeps while the desktop check changes; the start at login switch; Report a problem; and what is said where the browser opens no page |
| `npm run test:brand-motion` | The setup, popover, settings and Review surfaces with synthetic state, as [Branding](../branding.md#check-the-presentation) describes |
| `npm run test:chromium-exact-field` | The extension's scripts against a mock `chrome` API, then the extension in Chromium with a local page; the [Chromium extension](../../integrations/chromium/README.md#files-and-tests) README covers `--native`, which adds the real host |
| `node --test scripts/test-panel-model.mjs` | The GNOME companion's presentation model, in Node |

`VOCO_RENDERER_EVIDENCE_DIR` receives screenshots and results. The microphone,
native-capture and brand-motion suites require it and create it, so name a new
directory whose parent exists.

## Isolated desktop suites

These run real programs: GNOME Shell, Weston, Xvfb, IBus, PulseAudio, Chromium
and the app itself. Each suite runs in Bubblewrap with private network, IPC, PID
and UTS namespaces and starts the display, D-Bus, IBus or audio servers it needs,
so nothing reaches your session. CI runs them through
`scripts/test-private-ibus-engine-hosted.sh`, which works only on GitHub Actions,
where it relaxes Ubuntu's AppArmor limit on unprivileged user namespaces for the
test and then restores it. Locally, run the named script with the same variables.
Suites that type through VOCO's virtual keyboard also need the
[uinput bridge](#the-uinput-bridge), which runs only on a disposable machine.

| Wrapper option | Script | What runs |
| --- | --- | --- |
| None | `test-private-ibus-engine.sh` | VOCO's IBus engine against a private IBus daemon, with no display or session bus |
| `--gnome-panel` | `test-gnome-panel.sh` | GNOME Shell with the [companion](../../integrations/gnome/README.md#files-and-tests) and synthetic app status; with `VOCO_PANEL_APP_BINARY`, the app's tray bridge too, or only the bridge with `VOCO_PANEL_SUITE=bridge` |
| `--gnome-portals` | `test-gnome-portals.sh` | GNOME Shell 50 with PipeWire, xdg-desktop-portal, its GNOME backend and GNOME's media keys daemon, and the snap's [typing and shortcut code](#the-portal-suite) through the lib test binary that `VOCO_PORTAL_TEST_BINARY` names |
| `--native-desktop` | `test-native-desktop.sh` | Real GTK and WebKit widgets with private X11, D-Bus and IBus |
| `--native-wayland` | `test-native-wayland.sh` | Real Wayland surfaces in headless Weston; with `VOCO_WAYLAND_APP_BINARY`, the app starting, opening and quitting from its tray. A run whose Weston died by a signal is run again, five times at most, and keeps that attempt's evidence in `compositor-crash-N/` |
| `--native-pulse-latency` | `test-native-capture-pulse-latency.py` | VOCO's C capture from a private PulseAudio whose fixture source carries the `object.serial` PipeWire would set: a short clip, a long clip, and a starved run that must fail with `capture-duration-deficit` |
| `--application-delivery`, `--browser-delivery` | `test-application-delivery.sh` | Paste into desktop programs and into Chromium, below |
| `--full-application` | `test-native-desktop.sh` with `VOCO_NATIVE_APP_BINARY` | The app capturing a clip from a private PulseAudio and pasting into GTK fields |
| `--browser-application`, `--browser-toolbar` | `test-browser-full-app.sh`, `test-browser-toolbar-app.sh` | The app, extension and host dictating into an exact Chromium field, started with Alt+Shift+V or the toolbar button |

`npm run test:private-ibus`, `test:native-desktop`, `test:application-delivery`,
`test:browser-delivery` and `test:browser-full-app` run the matching scripts. Give
each suite a new evidence directory; the wrapper requires one for all but the IBus
engine, native desktop and delivery suites. `VOCO_NATIVE_DEPS` and
`VOCO_WAYLAND_DEPS` name the `usr` directory holding Xvfb and Weston, usually `/usr`.

The full-application, Wayland and browser suites run the release build with the
[provisioned runtime](../linux-packaging.md#runtime-provisioning), checked
against `MODEL-IDENTITY.json` and `NATIVE-BUILD.json`. `--full-application`
runs in a private X11 session with a PulseAudio fixture. The fixture's source
carries a PipeWire serial, as every source of PipeWire's PulseAudio service
does, so VOCO's own recorder captures, and each case fails if another did. It
has sixteen cases:
- **`delivery`:** one field keeps focus and gets the words exactly once.
- **`focus-switch`:** focus moves mid-recording, and each field keeps only what
  was pasted while it had focus.
- **`spelling`:** settings without a spelling choice write British.
- **`lock`:** a fake logind on a private system bus (`fixtures/fake-logind.py`)
  serves the session, locked when VOCO starts. The shortcut starts nothing until
  it unlocks. A lock then stops a running dictation, the clip reaches no field,
  and after unlocking a dictation delivers as in `delivery`. On the same bus a
  stand-in for RealtimeKit (`fixtures/fake-realtimekit.py`) must be asked for a
  higher priority for each of the speech worker's threads that recognize, and
  for no other.
- **`screensaver`:** a stand-in for xfce4-screensaver
  (`fixtures/fake-screensaver.py`), which locks Xfce without telling logind,
  takes its name on the session bus after VOCO started, already active. The
  shortcut starts nothing until it is dismissed. Its `ActiveChanged` then stops
  a running dictation and the clip reaches no field. Killed while active, it
  locks nothing any more, and a dictation delivers as in `delivery`.
- **`lockers`:** three lockers that give VOCO neither a hint nor a bus name,
  with the fake logind serving the session, unlocked. A program named
  swaylock, a copy of `sleep`, starts during a dictation: VOCO must stop the
  dictation, the clip reaches no field and the shortcut starts nothing until
  that program ends. logind's `Lock` signal then stops a running dictation and
  refuses nothing afterwards. The session then leaves the foreground: that
  stops a running dictation, the clip reaches no field and the shortcut starts
  nothing until the session is in front again, when a dictation delivers as in
  `delivery`.
- **`web-process`:** WebKit's web process dies while a dictation runs. VOCO must
  load its window again and say once that the dictation was interrupted. The
  shortcut pressed just then must start nothing, and VOCO must say so. The web
  process then dies again, and the shortcut is pressed while the window loads:
  that press must wait for the new renderer and start a dictation. That one is
  stopped and the web process dies while its last words go out: the next press
  must start a dictation, which delivers as in `delivery`. The web process then
  dies once more, during a dictation of nothing, while the hidden window has the
  keyboard and VOCO has left it alone, as under a window manager that insists:
  VOCO must put the window away for good, which gives the keyboard back, and it
  must not come back.
- **`modifier-hold`:** Alt is held from the start of speech until VOCO has
  requested a paste, and 0.3 s more. That paste must wait for the release, then
  deliver as in `delivery`.
- **`slow-reader`:** the field starts each paste 250 ms after its keys, as a
  busy app reads the clipboard late. Each paste must still bring its own text,
  so the next copy waits for that read; otherwise it delivers as in `delivery`.
- **`super-key`:** the shortcut is Super+X, VOCO's input source is active, and
  a stand-in (`fixtures/x11-modifier-grab.py`) keeps the Super key as GNOME's
  window manager does on X11, replaying the keys pressed under it. Super+X
  must still start and stop the dictation through VOCO's own grab, and no `x`
  may reach the field. The window in front closes while the press that starts
  it is down, as VOCO's popover does. The press that stops it comes with Shift
  down, as one that lands during a paste does; otherwise it delivers as in
  `delivery`.
- **`default-microphone`:** no source carries a PipeWire serial, as with
  PulseAudio itself, so VOCO must leave the recording to its window. The sound
  server lists a silent microphone before the clip's, the clip's is the system
  default, and no microphone is chosen in VOCO. The window's capture must
  record from the system default, found by its
  label, and the stream VOCO opened first, so that WebKit names its
  microphones, must be gone: one stream is left. The clip plays twice, the
  first time with the keyboard at VOCO's hidden window, as when the window in
  front closes. That window must stay mapped while it records, nothing may be
  pasted into it, and its words must reach the field with the second
  playback's, each once. In a last dictation, of nothing, the hidden window
  must give the keyboard back once the dictation ends. Otherwise it delivers
  as in `delivery`.
- **`recognition-failure`:** the speech worker stops answering once the first
  words are in the field, and recognition falls three seconds behind. VOCO
  must type the rest of what it had recognized, end the dictation by itself
  while the worker still doesn't answer, close its recording stream and notify
  once. The clip, played again, reaches no field, nothing is copied or kept
  for Review, and a new dictation delivers as in `delivery`.
- **`held-command`:** no shortcut is pressed. `voco --toggle` runs as a
  desktop shortcut runs it for a key held a second and a half, at GNOME's
  default repeat. One held key must start one dictation, another must stop it
  with the clip delivered as in `delivery`, and two single runs half a second
  apart must start and stop a dictation. In the next dictation the harness gives
  VOCO's hidden window the keyboard: the window must give it back while the
  dictation goes on. The harness then keeps the keyboard in a window off the
  screen, as a window manager does with no window to give it to: the clip's
  words must wait there, and reach the field once it has the keyboard. So must
  those of a dictation that starts while that window has it, and of one during
  which a window of the desktop's type gets it, as the one with the icons does. A
  start menu opened over no window gets its words in its search field.
  Last, the microphone goes away while the words wait. VOCO must have said that
  they wait, and must copy them.
- **`layout-change`:** no VOCO input source is active, and VOCO's own grab holds
  Alt+D. The keyboard gets Dvorak while VOCO runs, then US with Dvorak as its
  second layout, switched to and back, then Dvorak and Russian after it
  (`fixtures/x11-keyboard-layout.py`, which also presses the keys by their
  numbers, in the layout in use). The shortcut must be the key that types `d`
  in the layout in use and no other, and under Russian, which has no `d`, the
  key marked D on a US keyboard. Before each press, every top-level window must
  have the grab on that key too, since GNOME delivers the shortcut through those
  alone. Last, a stand-in for a desktop's own shortcut leaves that key half a
  second after the layout changed, and VOCO's must still move there. It dictates
  nothing.
- **`launcher`:** VOCO starts as GIO launches its desktop entry, which names
  `VOCO.desktop` and the process it started. VOCO must open the Ready popover by
  itself once it's ready, with no second launch. Escape must hide it, and the
  hidden window must give the keyboard back then and each time the harness gives
  it the keyboard again, until the harness insists, and once more a little
  later. Mapped again, it must ask to be left out of the taskbar and the pager,
  and leave one pixel on the screen; no shape may cut the popover off. A popover
  opened under the pointer, with the keyboard following the pointer, must stay
  mapped while it opens. After another launch the harness tells the popover it
  has the hidden window's size, as a window manager's answer to VOCO's move does,
  and the popover must go on telling the X server its own size and no other.
  Settings, opened from that popover while the harness sends such answers with
  the popover's size, must keep its own size, stand in the middle of its work
  area, and accept its minimum size again a second later. Settings is then
  maximized and closed, and the hidden window must not say that it's maximized
  still.
- **`autostart`:** the same start with a login autostart's `DESKTOP_AUTOSTART_ID`
  must stay in the tray, with one pixel of the hidden window on the screen. From
  the first time it is mapped, VOCO's window must ask for no keyboard, have no
  frame and name the one size it accepts. The harness reads the frame from the
  requests the X server records, in their order, and the size while it stands in
  for a window manager.

Any IBus preedit or commit, refused paste, copied remainder or fallback capture
fails every dictation case; `layout-change` and the two launch cases don't
dictate.
The dictation cases keep WebKit's OpenGL on, as a computer with a graphics card
does. The launch cases leave that to VOCO, which must turn it off where the
machine has no card.

`--browser-application` runs a short recording and, with
`VOCO_BROWSER_LONG_CAPTURE=1`, a long one. Its first tab is turned on after VOCO
has rested, and so is the one that follows a lost native host: each must take
the press that comes at once.

### Delivery suites

`test-application-delivery.sh` pastes into real programs as VOCO does, with the
clipboard, the primary selection and Shift+Insert, and reads the result back from
the program. `VOCO_DELIVERY_PLATFORM` is `x11`, a private Xvfb and the default, or
`gnome-wayland`, a nested GNOME Shell with XWayland and no `/dev/input`.
`VOCO_DELIVERY_SUITE` picks the cases:

- `applications`, the default: GTK 3, GTK 4 and WebKit fields, GNOME Text Editor,
  and GNOME Terminal with Bash and with nano. Ghostty, Firefox and VS Code run
  when `VOCO_GHOSTTY_BINARY`, `VOCO_FIREFOX_BINARY` or `VOCO_VSCODE_BINARY` names
  the program, and are recorded as unavailable otherwise. `VOCO_APP_CASE` picks
  cases by name. The run passes when one case passes and none fails.
- `browser`: a Chromium input, a textarea, empty editors, a placeholder, a
  selection, non-ASCII text, a focus change and the address bar. All must pass.

With the production paste, `applications` on `x11` also gives its Xvfb one
keyboard layout after another with `setxkbmap`, and VOCO's shortcut grab must
take the key that types the shortcut in each, follow a change, also one that
comes while the shortcut is held down, keep the old key while another program
holds the new one, stay where the person types it as VOCO's own keys go out, and
leave no key held once it is given up. A paste must be Shift+Insert under each
option that gives a Shift key another job, or send nothing and say why, and an
option that only the person's keyboard has must change nothing about it. Another
case turns on the server's Bounce Keys, under which a paste close behind another,
behind the person's own Shift or behind a first try that another program's copy
ended must be Shift+Insert, and its Slow Keys, under which VOCO must copy nothing
and name the setting. One ends VOCO in the middle of a paste, by a signal it
handles and by one it can't: no key may stay down once it has ended, or once the
next VOCO has started. Another ends sixteen VOCOs that paste without a pause,
each at another moment: every paste must arrive whole, and no key may stay down.
One more starts a program on that Xvfb and one beside it, and VOCO, which tells
by this whose slock it sees, must name only the first as its own display's.
And VOCO must find its tray once a panel has taken the X server's notification
area, and not before.

A replica of VOCO's paste commands runs unless `VOCO_FIXTURE_PASTE_BINARY` names
the `voco` library test executable, which pastes through the production code.
With it, `x11` has more cases than those above: a modifier pressed just before
VOCO's keys must hold them back, keys typed during pastes must never arrive
under VOCO's Shift, and two more events must follow the keys, also where VOCO has
no connection to the X server yet, as on Wayland, because Chromium
may read its answer only with them. A paste must wait while another program has
the keyboard, as a window manager has for a moment after Alt+Tab, and VOCO must
copy nothing while Control is down, so that a copy made then never lands in the
words' place. An xclip that is late to take a selection must hold the keys back.
With a field's own menu open and a clipboard manager running, a paste must wait
and land once the menu closes, or type nothing and say so, and one into a start
menu's search field, a busy one too, must land there and count as typed. Both run
again with an xclip that can't tell a read from a question for the formats. Nor may a paste go into a menu
that GNOME opens after the copy, or the shortcut miss a press while another
program has the keyboard. On `x11` the `browser` suite also pastes with
Chromium's own menu open, which must type nothing and say so.
A paste whose Shift the server doesn't count, because another program left its
own down, must never count as typed. VOCO must tell a window under the pointer
from an empty screen that has the keyboard. An application stopped in the middle
of a dictation must end up with every word once: the words after the paste it
hasn't read wait for it, or go to the clipboard with that paste at Stop, whatever
was copied meanwhile. On `gnome-wayland` that code types through VOCO's real virtual
keyboard, which the [uinput bridge](#the-uinput-bridge) replays, so it needs
`VOCO_UINPUT_BRIDGE=1`. With `VOCO_DELIVERY_KEYS=companion`, the session loads
the repository's GNOME companion instead. Each paste serves VOCO's panel bridge
until the companion attaches and asks for work, then the companion types. The
null device stands in for `/dev/uinput`, which the paste check opens, so a paste
that reached for VOCO's own keyboard couldn't create it, and no bridge runs.
There a paste also begins with GNOME's calendar open: it must wait and land once
that closes, or type nothing when it stays open. CI runs `gnome-wayland` only
with production paste, through both keyboards, with a release build of the test
executable. `VOCO_DELIVERY_EVIDENCE_DIR` receives `results.json`, the bridge's
`uinput-bridge.jsonl` and failure screenshots.

### The uinput bridge

On Wayland VOCO pastes through its own uinput keyboard, which a compositor reads
from `/dev/input`. The bridged suites, the `gnome-wayland` delivery suites with
the production paste and the GNOME cursor journey, give their namespace
`/dev/uinput` and still no `/dev/input` or `/dev/snd`, so nothing inside can read
that keyboard. `scripts/fixtures/uinput-bridge.py` runs outside the namespace. It
grabs each kernel device named exactly "VOCO virtual keyboard" as it appears, so
its keys reach no compositor or console, and replays every press and release in
order, with VOCO's gaps between them, as XTest on the private Xvfb, reached
through the namespace's shared `/tmp/.X11-unix`. The nested GNOME Shell passes
them to its focused window. Keyboards come and go with each VOCO process. Only
Shift+Insert is accepted. Any other key, a dropped
event, or a keyboard that leaves before its grab or in the middle of a paste is
rejected; the bridge then replays nothing more and the suite fails. So is a
keyboard that declares any key but the two Shifts and Insert: the bridge reads each
device's key bitmap (`EVIOCGBIT`) as it grabs it, so an extra key fails the suite
even if VOCO never sends it.

The bridge refuses to run without `VOCO_UINPUT_BRIDGE=1`, or while `DISPLAY`,
`WAYLAND_DISPLAY` or a logind graphical session exists, because a keyboard it
missed would type into that desktop. Set it only on a disposable machine. The user
running the suite needs read and write access to `/dev/uinput` and read access to
VOCO's event nodes: CI loads `uinput`, gives the runner an ACL on `/dev/uinput`,
and adds a udev rule that gives it one on each VOCO event node.

`uinput-bridge.jsonl` uses `CLOCK_MONOTONIC` times. It records each grab, with
the keys the device declares, and each removal; each key, with when VOCO sent it
and when it was replayed; and a `dispatch` and a `completed` record for each
gesture. In the cursor journey those
two records also hold the Shell's modifiers and whether its window menu is open,
just before the first key and after the last, which `shell-probe-input-state.py`
relays from inside the namespace. There `wl-copy` is `shell-probe-wl-copy.py`,
which sets each selection through the private Shell probe.

### The portal suite

`test-gnome-portals.sh` proves the snap's typing through GNOME's portal and
its shortcut through GNOME's keyboard shortcuts (AGENTS.md, Delivery and
Shortcut). It needs GNOME Shell 50 and a lib test binary:
`cargo test --locked --lib --no-run` prints its path. In the namespace it
starts PipeWire, a headless Shell with XWayland and the `gnome-portal-probe`
extension, xdg-desktop-portal with its GNOME backend, and GNOME's media keys
daemon, which grabs custom shortcuts in the Shell and runs their commands.
VOCO is that binary's ignored `portal_fixture::serve_the_portal_suite` with
`SNAP_NAME=voco`: it runs the real `portal_keys.rs`, `gnome_shortcut.rs`,
`panel.rs`'s `Toggle` and production desktop paste, one command from the suite
at a time. No snapd runs here, so the portal names every caller through its
own test hook (`XDG_DESKTOP_PORTAL_TEST_APP_INFO_KIND`) from the metadata
`snap routine portal-info` gives the `voco` snap, under the app ID
`voco_voco`, with a stand-in for the desktop entry snapd installs.

The suite answers GNOME's dialog over AT-SPI: Allow Remote Interaction, then
Share. The probe's Clutter keyboard inside the Shell presses Super+X,
VOCO's default, so the tester's keys open no remote desktop session of their
own, and GNOME's daemon runs the shortcut's real command, which calls the
fixture's `Toggle`. Each paste goes to `fixtures/paste-field.py` on Wayland
and under XWayland and must land exactly, from one Shift+Insert. It checks, in
order: dictation without GNOME's permission opens no session and types
nothing; Allow typing with Remember This Selection cleared keeps nothing and
says to leave it ticked; Allow typing shows GNOME's dialog once; each dictation restores the
permission without a dialog and closes its session when it ends; the
remote-access icon's Stop stops the dictation, and the next paste sends no
key; a session no dictation reports needing closes by itself; the portal takes
VOCO's request for a higher priority and can only miss RealtimeKit or the snap's
process, which the suite doesn't have: the grant itself needs a real snap; VOCO's shortcut
joins GNOME's keyboard shortcuts with no dialog, as GNOME's own schema reads
it, Super+X then toggles and never reaches the field, and a paste while the
chord is down goes out within 250 ms of Super coming up, by GNOME's keyboard
connection; with Super let go before X the paste waits for nothing; a chord
held past the repeat delay, whose every repeat runs the command, toggles once
and keeps its paste waiting; a press half a second after the last, during a
dictation, toggles, and one let go right after its first repeat toggles once,
also where the dictation it stopped is over before that repeat;
a paste under Control alone waits for its release, and
types nothing when it is held past 1.5 s; a modifier pressed while the fixture
holds VOCO's Shift gets no Insert, and the same text lands once it is up; with
the connection turned off, as on a GNOME that gives none, a paste waits the
repeat delay plus 400 ms after the shortcut's last call, and one that outwaits
its 1.5 s under a held chord types nothing and lands afterwards; a connection
taken as reporting no modifiers closes its session, and a plain one opens and
types; a chord held for 1.5 s with no dictation toggles once, and the next
press toggles; with nothing to say the keys came up in between, a second press
420, 500 and 580 ms after the first toggles too; the keys with Shift toggle during a dictation, from a second
entry that goes when it ends, and do nothing the rest of the time; a saved
change moves the shortcut at once, three times over,
after which only the new keys toggle; keys another custom shortcut or a GNOME
window shortcut uses are refused and change nothing; Reset removes VOCO's
entry and leaves the other; and a VOCO that ends during a dictation gives the
keys with Shift back.
Without a tauri app the fixture counts the stops and toggles the code asks
for instead. `VOCO_PORTAL_EVIDENCE_DIR` receives `results.json`, the
dialogs' and the remote-access icon's screenshots, and each service's log.

## Speech suites

These run `runtime/speech/stream_worker.py` with the model and runtime in
`runtime/speech/`, as [runtime provisioning](../linux-packaging.md#runtime-provisioning)
describes. They never download a model and leave out capture, IPC and paste.

`npm run test:speech-baseline -- --report NEW-report.json` is the regression
floor. After checking the model against `MODEL-IDENTITY.json` and each clip's
SHA-256, it streams eight LibriSpeech clips from `tests/fixtures/speech/`, 71.01
seconds in all, in 100 ms packets of 1,600 samples, as VOCO sends them. The
worker must answer each request within 120 seconds and only ever extend its
text. The run passes when:

- each clip returns words with a word error rate of at most 0.5, and all clips
  together at most 0.25;
- `84-121123-0000`, repeated 18 times with 250 ms pauses, returns 18 whole copies
  of its phrase and a word error rate of at most 0.15;
- 10, 20 and 30 seconds of silence return no text;
- the same clip stays within 0.5 at a tenth of its volume, with a second of
  silence before or after it, and padded so Stop's last packet has one sample;
- the worker exits with status 0.

`--report` refuses an existing file. `VOCO_PYTHON` and `VOCO_NEMOTRON_MODEL`
override the interpreter, `/usr/bin/python3`, and the model path.
[Speech fixtures](../../tests/fixtures/speech/README.md) records the clips'
source and what the bounds can't show.

`/usr/bin/python3 runtime/speech/test_worker_protocol.py --output-dir NEW-DIR`
checks the protocol with the real model: warm-up, stale and duplicate requests, a
replacement session, cancellation, silence, a bad sample rate, a clean exit and
logs without audio or text. Without `--output-dir` it writes into `runtime/speech/`.

`scripts/evaluate-dictation-worker.py` replays the development or held-out clips
into the worker to compare changes, as [TypeSafe evaluation](typesafe-evaluation.md)
describes. `--words FILE` sends a My words list, and optionally taught versions,
with every session start. Neither `npm test` nor CI runs it.

`scripts/check-speech.sh` runs the speech evidence in one command, after
`scripts/provision-ci-speech.sh`, with Python's psutil and Node:

- the accuracy gate, `test-speech-baseline.mjs`;
- word error rate and latency on all 12 clips, unpaced and fed in real time;
- My words in six conditions: no list, an empty list, the listed terms, terms no
  clip says, and the listed terms with taught versions the recognizer never
  writes and with ones it does. The terms are in
  `tests/fixtures/mywords/benchmark.json`.

It fails when this checkout misses a My words gate: an empty list changes the
output, listed terms gain nothing, a taught version it never hears changes the
output, or a condition invents a term, changes a capital or adds a wrong word past
the fixture's `bar`. A run that crashed counts as unavailable, never passed.

`--against REF`, such as `--against voco.2026.0.62`, also measures that commit's
speech worker with this checkout's harness and payload, which it must pin too.
`summary.md` sets the two side by side. The evidence goes to a new folder in
`$TMPDIR`, or `--output DIR`, and holds the fixtures' transcripts, so keep it out
of the repository.

The [engine benchmark](../../research/engine-benchmark-2026-10/README.md) compares Nemotron
English with Parakeet TDT, Whisper large-v3-turbo and Nemotron 3.5 on 311 public
utterances, outside VOCO's worker, at each of Nemotron's look-ahead steps. It
records why VOCO keeps its engine, with the harness and every run's per-utterance
results. The [December benchmark](../../research/engine-benchmark-2026-12/README.md)
measures NVIDIA's unified models and the January checkpoint of VOCO's model the
same way, and the shipped recognizer through VOCO's worker with fewer threads, a
busy machine, noise, other voices, quiet and fast speech and an hour-long
dictation. Neither `npm test` nor CI runs them.

`scripts/check-specs.sh` model-checks the TLA+ specifications in
[specs/tla](../../specs/tla/README.md) with TLC. It needs Java and
`VOCO_TLA_TOOLS`, the path of a `tla2tools.jar` from the TLA+ project's
releases, and takes module names to check only those. CI's Rust job runs it.

## Suites CI doesn't run

These need programs or permissions that CI doesn't have. A run is evidence only
for the host it ran on. Where you don't run them, record them as unavailable.

| Script | What runs | Needs |
| --- | --- | --- |
| `test-native-gnome.sh` | GNOME Shell with Ubuntu's AppIndicator extension on a private Xvfb seat. `VOCO_GNOME_APP_BINARY` adds the app and its tray, and `VOCO_GNOME_CRASH_REVIEW=1`, `VOCO_GNOME_ONBOARDING=1` or `VOCO_GNOME_CURSOR=1` adds Review, the voice test or dictation into a field | `VOCO_NATIVE_DEPS` and a new `VOCO_GNOME_EVIDENCE_DIR`. The voice test and dictation also need `VOCO_DEV_NATIVE_CAPTURE`, `VOCO_DEBUG_CAPTURE_AUDIO` and `VOCO_DEBUG_NATIVE_CAPTURE` set to 1, and dictation the [uinput bridge](#the-uinput-bridge) |
| `test-native-kde.sh` | KWin and Plasma on a private Xvfb seat. `VOCO_KDE_APP_BINARY` adds the app | `VOCO_NATIVE_DEPS`, `VOCO_KDE_DEPS`, the extracted KDE `usr` directory, and a new `VOCO_KDE_EVIDENCE_DIR` |
| `test-install-apt.py --allow-container-package-changes` | The installer's APT step with a fixture package: a maintainer script's prompt, then a configuration-file prompt that must keep the owner's edit | A disposable Docker container, because it installs and purges the fixture |
| `test-install-update-app.sh` | Install update in the real app: this checkout, built one version below a published release and installed as the `voco` package, opens Settings from its tray menu and chooses Install update through AT-SPI. The release must download from GitHub, verify, install through pkexec and APT, and VOCO restart as that release. Root's pkexec needs no password, so the prompt itself isn't covered | Root on a disposable Ubuntu machine, 26.04 or later to cover pkexec passing on the session's umask, with `VOCO_DISPOSABLE_MACHINE=1` and network access to GitHub, because it replaces the system's `voco` package. `VOCO_UPDATE_TARGET` picks the release (default `packaging/published-release.json`); `VOCO_UPDATE_TEST_PACKAGE` reuses a `.deb` already built at the version below it |

## CI jobs

`.github/workflows/ci.yml` runs these jobs for pushes to `master` and pull
requests into it, on Ubuntu 24.04 unless the table says otherwise. Evidence artifacts upload even after a failure and stay 7 days.

| Job | Runs | Artifact |
| --- | --- | --- |
| Code Guide | The [Inside VOCO](../guide/README.md) guide's server, catalog and lesson tests | None |
| RustSec Audit | `cargo audit` with cargo-audit 0.23.0 | None |
| Frontend Checks | `verify:devops`, `verify:security`, `check`, `lint` and `npm test`; the installer suites again in a German locale, where Bash writes times with a decimal comma; the spelling table against the pinned VarCon file and the everyday words against the pinned 12dicts files; the renderer suites, the panel model and the exact-field suite; the GNOME companion; both delivery suites on `x11`; the IBus engine, native desktop and native Wayland suites; the frontend build, and desktop entry and AppStream validation | `native-desktop-evidence` |
| Rust Check & Test | The TLA+ models with TLC, `cargo fmt`, Clippy, the glib checks, `cargo test`, the vendored shortcut actor's unit tests, VOCO's keyboard and copies in a real Sway (`scripts/test-sway-keyboard.sh`), the C callbacks and native capture latency; then it provisions the runtime and runs the speech baseline and the worker protocol | `speech-regression-evidence` |
| Application | The release build of `voco` and `voco-browser-host` with the runtime, then the tray bridge on GNOME, `--full-application`, both delivery suites through the release build's production paste, on `x11` and, with the uinput bridge, on `gnome-wayland`, the applications suite through the GNOME companion, the Wayland lifecycle, `--browser-application` and `--browser-toolbar` | `application-evidence` |
| GNOME 50 Companion | On `ubuntu-26.04`, the companion regression headless on GNOME Shell 50 | `gnome50-panel-evidence` |
| GNOME 51 Companion | The same regression on GNOME Shell 51, built from a digest-pinned Fedora 45 image and run in rootless Podman | `gnome51-panel-evidence` |
| GNOME 50 Portals | On `ubuntu-26.04`, the lib test binary, then the [portal suite](#the-portal-suite) headless on GNOME Shell 50 | `gnome50-portal-evidence` |
| Debian 13 Runtime, Fedora 44 Runtime | In digest-pinned containers, VOCO's package dependencies by that distribution's names, then the speech runtime, IBus and worker protocol tests and the speech baseline on its Python | None |
| Snap Confinement Probe | A strict snap built from `scripts/fixtures/snap-dbus-probe`, owning `com.sergiopesch.voco.Panel` through a session `dbus` slot on the runner's own session bus. An unconfined process plays GNOME Shell (`scripts/test-snap-dbus-probe.py`). The snap must answer its pending `NextRequest` and receive its report, and its own call to that process must be refused. | None |

## Manual acceptance

No automated suite hears a real microphone or runs in a real desktop session.
Before a release, and after a change to capture, paste, the tray or the GNOME
companion, check VOCO on a Linux desktop with a physical microphone. Use a test
account, because dictation replaces the clipboard, and made-up sentences.

1. Install the package with `sudo apt install ./voco_<version>_amd64.deb`, or
   `sudo dnf install ./voco-<version>-1.x86_64.rpm` on Fedora, or run
   `bash scripts/setup.sh --install` in a checkout with the runtime. On Wayland,
   sign out and back in once so the [paste keys](../install.md#wayland-paste-keys)
   get their access.
2. Run `voco --version` and `voco --check-desktop-input`. On GNOME 46, 48, 50 or 51,
   run `voco --setup-panel`, sign out and back in, then run `voco --check-panel`.
3. Start VOCO from the app menu. On a first start it opens setup: run the voice
   test, check that your words appear, and finish desktop setup.
4. Press the shortcut and dictate into a text editor, then a terminal. Words appear
   as you speak; Stop adds only the rest, with no repeats and no Enter.
5. Switch windows while you dictate. Later words go to the new window; the first
   keeps only what it had.
6. Watch the tray icon or GNOME panel as the microphone starts, while you speak
   and while VOCO finishes. Open Settings and Review from its menu, if your desktop
   shows one.
7. Dictate until words appear, then run `pkill -KILL -x voco`. Start VOCO again:
   it notifies "Dictation saved in Review". Open VOCO from the app menu: the
   popover offers Review, which holds the interrupted dictation with Copy
   transcript and Discard. Discard it, and the popover offers Review no more. Do
   the same with `pkill -x voco`, and with Quit VOCO in the tray menu.
8. Start VOCO with `VOCO_PERFORMANCE_LOG=1 voco`, dictate, quit, and run the
   [report scripts](../troubleshooting.md#performance-logs).
   `npm run report:linux-runtime` prints the session, desktop and paste helpers.

Record the version, distribution, desktop, session type, microphone and programs,
and every step's result, including failures and steps you couldn't run. The
runtime report holds local paths; remove them before you share it.

## Evidence rules

- Use synthetic or public fixtures, and made-up sentences when you dictate by hand.
- Remove personal recordings, transcripts, credentials and local paths before
  you share logs, reports or evidence directories.
- Never inject test speech into a live user session. Use isolated audio, input,
  clipboard and desktop fixtures, as the suites above do.
- Record a check that couldn't run as unavailable, never as passed. A missing
  model, program or dependency is never a pass.
- Keep failures and the number of attempted trials, not only the successes, and
  give each run a new evidence directory.
- Hosted CI never assembles the NVIDIA package or signs anything. The maintainer
  does both locally, as the [release process](../release-process.md) describes.
