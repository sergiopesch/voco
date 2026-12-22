---
paths:
  - "integrations/gnome/**"
  - "apps/desktop/src-tauri/src/{panel,panel_setup,tray,tray_icons}.rs"
  - "apps/desktop/src-tauri/resources/voco_gnome_panel.py"
  - "apps/desktop/src/components/PanelSetup.tsx"
  - "apps/desktop/public/tray/**"
  - "scripts/{test-gnome-panel*,package-gnome-panel.py,test-panel-*}"
---

# GNOME companion and tray

The GNOME Shell extension, its bridge to VOCO, and the fallback tray icon. The
keys it types are in [paste keys](paste-keys.md), and its grab is in
[shortcut](shortcut.md).

## Shipping and versions

- The `.deb` and RPM bundle the companion for GNOME 46, 48, 50 and 51 as
  `voco-panel@sergiopesch.com`, and extensions.gnome.org publishes the same code
  under that UUID for the snap, which can't ship it.
  - Its metadata's `shell-version` and `SUPPORTED_SHELLS` in
    `voco_gnome_panel.py` name the same majors, and setup reports any other as
    `unsupported`; admit a major only after testing it. A Shell without
    `Meta.is_wayland_compositor()` (GNOME 50 and later) is Wayland-only.
  - Enable the companion only through the user-run setup (`voco --setup-panel`),
    which also moves an enabled `voco-panel@voco.local` to the new UUID; package
    hooks never change enabled extensions.
  - The snap can't enable extensions, since GNOME's Extensions interface is out
    of its reach. For the snap the companion is optional: setup never asks for
    it, and Settings offers its page on extensions.gnome.org, opened through the
    portal, as a top-bar meter without GNOME's remote-access icon, reporting it
    active once it attaches.
  - Keep "sign out and back in" feedback distinct from active status.
- VOCO owns `com.sergiopesch.voco.Panel` on the session bus, under the
  maintainer's own domain as the Snap Store requires of a slot's bus name, and
  every interface, object path and error the two sides use sits under it. A VOCO
  or companion from before this name speaks only `org.voco.Panel`, so neither
  reaches the other, and neither side keeps code for one. After an upgrade, a
  companion GNOME loaded earlier stays detached until the next login, and VOCO
  pastes and takes the shortcut as it does without one.
- Bump the companion metadata's `version-name` and the setup contract together
  when loaded code must change, and compare GNOME's loaded metadata so an
  in-place upgrade can't report old code as current. The metadata has no
  `version`: extensions.gnome.org replaces it with its own upload number and
  keeps `version-name`.
  - Version 27 added `window` and `chords`. An older companion answers neither,
    so a fix that needs them refuses.
  - After an upgrade, users re-run panel setup and sign out and back in. A copy
    Shell marked out of date at login (after a distribution upgrade, for
    example) awaits that login: setup may enable it and reports `restart`, never
    a load error.
  - GNOME loads a per-user copy of the UUID in place of the package's, so setup
    reports one whose `version-name` isn't the current one as `blocked`, naming
    its folder; it never removes it.
- extensions.gnome.org reviews every upload. Upload the release's companion zip
  there only when `version-name` changed, and follow its
  [best practices](https://gjs.guide/extensions/review-guidelines/best-practices.html):
  a small entry point, a class per job that cleans up what it creates, no
  lifecycle flags, each timeout removed beside its re-creation, and Shell
  version checks rather than optional calls on Shell APIs.
  - The snap's VOCO and its companion come from different stores and update
    separately, so a protocol change keeps working with the companion published
    there and with the VOCO the store serves until both have moved.
- Support each new GNOME major within four weeks of its release, ahead of other
  feature work. Run the companion suite on it in CI (a job like GNOME 51
  Companion builds a digest-pinned image when no hosted runner ships that
  Shell), fix what breaks, then admit the major in the metadata,
  `SUPPORTED_SHELLS` and the docs together. Dictation keeps working without the
  companion until then.
- The diagnostics poll, the setup input check and the once-per-launch shortcut
  notice may reuse a companion check for up to 20 s, or 2 s after a failed or
  unavailable check. Attach, Detach, name loss and explicit enabling clear it;
  explicit setup status always re-checks.

## Menu and pill

- While the companion is attached, VOCO hides its fallback tray icon. The
  companion's menu is Settings, Review, Stop dictation and Quit VOCO, which it
  offers only when VOCO sends `canQuit` and enables only while VOCO isn't
  dictating; VOCO quits as from its tray's Quit VOCO.
  - On every supported Shell a primary click on the pill stops or opens
    Settings, and other buttons, Menu and Shift+F10 open the menu: from GNOME
    50, the panel's click gesture must leave primary presses and touches to the
    pill.
- The companion never changes its menu's items while the menu is closed: it
  makes new ones each time the menu opens and changes them only while it is
  open. GNOME's menu moves the Shell's keyboard focus on when an item turns
  insensitive, open or not, and from GNOME 49 an item the pointer was over as
  the menu closed turns active again, hidden, at its next change of sensitivity.
  Mutter gives the focused app no key while a Shell actor has the keyboard
  focus, so a dictation started after the menu was used typed nothing, and
  neither did the keyboard until a click in a window.
- Active presentation is the microphone plus waves only. Stop lives in the
  menus, the companion pill's primary click and the shortcut (the fallback
  tray's AppIndicator reports no clicks); Settings and Review are explicit menu
  destinations.
- VOCO's own layout never moves the microphone when dictation starts or stops:
  the companion's meter opens on its left, and the fallback tray shows no label
  at Ready or while dictating. Only startup and setup labels add width.
- GNOME's privacy microphone indicator appears while the capture stream exists
  and shifts the indicators on its left, VOCO included. Never hide it or hold a
  stream open to avoid that.

## The fallback tray

- On GNOME the fallback tray needs an AppIndicator extension. Ubuntu turns one
  on; Debian 13 and Fedora 44 don't, so there the companion is VOCO's only
  top-bar presence. When 20 s after startup neither the companion is attached
  nor a StatusNotifier host owns its name, VOCO notifies once with what the
  panel still needs (`missing_top_bar_detail`): after a fresh install, where the
  installer has enabled it, only the sign-in that loads it. Where the same
  unloaded panel also leaves the shortcut reaching nothing, the shortcut's
  notice says both (`unreachable_shortcut_and_top_bar_detail`) and this one
  stays silent: two notices at the same moment asked for one sign-in.
- Keep tray PNG paths immutable for the process lifetime, and keep explicit Stop
  actions. The fallback tray names each icon by its file's name without the
  extension, with its folder as the icon theme path, never by a full path:
  swaybar looks only for `<IconThemePath>/<IconName>.<extension>` and drew its
  missing-icon face for a path.
