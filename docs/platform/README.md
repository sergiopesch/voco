# Platform support

VOCO runs on x86-64 Linux desktops, in Wayland and X11 sessions. This page
covers the systems VOCO supports and how they are tested, what the computer
needs, how VOCO pastes and receives its shortcut, and what Wayland paste keys
need. [Install VOCO](../install.md) covers installation, and
[Architecture](../architecture/README.md) follows a recording.

## Supported systems

| System | Desktop | Sessions | Package | Without the panel |
| --- | --- | --- | --- | --- |
| Ubuntu 24.04 LTS | GNOME 46 | Wayland, X11 | `voco_<version>_amd64.deb`, with APT | Tray icon, through Ubuntu's AppIndicator extension |
| Ubuntu 26.04 LTS | GNOME 50 | Wayland | `voco_<version>_amd64.deb`, with APT | Tray icon, through Ubuntu's AppIndicator extension |
| Debian 13 † | GNOME 48 | Wayland, X11 | `voco_<version>_amd64.deb`, with APT | No top-bar icon unless you add an AppIndicator extension |
| Fedora 44 Workstation † | GNOME 50 | Wayland | `voco-<version>-1.x86_64.rpm`, with DNF | No top-bar icon unless you add an AppIndicator extension |

† Tested as a new user in a virtual machine, with a virtual microphone: the
guided installer, setup, dictation into real apps, a lock and a restart. Not
tested on a physical computer.

