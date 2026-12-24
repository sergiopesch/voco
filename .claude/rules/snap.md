---
paths:
  - "packaging/snap/**"
  - "apps/desktop/src-tauri/src/{confinement,portal,portal_keys,portal_eis,gnome_shortcut,gnome_custom_shortcut}.rs"
  - "apps/desktop/src/components/PortalSetup.tsx"
  - "scripts/{snap_package.py,verify-snap-package.sh,test-snap-*}"
---

# The snap

What strict confinement changes. Its typing session is in
[paste keys](paste-keys.md) and its shortcut in
[the snap's shortcut](snap-shortcut.md).

- VOCO ships a `.deb`, an RPM and a strict snap, `voco` in the Snap Store, from
  one staged tree. The snap serves GNOME on Wayland, typing through GNOME's
  RemoteDesktop portal or the companion, and X11 sessions. It leaves out what
  strict confinement forbids: the uinput keyboard and its udev rule, evdev, the
  IBus engine, the companion itself, the Chromium host and the update check.
- The snap is strictly confined on `core24` for amd64, with the packages' pinned
  speech runtime. `verify-snap-package.sh` proves it carries the `.deb`'s files
  except those strict confinement can't use: the uinput rule and module file,
  the IBus engine and its component, the companion, and `voco-browser-host` with
  its manifests and the Chromium extension. It plugs only what it uses, never
  `network` or `home`, and has one slot, a session `dbus` slot for
  `com.sergiopesch.voco.Panel`; `check-devops.sh` checks both lists.
- The Ubuntu programs the snap runs, Python 3.12 with NumPy and SentencePiece
  for the worker, and xclip and notify-send, live with their libraries in
  private folders under `/usr/lib/voco/snap` and run through the reviewed
  wrappers in `packaging/snap/wrappers`, so none shadows the GNOME platform's
  libraries in the app. `VOCO_STREAM_PYTHON` names the worker's wrapper, which
  adds only `LD_LIBRARY_PATH` for those folders, found from its own path, and
  runs that Python with VOCO's flags.
- It types through the companion when it asks for work, otherwise through the
  RemoteDesktop portal on GNOME Wayland, and through its own X connection on
  X11. Elsewhere Start is refused, and setup names the build that supports that
  desktop.
  - Only the running VOCO knows whether the companion asks it for work, so
    `voco --check-desktop-input` and `--check-panel` ask it with
    `com.sergiopesch.voco.Panel1.CompanionAsking`, which any caller may use, and
    with no VOCO to ask they claim neither.
  - The snap alone also answers `Toggle` for any caller, since any program of
    the session may run `voco --toggle`; the portal path is ready when a restore
    token is saved.
  - Its shortcut is the companion's grab or VOCO's entry in GNOME's keyboard
    shortcuts on GNOME Wayland, VOCO's grab on X11 or a desktop binding of
    `voco --toggle`; it has no evdev or IBus route.
- logind's session signals don't reach a snap, because `login-session-observe`
  receives only the manager's, and `GetSessionByPID` is out of its reach. So the
  snap binds its origin through a validated session ID or the user's sessions,
  reads `LockedHint` and `Active` at each check and once a second, and stops
  dictation and closes any portal session when it reads the origin locked or no
  longer active. Until `login-session-observe` is connected, both checks reject
  (`no-mutation`), on X11 as on Wayland, and Start is refused with the
  `snap connect` remedy.
- Its config, journal and logs live in `$SNAP_USER_DATA`. It never reads a
  package's config, and a package never reads its.
- A clean exit of the snap, Quit VOCO included, ends the xclip helpers it left
  holding the selections (`confinement::end_clipboard_helpers`). snapd counts
  every process in the app's cgroup as the app still running and holds a refresh
  back while one lives, so a helper that outlived Quit kept the Snap Store's
  update waiting until the session ended. Only processes named xclip in this
  run's own snapd scope are ended, found through `/proc`, never one of another
  run or another program. GNOME's clipboard manager keeps CLIPBOARD's text for
  the next paste; PRIMARY's goes with its helper. Packages keep their helpers
  after VOCO exits, as before.
- The store updates it. The maintainer builds it with the release
  (`VOCO_RELEASE_SNAP=1 scripts/assemble-release.sh`) and uploads it from the
  signing machine after the same checks as the packages, to `edge` first; hosted
  CI never builds VOCO's snap.
  - Try it on Ubuntu 24.04 and the latest Ubuntu before promoting it past
    `edge`.
  - VOCO's snap declaration allows the `dbus` slot for
    `com.sergiopesch.voco.Panel` and auto-connects `audio-record` and
    `login-session-observe`, so an upload that asks for the same plugs and slot
    passes the store's automated review; a new plug, slot or bus name needs a
    store request first. The portals need no plug beyond `desktop`.
  - Before promoting, install it from the store's channel in fresh Ubuntu 24.04
    and latest Ubuntu desktop VMs, as a new user, through setup, dictation, a
    lock and a restart.
  - Where `audio-record` and `login-session-observe` aren't connected, as after
    a `--dangerous` install, setup shows their `snap connect` commands.
  - In an X11 session a snap that couldn't record as it started leaves the
    recording to its window, which lists its microphones once, so `audio-record`
    connected after VOCO started needs a restart there, and VOCO says so rather
    than open a microphone.