The [GNOME panel](../install.md#gnome-panel) works on all four, and the guided
installer turns it on; after you sign out and back in, it replaces the tray icon
while VOCO runs. Without the panel or a tray icon, open VOCO from your app menu.

On Ubuntu, VOCO also comes as a strictly confined [snap](../install.md#snap-store).
It types on GNOME on Wayland through GNOME's Remote Desktop permission, which
setup asks for once, or through the optional panel, and in X11 sessions
through its own connection to the X server; on other Wayland desktops it can't
type. It has no `/dev/uinput`
access, passive evdev or IBus input source, so on Wayland its shortcut is the
entry VOCO keeps in GNOME's keyboard shortcuts, the panel's, or a
`voco --toggle` binding.

The two packages hold the same files and need glibc 2.39 or later: they are
built on Ubuntu 24.04, whose glibc 2.39 and GCC 13 runtime set their floors.
Other systems that meet the package dependencies may run VOCO, but no release
is checked on them, and other GNOME versions use the tray instead of the panel.

### Other desktops

VOCO supports GNOME. It has been tried as a new user on the desktops below,
each in a virtual machine with a virtual microphone and real key presses. They
aren't part of a release's checks.

| Desktop | Tried on | Shortcut | What to know |
| --- | --- | --- | --- |
| Xfce 4.18, X11 | Ubuntu 24.04, `.deb` | Super+X | Locking stops a dictation. The lock screen empties the clipboard. |
| Cinnamon 6.0, X11 | Ubuntu 24.04, `.deb` | Super+X | The same, and a word or two said as the lock screen appears can land in it. |
| MATE 1.26, X11 | Ubuntu 24.04, `.deb` | Super+X | Locking stops a dictation. |
| KDE Plasma 5.27, X11 | Ubuntu 24.04, `.deb` | Super+X | Locking stops a dictation. KDE sets up all its shortcuts again when another keyboard types, as VOCO does to paste. One of them typed very fast right after that, such as Meta+L within 30 ms, can reach the app instead: press it again. |
| KDE Plasma 6.8, Wayland | Fedora 44, RPM | A key you [bind](../install.md#wayland-compositor-shortcuts) to `voco --toggle` | Where VOCO can't read the keyboard, KWin tells it which modifiers are held, from Plasma 6.3. |
| Sway 1.10 and 1.11 | Debian 13, `.deb`; Fedora 44, RPM | A key you bind | Start VOCO from Sway's configuration. Locking with swaylock stops a dictation in about a second. Sway's own bar shows VOCO's icon but no tray menu; waybar shows both. VOCO types with its own keyboard in Sway, which a held modifier can't change. |
| Hyprland 0.55 | Debian 13, `.deb` | A key you bind | The same, with hyprlock. Hyprland sends VOCO's paste keys itself, which a held modifier can't change. |

On Xfce, opening VOCO from the app menu while it isn't running starts it in
the tray without a window; open it again for the popover.

## How VOCO is tested

Each kind of check shows something different, and a check covers only the
system and GNOME version it ran on.

| Evidence | What runs | Where |
| --- | --- | --- |
| Source and package checks | Unit tests; the package scripts' tests; the installer's APT and DNF steps against stand-in package managers; the package verifiers | Hosted CI on Ubuntu 24.04, for every change. For each release, both verifiers run on the signing computer, the RPM's against the Debian package. |
| Dependencies and speech runtime | VOCO's package dependencies, installed by the system's own package names, then the speech runtime, IBus and worker protocol tests and the Nemotron accuracy baseline on that system's Python | Hosted CI, in Debian 13 and Fedora 44 containers, for every change. No package is built or installed there. |
| Isolated desktop sessions | The app, the GNOME companion and real apps in private Xvfb, headless Weston and GNOME Shell sessions, with synthetic audio | Hosted CI, for every change: the desktop suites on nested GNOME 46 on Ubuntu 24.04, the companion on headless GNOME 46, on GNOME 50 on Ubuntu 26.04 and on GNOME 51 in a Fedora 45 container, and the snap's portal code on GNOME 50. The companion's harness also runs GNOME 48 on a computer that has it. |
| Native installation | Installing the package with APT or DNF, then `voco --check-desktop-input`. On Fedora 44 also the speech worker and removal, with SELinux enforcing; none of these steps raises a denial. | For each release, the Debian package on the signing computer and the RPM on Fedora 44 |
| Physical audio and real sessions | The [manual acceptance](../testing/README.md#manual-acceptance) check: a physical microphone, dictation into real apps, the tray or the panel | A Linux desktop, before each release |

In CI, the GNOME Wayland delivery suites paste through VOCO's real virtual
keyboard: the [uinput bridge](../testing/README.md#the-uinput-bridge) replays its
keys into the private session, so none reach a real desktop. Each release's
validation record, `voco_<version>_validation.json`, lists the checks that
release passed and what they don't cover. [Testing](../testing/README.md)
describes the suites.

## Requirements

| Area | Requirement |
| --- | --- |
| Processor | x86-64 with AVX2, FMA and F16C. Recognition can't run without them. The guided installer refuses a processor that lacks one, but APT, DNF and the Snap Store don't check. On such a processor VOCO says so when it starts, names what's missing and records nothing. |
| System | One of the [supported systems](#supported-systems). The Debian package needs `libc6 (>= 2.39)` and `libstdc++6 (>= 13.2.0)`, and the RPM `glibc >= 2.39` and `libstdc++ >= 13.2`. |
| Audio | PipeWire with its PulseAudio service (`pipewire-pulse`), which the supported systems run. VOCO's recorder names each microphone by PipeWire's object serial, which PulseAudio itself doesn't provide. On X11 VOCO also works with PulseAudio itself, where its window records instead. |
| Session | Wayland or X11. GNOME 50 has no X11 session, so on Ubuntu 26.04 and Fedora 44 VOCO runs on Wayland. |
| Wayland paste | Read and write access to `/dev/uinput`, which the package gives the user of the active local session. |

To check the processor, run this command. It must print all three names.

```bash
grep -o -w -E 'avx2|fma|f16c' /proc/cpuinfo | sort -u
```

Either package pulls in the clipboard, key, notification and IBus helpers VOCO
uses, and installs the udev rule that gives the active local session access to
`/dev/uinput` ([Access to /dev/uinput](#access-to-devuinput)). VOCO runs as your
login. Apart from that rule, it never changes groups or device permissions, and
it never touches a service that someone else set up.

## Session types

| | Wayland | X11 |
| --- | --- | --- |
| Microphone | Rust records through libpulse | The same, with PipeWire's PulseAudio service. With PulseAudio itself, WebKit records through an AudioWorklet |
| Clipboard | VOCO itself on KDE Plasma, Sway and Hyprland, with `wl-copy` for what you copy and where the compositor has no data-control protocol; `xclip` through XWayland on GNOME and Cinnamon | `xclip` |
| Paste keys | The GNOME companion while it's attached (version 17 and later); on Hyprland, Hyprland itself; in Sway, a keyboard VOCO makes in Sway; otherwise VOCO's virtual keyboard through `/dev/uinput`. The snap uses GNOME's RemoteDesktop portal | VOCO's own connection to the X server, through XTEST |
| Shortcut | GNOME companion, passive evdev, IBus or `voco --toggle` | VOCO's key grab or `voco --toggle` |

## Paste helpers

VOCO copies each new phrase to the clipboard and the primary selection, then
sends Shift+Insert to the app that has keyboard focus. Each clipboard or key
helper gets 5 seconds. VOCO never restores the earlier clipboard, and a
clipboard manager may keep dictated text in its history.

On Wayland, VOCO sends the keys through its
[virtual keyboard](#wayland-paste-keys), except where the GNOME companion,
Hyprland or Sway sends them for it. On X11 it sends them through the
X server's XTEST extension, on its own connection, and reads the held
modifiers once more just before them.

Where your layout gives the left Shift another job, such as switching layouts,
VOCO uses the right one. The GNOME companion does so from version 26, for GNOME's
own option that makes the left Shift switch layouts. Where neither Shift key
pastes, VOCO types nothing and says so on X11, and on Cinnamon under Wayland. The
option that makes Shift cancel Caps Lock does that only while Caps Lock is on.

On GNOME and Cinnamon under Wayland with `DISPLAY` set, the clipboard goes
through `xclip` and XWayland, because they lack the data-control protocol and
`wl-copy` would need a temporary window that takes focus. On KDE Plasma, Sway
and Hyprland VOCO holds the clipboard itself while it runs, which shows it
whether an app has taken your words, and gives it to `wl-copy` when you quit
VOCO.

Desktop dictation starts only when [desktop input](#check-desktop-input) is
ready. Otherwise VOCO notifies "Dictation setup incomplete" with the reason, the
tray menu's status line reads "VOCO — Desktop setup needed", and nothing is
recorded. The [Chromium extension](../../integrations/chromium/README.md) needs
none of this.

### Check desktop input

`voco --check-desktop-input` checks the helpers and, on Wayland, opens
`/dev/uinput` to check access. It doesn't record, copy, type or create a
keyboard, and exits 1 when something is missing. VOCO's Help page shows the same
message under **My words are not appearing**.

| Message | Meaning |
| --- | --- |
| Desktop input helpers are ready. VOCO pastes into whichever app has keyboard focus. | Everything VOCO can check is in place. |
| VOCO can't open /dev/uinput, so it can't send the paste keys. … | VOCO can't open `/dev/uinput` for reading and writing, usually because your session doesn't have [access](#access-to-devuinput) yet. |
| Pasting on … requires: … | A helper program is missing. Install its package. |
| Your keyboard layout gives VOCO's paste keys another job, so VOCO can't paste. … | On X11, and on Cinnamon under Wayland, neither Shift key makes Shift+Insert in your layout. |
| With Caps Lock or Num Lock on, your keyboard layout gives VOCO's paste keys another job, so VOCO can't paste. … | The same, but only while that lock is on. |
| With Slow Keys on, your desktop ignores key presses as short as VOCO's, so VOCO can't paste. … | On GNOME, or in an X11 session, Slow Keys is on in the accessibility settings. |
| Your desktop's Bounce Keys ignores a key for more than a second after it comes up, so VOCO can't paste. … | On GNOME, or in an X11 session, Bounce Keys is on with a delay above 1 second. |
| Your desktop's Bounce Keys ignores Insert for so long after it comes up that VOCO can't paste beside your screen reader. … | On GNOME 48 or later with Orca, Bounce Keys' delay is as long as the keyboard's repeat delay, or nearly. |
| Desktop paste is not enabled. | `VOCO_DESKTOP_PASTE=0` is set in VOCO's environment. |

<!-- VOCO 2026.0.59 and earlier link here by this anchor. -->
<a id="ydotoold-ydotool-daemon"></a>

### Wayland paste keys

On Wayland, VOCO presses the paste keys through its own virtual keyboard, a
device named "VOCO virtual keyboard" that it creates on `/dev/uinput`, the
kernel's interface for virtual input devices. The keyboard has three keys, the
two Shift keys and Insert. VOCO creates it when it starts
in a Wayland session, so the compositor has added it long before the first paste,
and keeps it until VOCO quits; the kernel then removes it and releases any key it
still held. If VOCO can't create it at startup, it tries again before each paste.
X11 sessions need no device: VOCO sends the keys through the X server.

On GNOME with the [companion](../../integrations/gnome/README.md) attached, the
companion presses the paste keys instead, from a keyboard of its own inside GNOME
Shell. From version 17 it asks VOCO for its work, so a confined VOCO, which can
answer GNOME Shell but not call it, can use it too; with an older companion, VOCO
keeps using its own keyboard. The companion sends the same Shift+Insert, takes
work only from VOCO and sends nothing while a modifier is held, or while no app
and no text field of GNOME's own would get the keys; VOCO then keeps the words
for the next window. GNOME turns it off at the lock
screen, so it can't type there. VOCO still needs access to `/dev/uinput`, which
setup checks, because its own keyboard types whenever the companion isn't
attached.

Each paste is Shift+Insert. VOCO's own keyboard sends its key events 12 ms apart,
the companion sends them at once. In Cinnamon
on Wayland, Shift stays down until the app has read the paste, for 1 s at most.
Spaces
travel inside the pasted text, never at a paste's edge, because Chromium's
address bar strips the spaces around pasted text and its rich-text fields turn
a space pasted alone into a no-break space. So while you speak, each
paste ends inside your words, and the last letter waits for the next ones. When
you pause for about a second it goes out on its own, and the space before your
next words is pasted alone, which a rich-text field can make the one no-break
space of that pause. Passive evdev ignores VOCO's keyboard, so its keys never
count as your shortcut or a held modifier.

No daemon, service, socket or group is involved. VOCO needs only read and write
access to `/dev/uinput`, which the package gives the user of the active local
session. If `voco --check-desktop-input` says VOCO can't open `/dev/uinput`, sign
out and back in once, then check again. [Access to /dev/uinput](#access-to-devuinput)
covers the rest.

After an upgrade from a version that pasted through `voco-ydotoold.service`,
VOCO's first start in a Wayland session retires that service for your login: it
removes the service's enablement link, stops the service and reloads your user's
service manager. It acts only when the link points at
`/usr/lib/systemd/user/voco-ydotoold.service` and that file is gone.

#### Access to /dev/uinput

The package installs `/usr/lib/udev/rules.d/70-voco-uinput.rules`:

```text
KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"
```

`uaccess` gives the user of the active local session read and write access to
`/dev/uinput` through an ACL, which logind moves when another user's session
becomes active. No group is involved. Other accounts, users signed in only
remotely and system services get no access.
`/usr/lib/modules-load.d/voco-uinput.conf` loads the `uinput` module at boot.
Installing or upgrading the package also loads the module and asks udev to apply
the rule, so the active local session usually has access at once.

If VOCO still can't paste on Wayland:

1. Sign out and back in once, so that the rule applies to your new session.
2. Run `voco --check-desktop-input` and fix what it names.
3. Run `getfacl /dev/uinput`, from the `acl` package. A line
   `user:<your user name>:rw-` shows that you have access. If it's missing,
   check that you signed in at this computer, not over SSH or a remote login,
   and that no rule in `/etc/udev/rules.d/` replaces VOCO's.

An administrator who prefers another policy can replace the rule. A file with
the same name in `/etc/udev/rules.d/` takes its place, and package upgrades leave
it alone; linking that name to `/dev/null` turns the rule off. For example, to
give access only to members of a dedicated group:

```text
KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="uinput", MODE="0660", OPTIONS+="static_node=uinput"
```

Create the group with `sudo groupadd --system uinput` and add each user who
dictates with `sudo usermod -aG uinput "$USER"`. Restart the computer after any
change to the rule. Unlike `uaccess`, a group gives its members access at all
times, even when they aren't signed in at the computer. Don't use the `input`
group, which lets every program you run read all keyboards, or make
`/dev/uinput` world-writable, which lets any account type into your session.

## Shortcuts by desktop

VOCO's shortcut combines Alt, Control or Super with a key. Super+X is the
default, and Alt+D and Alt+Shift+D are the other presets; a saved shortcut is
never changed. A grab that takes only an Alt chord's letter, as the companion's
and GNOME's keyboard shortcuts do, leaves the focused app seeing Alt pressed and
released alone, so Firefox, Thunderbird, LibreOffice and VS Code open their menu
bar and it takes the pastes that follow. A lone Super opens nothing in an app.

GNOME 46 shows each key to the input method before its own shortcuts. Under a
layout without Latin letters, such as Russian or Greek, that types Super+X into
the focused field instead of running GNOME's shortcut. The companion shows the
input method a Latin X there, which it leaves alone. Without it, as in the snap
on Ubuntu 24.04, a Super shortcut with a letter does nothing while a field has
the keyboard in such a layout; one with Ctrl as well, such as Ctrl+Super+X, and
Alt+D do. GNOME 48 and later have no such fault.

| Desktop | How the shortcut reaches VOCO |
| --- | --- |
| GNOME 46, 48, 50 or 51 on Wayland, [companion](../../integrations/gnome/README.md) attached | Shell grabs Super+X, Alt+D or Alt+Shift+D, so the focused app never sees it. |
| Wayland with Super+X, Alt+D or Alt+Shift+D, no companion | Passive evdev. The focused app also acts on the chord. |
| Wayland with any other shortcut | A desktop keybinding that runs `voco --toggle`. |
| X11 | VOCO's key grab, for any shortcut it accepts, on the root window and on each top-level window. It toggles on release, so the paste keys reach the app. The key is the one that types the letter in the keyboard layout you use, or the letter's place on a US keyboard where none of your layouts has it, and VOCO follows when you change layouts. Where another program holds that key with the same modifiers, the shortcut stays on the key it was on until that program lets go. |
| Wayland, VOCO Dictation selected | The IBus engine consumes the chord in eligible fields. |

With passive evdev, few apps act on Super+X, but browsers move the cursor to
the address bar on Alt+D and terminals delete a word. VOCO notifies "Your
shortcut also reached the app" once per launch, with the fix for your desktop.
When VOCO can read no keyboard and no companion or input source takes the
chord, the shortcut does nothing: shortly after VOCO starts it notifies "Your
shortcut can't reach VOCO yet" once, with the same fix. While setup is open the
notice waits, since setup's last screen says it. Outside GNOME that
stops once a key you bound to `voco --toggle` has toggled VOCO. VOCO can't
see which key you bound, so it shows no keys for the shortcut and says to
press the key you bind to `voco --toggle`. Sway and Hyprland have no keyboard
settings, so there setup, the notice and Settings give the
[lines to add to the compositor's configuration](../install.md#wayland-compositor-shortcuts)
instead. In an X11 session the same notice says when your desktop or another
program holds the shortcut, until a key you bound has toggled VOCO.

When the companion that took the chord stops, as when you turn it off, VOCO
notifies "Your shortcut no longer reaches VOCO" once, unless the companion is
back within a few seconds or something else takes the chord. During a dictation
the title is "VOCO is still listening", and the notice says first how to stop
it: from the tray menu, or by locking the screen where the desktop shows no
tray. GNOME turns extensions off behind its lock screen, so no such notice comes
there, nor just after you unlock.

`voco --toggle` connects once to VOCO's owner-only socket,
`$XDG_RUNTIME_DIR/voco.sock`; the connection is the request. It never launches
VOCO, doesn't report whether recording started, and exits 1 with "Could not
reach VOCO's private control socket" when VOCO isn't running. A desktop runs
the command again for each repeat while the key is held; VOCO takes those
for what they are, so one press toggles once however long you hold it, unless
your keyboard is set to repeat fewer than ten times a second or to wait 2
seconds or more before it does. A press
within 2 seconds of the last takes effect 150 ms later, the time VOCO needs to
tell it from a repeat. Where VOCO can read neither the keyboards nor the GNOME
panel, a paste waits until 400 ms after the last run of the command, so a
modifier the key was bound with is up before VOCO types; one held longer makes
the paste another shortcut, which types nothing. That leaves GNOME without the
panel, KDE Plasma before 6.3 and other compositors: on Hyprland and Sway the
compositor's keys go under Shift alone whatever is held, and from Plasma 6.3
KWin tells VOCO which modifiers are down. VOCO briefly holds
Shift while it pastes, so bind the key with modifiers ignored, or add a second
binding with Shift, such as F8 and Shift+F8. [Install VOCO](../install.md) lists
the settings for common desktops.

### IBus input source

While the **VOCO Dictation** input source is selected, its engine arms VOCO's
shortcut for 1 second at a time, renewed while VOCO keeps asking, in a focused
field that supports preedit, reports a known and current content type, isn't
for a password, PIN or terminal, and has no private or hidden-text hint. While
armed, it consumes the chord and tells VOCO to toggle, and passive evdev ignores
the chord. When VOCO closes its connection to the engine, as when its window
loads again, the engine stops taking the chord at once. On X11 VOCO's own grab
takes the chord first, so the input source adds nothing there. The engine never
edits text.

### Keyboard access for evdev

Passive evdev reads keyboards under `/dev/input`, which usually takes the
`input` group. That group lets every program you run read every keystroke,
passwords included, so prefer the GNOME companion, a `voco --toggle` binding or
the IBus input source. VOCO finds keyboards as they appear, through inotify or
polling, and keeps watching when none is readable at startup.

These are keys, not letters: VOCO watches the ones that type X and D on a QWERTY
keyboard, the same on AZERTY and QWERTZ. On Dvorak and BÉPO both letters are on
other keys, and on Colemak and Workman D is. There use the companion, or save a
shortcut other than the three presets, which VOCO doesn't watch, and bind it to
`voco --toggle`.

## Known limits

- Recognition is English only.
- Text reaches only apps that paste on Shift+Insert. A passing desktop input
  check can't show that an app accepts it, and VOCO can't tell whether a paste
  landed.
- VOCO checks its originating desktop session before copying and sending
  keys, on X11 as on Wayland, and an inactive result stops the paste. On
  Wayland an unavailable status permits it, and a later session switch can
  still redirect keys. A user signed in only
  remotely has no access to `/dev/uinput`.
- While the screen is locked, VOCO sends no keys and its shortcut doesn't start
  dictation, and locking the screen stops a dictation and closes the microphone
  of **Test microphone**. VOCO knows about the lock in these ways:
  - GNOME and KDE Plasma report it to logind.
  - A desktop session that is no longer the one in front counts as locked:
    after a switch to another user or a text console, and behind the greeter
    that light-locker shows as its lock screen.
  - The Xfce, Cinnamon and MATE screensavers report nothing to logind, so the
    `.deb` and RPM follow those three themselves; there an active screensaver
    counts as a lock even when it asks for no password.
  - The lockers people start themselves report to nobody, so the `.deb` and
    RPM know them by their running program: swaylock, hyprlock, gtklock and
    waylock on Wayland, i3lock, slock, xsecurelock, xtrlock and xlock on X11,
    physlock on the console, and xscreensaver 6 while it blanks or locks.
    VOCO looks for them once a second while it dictates or **Test microphone**
    is open, when you press the shortcut and before it types: a dictation stops
    about a second after the lock, with the microphone open until then, and from
    a tenth of a second after the locker started VOCO types nothing.
  - The `.deb` and RPM also stop a dictation when logind asks the session to
    lock, as `loginctl lock-session` and idle tools such as swayidle, hypridle
    and xss-lock do, whichever locker they start.

  The snap can reach neither the screensavers nor other programs, and knows
  only what logind reports: the lock on GNOME and KDE Plasma, and a session
  that is no longer in front.
  The Xfce, Cinnamon and MATE screensavers empty the clipboard when they ask
  for the password, so the words VOCO copied there at the lock, those it hadn't typed,
  are gone after unlocking. A screensaver takes the keyboard before it says it
  is active: what VOCO pastes in between, well under a second of speech, still
  goes to the lock screen, and on Cinnamon into its password field.
- logind reports the lock of one session, and VOCO follows the one its window
  is in. Started outside it, as over SSH, VOCO finds it by its display. When it
  can't, as on GNOME and KDE Plasma on Wayland, when you are signed in to two
  desktops at once or when you start the snap over SSH, VOCO starts nothing
  while any desktop it could be on is locked or while none is in front, and
  says **One of your desktops on this computer is locked or not in front**.
  Unlock that desktop or sign out of it, or, if you started VOCO over SSH, open
  it from the desktop you are using instead.
- In a desktop that you start by hand outside a graphical session, such as a VNC
  server over SSH, VOCO follows the lock of no session, and its log says **VOCO
  can't tell which login its window is in**. Stop dictation before you lock that
  desktop. The snap, and VOCO on a VNC server that runs as your systemd user
  service, can't tell such a desktop from yours at the computer: there VOCO
  starts nothing while the one at the computer is locked or not in front, and
  says so as above. Opening VOCO again changes nothing: unlock the one at the
  computer or sign out of it.
- VOCO can't see a screen locker that is none of those: one that isn't named
  above or runs under another name, xscreensaver before version 6, and for
  the snap every locker and screensaver outside GNOME and KDE Plasma. On Sway
  and Hyprland, a locker that ends without unlocking leaves the screen locked
  while VOCO takes it for unlocked. A dictation running when such a lock
  begins keeps listening, and what it hears is typed into the lock screen,
  its password field included, or lost behind it. Stop dictation before you
  lock there, or make the locker report its lock: lock with a script that
  tells logind, and use it for your lock key and your idle tool:

  ```sh
  #!/bin/sh
  hint() {
    busctl call org.freedesktop.login1 /org/freedesktop/login1/session/auto \
      org.freedesktop.login1.Session SetLockedHint b "$1"
  }
  hint true
  your-locker   # in the foreground, so it returns when you unlock
  hint false
  ```

  Locking then stops a dictation there as it does on GNOME.
- Beside the Orca screen reader on Wayland, in GNOME 48, KDE Plasma 6.4 and later,
  the desktop gives Orca its own keys, Insert among them, and an app gets Insert
  only when it is pressed twice in a row. VOCO does that for each paste. These
  cases remain:
  - On KDE Plasma it works from 6.4.3, and phrases go out at least 0.6 seconds
    apart, the keyboard's repeat delay. From Plasma 6.6.7 it needs key repeat,
    which **System Settings** has under **Keyboard**: with it off VOCO can't type
    and says so.
  - The snap can't type beside Orca without the [VOCO
    panel](../install.md#gnome-panel).
  - On GNOME without the VOCO panel your words come twice while Orca sleeps for
    an app or its keys are turned off, and with an Orca before 50 in its laptop
    layout, which VOCO can't learn of. With that Orca on KDE Plasma each phrase
    comes once, after an Insert that a terminal shows as `^[[2~` and an editor may
    take for its overwrite switch.
  - In an app that inhibits system shortcuts, as below, your words come twice
    with Orca's laptop layout, and from GNOME 51 with either layout.
  - With Bounce Keys on, its delay must be shorter than the keyboard's repeat
    delay, as both are unless you change them. VOCO says so when it isn't.

  Your microphone also hears what Orca says through speakers, so use headphones.
- A screen reader finds the snap's window but nothing in it. WebKit's web
  process joins the accessibility tree through a name it owns on the
  accessibility bus, and strict confinement refuses it that name: snapd has no
  interface that allows it. With a screen reader install the `.deb`, which isn't
  confined and gives it every control.
- On GNOME, apps that inhibit system shortcuts, such as virtual machines and
  remote desktops, receive the companion's chord. In the Shell's own dialogs the
  chord only stops a dictation, and without the companion the shortcut that the
  snap keeps in GNOME's settings does nothing in the Shell's menus and dialogs.
- The companion supports GNOME 46, 48, 50 and 51, and `voco --check-panel` reports
  other versions as unsupported. Elsewhere VOCO uses the tray, which on GNOME
  needs an AppIndicator extension. Debian 13 and Fedora 44 don't turn one on.
- Automated tests use synthetic audio in private X11, Wayland, GNOME and
  Chromium sessions, not physical microphones, other desktops or other apps.
  Hosted CI runs the desktop suites on Ubuntu 24.04 with GNOME 46, and only the
  companion on GNOME 50 and 51; GNOME 51 comes from a Fedora 45 container. On
  Debian 13 and Fedora 44 it checks the dependencies and the speech runtime, not
  a desktop.
- The RPM carries no OpenPGP signature of its own; the release's signed checksum
  lists authenticate it, as [Install VOCO](../install.md#fedora) shows.
