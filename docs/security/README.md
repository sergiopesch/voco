# Security

This page covers what VOCO trusts, what it keeps on disk and what it can reach
on your computer. To report a vulnerability, follow the
[security policy](../../SECURITY.md). [Architecture](../architecture/README.md)
follows one recording from start to finish, and
[Platform support](../platform/README.md) covers the helper programs.

## Trust model

VOCO runs as your login, with your permissions. Its boundary is your user
account: its files and sockets are private to you, and each socket checks that
the process at the other end runs as you. VOCO doesn't defend against a program
that already runs as you. Such a program can read VOCO's files, start and stop
dictation, and send keys the same way VOCO does.

VOCO has no account, telemetry or cloud service. Recognition runs in a local
worker process, and audio and transcripts stay on the computer. On its own, VOCO's
only network request is the [release check](#release-check); only
[Install update](#install-update), when you choose it, downloads a release.

## What VOCO keeps

| Data | Location | Kept until |
| --- | --- | --- |
| Settings | `$XDG_CONFIG_HOME/voco/config.json` | You change or reset them |
| Copy of the settings | `$XDG_CONFIG_HOME/voco/config.json.last` | The next save replaces it, or a reset deletes it |
| Settings before a reset | `$XDG_CONFIG_HOME/voco/config.recovery-backup-*.json` | The next reset deletes it, or you do |
| Release check | `$XDG_CONFIG_HOME/voco/update-cache.json` | The next check replaces it |
| Note that `voco --toggle` has reached VOCO, an empty file | `$XDG_CONFIG_HOME/voco/toggle-command` | You reset the settings |
| [Login start](../architecture/README.md#start-at-login) entry | `$XDG_CONFIG_HOME/autostart/voco-login.desktop` | You turn off **Start VOCO when you sign in**, run setup again or reset the settings |
| [Install update](#install-update)'s download | `$XDG_STATE_HOME/voco/update/` | The install finishes, fails or is cancelled, or VOCO starts again after a quit or a crash interrupted it |
| Crash journal | `$XDG_STATE_HOME/voco/crash-recovery/active.json`, in the snap `$SNAP_USER_COMMON/voco/crash-recovery/active.json` | The recording finishes or, if VOCO ends first, the next start moves it to Review |
| Review | `recovered.json` beside the crash journal | You discard the entry, or five newer entries push it out |
| [Opt-in logs](../architecture/README.md#logs) | `performance/`, `stream-performance/` and `hotkey-trace.jsonl` in `$XDG_STATE_HOME/voco/` | They rotate at 8 MiB |
| Debug audio | `$XDG_STATE_HOME/voco/debug-native-captures/` | You delete it |

The directories that hold this data are 0700 and the files 0600, owned by you.
VOCO refuses symbolic links and files that another account owns. Above them,
`$XDG_STATE_HOME` itself may be a symbolic link you made, as to another volume,
except for debug audio. On a volume that can't keep these folders private, as
FAT and exFAT usually can't, VOCO keeps no crash journal. VOCO writes settings
through a private temporary file and a rename, and opens journal files without
following links and only when they have a single hard link. When a file can't
be opened safely, VOCO reports it rather than using it. If the kept release
check can't be opened, VOCO asks GitHub again and replaces it. The login start
entry's folder is the one exception: it is the desktop's shared startup folder,
whose permissions VOCO leaves alone. The entry itself is 0600, written the same
way, and VOCO replaces or removes it only when it is a regular file you own.

The crash journal and Review hold dictated text, in plain form, up to 256 KiB
per entry. The opt-in logs hold timings and counters, with no dictated text,
audio or window titles. Debug audio exists only when `VOCO_DEV_NATIVE_CAPTURE`,
`VOCO_DEBUG_CAPTURE_AUDIO` and `VOCO_DEBUG_NATIVE_CAPTURE` are all set to `1`;
it then holds the raw audio of one recording per launch. Removing an entry
unlinks its file and doesn't overwrite the disk, so rely on disk encryption for
data at rest.

A crash leaves no core dump, which would hold dictated words and audio in
`/var/lib/systemd/coredump` or `/var/crash`, and which Ubuntu offers to send in
a problem report. As the first thing it does, VOCO sets its limit on the size of
a core dump to 1 byte, at which the kernel writes no file and starts neither
systemd-coredump nor Apport. The speech worker, WebKit's processes, the paste
helpers and `voco-browser-host` run with the same limit, in the snap too. Only
the kernel's log names a program that crashed. A program VOCO opens for you,
such as your browser, keeps the limit it would have had.

VOCO can't set that limit where an administrator allows none above 0, as with
`* hard core 0` in `/etc/security/limits.conf`. The kernel then still writes no
file, but it hands a crash to a program such as Apport, which decides what it
keeps. VOCO's log says so when it starts. Turn that program off on such a
computer if no dictated words may reach the disk.

Setting `VOCO_DEV_CORE_DUMPS=1`, for a developer, leaves your system's own
handling of crashes in place: a dump then holds everything the crashed process
had in memory.

## Clipboard and paste

VOCO copies each new phrase to the clipboard and the primary selection, then
sends Shift+Insert to whichever app has keyboard focus. It doesn't check which
app that is. Other programs in your session can read both selections, and a
clipboard manager may keep every phrase in its history. VOCO never restores the
earlier clipboard.

Before each paste, VOCO turns ASCII control characters, newlines and tabs
included, into spaces, so pasted text never presses Enter in a terminal or
submits a form. It refuses text outside 1 to 100,000 bytes. At Stop, words that
weren't typed go to the clipboard, or to Review if the copy fails.

## Input devices

On Wayland with the `.deb` or RPM, VOCO sends its paste keys through its own
virtual keyboard on `/dev/uinput`, the kernel's interface for creating input
devices, except on Hyprland, which sends them itself, and in Sway, where VOCO's
keyboard is one of the Wayland virtual keyboard protocol
([Local interfaces](#local-interfaces)). The uinput keyboard is the only kernel
device VOCO creates: it has only Insert and the two Shift keys, and VOCO keeps it
while it runs. Before its keys VOCO also reads which lock keys are on from the
keyboards' lights in `/sys/class/leds`. No daemon, socket or service stands
between VOCO and the kernel.

On GNOME with the companion attached, the companion presses VOCO's paste keys
instead, from inside GNOME Shell. It asks the application attached as
`com.sergiopesch.voco.Panel` for its work (`NextRequest`) and takes it from no
one else, sends only Shift+Insert, never while a modifier is held, and GNOME
disables it at the lock screen. Before the keys it looks whether a window or a
text field would get them, and tells VOCO only when none would.
A program of yours that owns
`com.sergiopesch.voco.Panel` while VOCO isn't running, before it started or
after you quit or removed it, could hand the companion a Shift+Insert. Where
the package's udev rule is installed, your access to `/dev/uinput` already lets
any of your programs do that, and in an X11 session any program can send keys.
On Wayland with the snap, or with the companion left enabled after VOCO is
removed, nothing else does: the companion is then what lets such a program
paste the clipboard into the focused app, so disable it in GNOME's Extensions
when you remove VOCO.

The package's udev rule tags `/dev/uinput` with `uaccess`, so logind gives the
user of the active local session read and write access through an ACL, and
moves it when another user's session becomes active. Other accounts, users
signed in only remotely and system services get none, and no group is involved.
The access belongs to your user, not to VOCO or to one session: while your local
session is active, any program that runs as you, even over SSH or as a user
service, can create its own keyboard or mouse and type into whichever app has
focus, terminals too. Access is checked when a program opens the device, so a
program that already holds a virtual device, as VOCO does, keeps it after the
ACL moves, and its keys reach whichever session is then active. VOCO therefore
asks logind whether the desktop session it started in is active, before copying
a phrase and again before sending keys. If logind reports that session inactive,
VOCO stops the paste and sends no keys. When logind can't answer, VOCO permits
the paste, but when logind refuses VOCO, as it refuses the snap until
`login-session-observe` is connected, VOCO stops the paste, on X11 as on
Wayland. These checks do not lock the session: a switch after the last check
can still redirect the keys. VOCO also follows the screen lock that logind
reports for that session: while the screen is locked it sends no keys, neither
its shortcut nor the Chromium extension starts a dictation, and locking the
screen stops one. It closes the microphone of the voice test, Say it and the
microphone test too. A session that logind reports as no longer active counts as
locked in the same way, on X11 as on Wayland: after a switch to another user or
a text console, and behind the greeter that light-locker shows as its lock
screen. A VOCO that runs
outside the session its window is in, as one started over SSH with the
desktop's `DISPLAY` does, finds that session by its display: by the X server or
compositor behind it, or by the display's name in logind. If neither tells,
VOCO goes by every session its window could be in: your graphical ones, or
without one your text consoles'. It then neither listens nor types while any of
them is locked or while none is in front, and it says so when it refuses to
start. Only in a desktop that belongs to no such session, such as a VNC server
you started by hand over SSH, does VOCO follow no session's lock; its log says
so. Logind has to tell VOCO that the server runs in another session: the snap
can't ask, and for a VNC server that runs as your systemd user service logind
names no session. There VOCO goes by the desktop at the computer as well, and
refuses while that one is locked. The `.deb` and
RPM also stop a dictation when logind asks the session to lock, as
`loginctl lock-session` and idle tools do; that request alone refuses nothing
afterwards, because logind sends it whether or not a locker answers.

GNOME and KDE Plasma report their lock to logind. The Xfce, Cinnamon and MATE
screensavers don't, so the `.deb` and RPM also listen on the session bus for
those three (`org.xfce.ScreenSaver`, `org.cinnamon.ScreenSaver` and
`org.mate.ScreenSaver`) and treat an active one as a lock, whether or not it
asks for a password. A screensaver takes the keyboard before it announces that
it is active, so a paste VOCO sends in between, well under a second of speech,
still reaches the lock screen; on Cinnamon it lands in the password field. VOCO
only listens and asks whether one is active; it never
starts or controls a screensaver. Any program of yours can own those names on
your session bus, and one that did could only stop VOCO from typing. The snap's
confinement lets it neither call those screensavers nor hear them, so the snap
knows only what logind reports.

The lockers people start themselves, such as swaylock and i3lock, report to
nobody, and each runs only while it covers the screen. The `.deb` and RPM
therefore know them by their process: swaylock, hyprlock, gtklock, waylock,
i3lock, slock, xsecurelock, xtrlock, physlock, xlock, and the two programs
xscreensaver 6 runs while it blanks or locks. While one of them runs in your
login, the screen counts as locked. xscreensaver also runs one of its two as
it starts, for a moment, or for the five seconds of its splash where it shows
one, and the screen counts as locked for that long. VOCO finds them in `/proc`, where it reads
each process's name and, for one with a locker's name, the login it belongs
to and the user it runs as, so another person's locker on the same computer
doesn't count, and one that a system service starts as you, as some sleep
hooks do, does. slock gives up its user as it locks. Where its login doesn't
tell either, VOCO on X11 asks your X server which programs are connected to it,
and counts slock if it is one of them. It reads
nothing else of any process and never starts or signals one. It looks once a
second while a dictation runs or starts or **Test microphone** is open, when the
shortcut is pressed and before each paste, and not while it is idle. A dictation
therefore stops about a second after the lock, and the microphone is open until
then. A paste that falls in that time types nothing: it looks again before its
keys, unless it looked in the tenth of a second before, so at most one paste can
still reach a locker that takes the keyboard that fast. Any program of yours can run under
one of those names, and one that did could only stop VOCO from typing. The
snap's confinement lets it read no other program's process.

A locker that is none of these is invisible to VOCO: one with another name,
xscreensaver before version 6, and for the snap every locker and screensaver
outside GNOME and KDE Plasma. On Sway and Hyprland the compositor keeps the
screen locked when its locker ends without unlocking, and VOCO then takes the
screen for unlocked. A dictation running when such a lock begins keeps
listening behind it, and the keys VOCO sends go to the lock screen, where the
password field can receive what you say, or are lost behind it. Stop dictation
before you lock the screen there, or lock through a script that reports the
lock to logind ([platform notes](../platform/README.md#known-limits)).

A typing daemon that runs as you needs this same access, and adds a socket that
every program running as you can write to. The `input` group grants far more:
every program you run, in any of your sessions, can read every keystroke on
every keyboard, passwords included. Access to `/dev/uinput` lets a program
create devices, not read other keyboards. To use another policy, see
[Access to /dev/uinput](../platform/README.md#access-to-devuinput).

Passive evdev reads keyboards under `/dev/input`, which usually takes the
`input` group. Membership lets every program you run read every keystroke,
passwords included. VOCO uses those events only to detect its shortcut and to
wait for modifier keys to be released, and ignores its own virtual keyboard, but
the group grants the same access to everything else you run. The GNOME
companion, the IBus input source and a `voco --toggle` binding need no such
access.

In an X11 session the X server tells any program of yours that asks about every
key, and VOCO asks only while a press of its shortcut would stop a dictation, to
hear it while a menu has the keyboard. It compares each key with the shortcut and
keeps none.

## Package scripts

Each package runs one script as root when it is installed or upgraded: it loads
the `uinput` module, reloads the udev rules and re-triggers `/dev/uinput`, each
step limited to 10 seconds, and ignores their failures. The Debian script also
changes VOCO's own directories from 0775 to 0755, and has the systemd of everyone
signed in read its unit files again, for the
[memory drop-ins](../linux-packaging.md#when-memory-runs-out), as Fedora's systemd
does after any package that brings some. Neither package runs anything
at removal, declares configuration files, or changes users, groups, services,
GNOME extensions or files in a home folder.

The RPM ships no SELinux policy and changes no labels, so its files keep the
default labels for their paths. On Fedora 44 in enforcing mode, installing and
removing the RPM, `voco --check-desktop-input` and the speech worker raise no
denials.

## Local interfaces

| Interface | Used by | Checks |
| --- | --- | --- |
| `$XDG_RUNTIME_DIR/voco.sock` and `voice.sock` | `voco --toggle` and desktop bindings | Private directory, socket 0600, peer user ID must match. Each connection is one toggle. |
| `$XDG_RUNTIME_DIR/voco-activate.sock` | A second `voco` launch, such as a click on VOCO's launcher | The same directory, mode and peer check as the trigger socket. Each connection only presents VOCO's window; it never starts or stops dictation. |
| `$XDG_RUNTIME_DIR/voco/ibus-engine.sock` | VOCO, talking to its IBus engine | Directory 0700, socket 0600, peer checks on both sides, 1-second timeout, requests up to 65,536 bytes and replies up to 64,000. Protocol 6 rejects every text operation. |
| `$XDG_RUNTIME_DIR/voco-browser/exact-field.sock` | `voco-browser-host` | Directory 0700 and a socket owned by you with no group or other access; peer user ID must match. |
| Hyprland's command socket, `$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket.sock` | VOCO, on Hyprland, for each paste | Only a socket owned by you, in a folder the signature names without a path. One request per connection: `sendshortcut` with Shift and Insert's key code for the focused window, and nothing else. |
| The Wayland display, `$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY` | VOCO, wherever its uinput keyboard types, in the snap on GNOME without the companion, in Sway and on KDE Plasma | In Sway, one keyboard of the virtual keyboard protocol with the seat's keymap, which sends only Shift and Insert. With KWin, one object of `org_kde_kwin_keystate`, which says whether Shift, Control, Alt, Meta and AltGr are down, never a key. The packages' desktop entry asks KWin for that interface, which Plasma 6.3 to 6.5 give only to a program that asks. For the uinput keyboard and GNOME's portal, the seat's keymap alone, read before the keys, and on Cinnamon before each copy too, to learn which Shift key pastes. |
| `com.sergiopesch.voco.Panel1` on the session bus | The GNOME companion | `Attach` succeeds only for the current owner of `org.gnome.Shell`. `CompanionAsking` tells any caller whether the attached companion asks for work, for the snap's `voco --check-desktop-input` and `--check-panel`. In the snap, `Toggle` starts or stops dictation for any caller on your session bus, as `voco --toggle` does for any program you run: VOCO's entry in GNOME's keyboard shortcuts calls it. Every other method answers only the attached connection, and VOCO accepts the companion's paste and modifier reports only for the request it has open. |

Peer checks use `SO_PEERCRED`. Without `XDG_RUNTIME_DIR`, the trigger and
activation sockets move to `voco-<uid>` in the temporary directory, which must
be private to you, or owned by root, sticky and world-writable. The IBus and
browser sockets have no such fallback. When VOCO exits, it removes the trigger
socket only if the file is still the one it created. Any process running as you
can use these interfaces; they keep other accounts out, not your own programs.

## The app window

VOCO's interface is a local web page in WebKitGTK. Its content security policy
loads scripts only from the app, allows network connections only to VOCO's own
IPC and `api.github.com`, and allows media only from the app and microphone
streams. Tauri's capability file gives the page Tauri's core defaults and a
short list of window controls, plus VOCO's own commands; Rust registers the
global shortcut itself. VOCO grants microphone requests that ask for audio
only, and denies any request that includes a camera.

The window opens only these links through `xdg-open`: release pages under
`https://github.com/sergiopesch/voco/releases/tag/`, whose tag must be `voco.`
and a version of digits, letters, dots and hyphens, so nothing in an address
from GitHub's answer can lead to another page; the
[Wayland paste keys section](../platform/README.md#wayland-paste-keys) of the
platform guide and the snap's section of the install guide, on GitHub; the
companion's page on extensions.gnome.org; and the bug form that **Report a
problem** builds in Rust. It refuses every other address.

## Release check

After startup, and when you change the update channel, VOCO asks the GitHub
releases API for the 12 newest releases, unless its cached answer is younger
than 6 hours. While automatic checks are on, a check that gets no answer, as
before the network is up or behind a firewall, is asked again every 10 minutes
until one comes. **Check for updates** in Settings always asks. The request
carries no account or device identifier, though GitHub sees your IP address.
The check only tells you a release exists; only [Install update](#install-update)
downloads one. To make no request unless you ask, open **Update settings** on the **Updates**
page and set **Update checks** to **Only when I choose**.

`scripts/check-privacy.sh` checks this on a release build. With update checks
off and no network, no VOCO process connects, sends or binds to an internet
address, or asks DNS anything, idle or dictating. With them on, the only host resolved and reached is
`api.github.com`, and the speech worker reaches nothing. In both runs a
microphone stream exists only while dictation runs. It runs in a container on
Linux, with no desktop, so it shows what VOCO itself contacts, not what a desktop
around it does. It never chooses Install update.

## Install update

Only **Install update**, which you choose in Settings, downloads anything. It
runs in the `.deb` and RPM, never in the snap or a source build, and only for a
release newer than the one running.

1. **Download.** VOCO builds each address from the release version itself,
   never from the releases API's answer: the release's `voco_checksums.txt`,
   its signature and this system's package, which it picks as the guided
   installer does (the `.deb` with APT, the RPM with DNF, and on a system with
   both the one the system itself was installed with), from
   `github.com/sergiopesch/voco/releases/download/`. It follows a redirect only
   to `release-assets.githubusercontent.com` over HTTPS, at most three, and
   refuses files larger than any release. The files go into
   `$XDG_STATE_HOME/voco/update/`, a folder only you can open, each created new
   and owner-only.
2. **Verify.** `gpgv` checks the signature against the release key VOCO
   carries, and only a good signature made by its fingerprint
   (`B33C7C6AAEC8C20433A7A837540796453D8E3865`) counts. Then the package's
   SHA-256 must match the signed list, and `dpkg-deb` or `rpm` must report
   VOCO, that version and x86-64.
3. **Install.** Only `pkexec` runs `/usr/libexec/voco-update-helper`, through
   the polkit action `com.sergiopesch.voco.update`, which asks for an
   administrator's password every time and refuses inactive and remote
   sessions. The helper takes the download folder and the version, and nothing
   else. It accepts the folder only if it belongs to the user who asked and no
   one else can write to it, copies the three files into
   `/var/cache/voco-update/`, where that user can't change them (it sets its
   own umask, so this doesn't depend on the session's), and verifies
   that copy again exactly as in step 2. It refuses a release that isn't newer
   than the installed one, so an old signed release can't be put back, and it
   refuses to start while another update is still running, for which it holds
   the lock `/run/voco-update.lock`. Then it
   runs exactly `apt-get install` or `dnf install` on the copy, with a cleared
   environment, and checks that the package manager reports exactly that
   release. That decides, also where APT ends with an error over another package
   that was left half configured. While another program installs software it
   waits up to two minutes; for DNF it reads whether rpm's lock is held, and
   never takes it. It removes its copy whatever happens.
4. **Restart.** Once no dictation is running, VOCO starts `/usr/bin/voco` in a
   new session with your desktop's environment, after the running VOCO has
   exited, as the installer's launch does.

VOCO refuses to start an install while you dictate, and checks again just
before the password prompt. If you are dictating then, it keeps the download
and waits until 3 seconds after you finish, for at most 15 minutes. From the
prompt until it restarts, or the install fails, no dictation, voice test or Say
it can start. A failure at any step installs nothing, deletes the download and
says why; the release page's installer remains the way to update by hand. You
can cancel during the download and that wait; once the password prompt is up,
the system owns the install.

## Speech worker

VOCO starts `/usr/bin/python3 -E -s -B /usr/lib/voco/speech/stream_worker.py`
with pipes for its input and output. `VOCO_STREAM_PYTHON` and
`VOCO_STREAM_WORKER` can name other absolute files, which then run with your
permissions. The snap sets them to its own worker and to a wrapper that adds
only `LD_LIBRARY_PATH`, for the snap's private library folders, before running
the snap's Python 3.12 with the same flags. The flags make Python ignore `PYTHON*` variables and your own
site-packages, so neither can load other code into the worker. VOCO reads
response lines of up to 1 MiB, and the worker reads request lines of up to
4 MiB; a longer line ends the exchange. The worker keeps library output off the
protocol, keeps request data and transcripts out of its diagnostics, and refuses
a model whose SHA-256 doesn't match the pinned value, including one named by
`VOCO_NEMOTRON_MODEL`. Spelling conversion reads only the packaged
`spelling-varcon.tsv` at startup and runs on text the worker already holds.
My words and its taught versions reach the worker in each session start and
stay in its memory for that session. Its diagnostics never mention them, and
they never enter the crash journal or Review. Say it records like the voice
test: its text shows only in VOCO's window, and VOCO never pastes, copies or
journals it. Setup reads the account's full name through GLib, from the local
user database, to offer it as an entry; VOCO keeps it only if the user saves
it, and never logs it.

The packages' VOCO asks RealtimeKit, the system service that also serves
PipeWire, for a higher priority for the worker's threads, so recognition keeps
up beside busy programs. RealtimeKit takes the worker's process and thread
numbers and the priority, and grants nothing else. The snap sends the same
request through the desktop portal.

The worker can't open a socket. Before its Python starts, VOCO marks every
descriptor beyond the worker's standard streams close-on-exec, so it inherits
only its two pipes and VOCO's own standard error, sets no-new-privileges and
installs a seccomp filter. The filter refuses every socket and socket pair, Unix
ones included, and io_uring, which can open sockets without the socket call,
with "permission denied". A Unix socket would reach the session bus and your
user's service manager, which can start processes outside the filter, and a
Unix datagram pair can still send to other sockets. If VOCO can't install the
filter, the worker doesn't start.

VOCO also starts the worker with only the variables it reads: `HOME`,
`XDG_STATE_HOME`, the locale (`LANG`, `LC_ALL` and `LC_CTYPE`),
`NEMO_SPEECH_CPU_THREADS` and its own `VOCO_NEMOTRON_CONTEXT`,
`VOCO_NEMOTRON_MODEL`, `VOCO_NEMO_BACKEND`, `VOCO_PERFORMANCE_LOG` and
`VOCO_SILENCE_GATE`. So it isn't told where the session bus, the display, the
runtime directory or an SSH agent is.

The filter keeps the worker's own code and libraries off the network. It doesn't
contain a worker that something has taken over: that worker still runs as you,
reads and writes your files, and could leave a program for your next login to
start.

## The snap

VOCO's snap is strictly confined on `core24`. Beside the plugs of Snapcraft's
GNOME extension, which a desktop app needs, it plugs only `audio-playback`,
`audio-record` and `login-session-observe`. Without `network`, `home` or a
device plug, it can't reach the internet, read your home folder outside its own
folders or open `/dev/uinput` and `/dev/input`. Its settings and logs
live in `$SNAP_USER_DATA`, as does its login start entry, and it never reads a
package's settings. On the
session bus it owns `com.sergiopesch.voco.Panel` through a `dbus` slot: confinement lets it
answer GNOME Shell's calls but never call the Shell, so the companion asks it
for work. On GNOME Wayland the companion types for it when you added it;
otherwise GNOME's RemoteDesktop portal does, in a keyboard-only session that VOCO
opens only while you dictate and that sends only Shift and Insert. It closes as the
dictation ends, or a moment later, once you let go of the shortcut that stopped it. GNOME asks
you once, in its own dialog, and shows its orange remote-access icon for as long
as a session exists; its Stop ends the session and the dictation. On GNOME 48
and later the session's keys travel over GNOME's own keyboard connection, and
from GNOME 50 GNOME tells VOCO over it whether Shift, Control, Alt, Super or
AltGr is down, so a paste never goes out under a held modifier. That is all it
carries back: VOCO never learns which keys you press, and it keeps and logs
none of it. VOCO keeps
GNOME's restore token in its own settings folder, owner-only, and never logs it.
GNOME's keyboard shortcuts hold the snap's shortcut, as an entry named VOCO
that setup adds and Reset removes, so the focused app never receives it. VOCO
adds or moves that entry only when no other GNOME shortcut uses the keys, and
never changes another. Its command only calls the running VOCO's `Toggle`. On X11 VOCO types through its own connection to the X server, as for the
packages. Until `login-session-observe` is connected, logind refuses
the snap, which then can't see the screen lock: it sends no paste keys and opens
no microphone, not for the voice test, Say it or the microphone test either.
Taken away while VOCO listens, it closes the microphone within two seconds, as a
lock does. Until `audio-record` is connected, the snap opens no microphone and
names the `snap connect` command.
Its crash journal and Review are in `$SNAP_USER_COMMON`, which an update neither
copies nor locks. Up to 2026.0.82 they were in `$SNAP_USER_DATA`. At an update
snapd copies that folder for the new revision and keeps the old copy until it
removes the old revision, and a VOCO that still runs can't change the old copy any
more. So dictated text stayed there after its dictation was over, and after you had
discarded it from Review. A later VOCO moves the text out of its own revision's
folder as it starts. The copy in an older one goes with that revision.

## Chromium extension

The extension acts only in a tab where you click its toolbar button, and never
in incognito windows. It asks for `activeTab`, `scripting` and
`nativeMessaging`, with no host permissions, so it can't read other tabs. It
sends VOCO random tokens, document identifiers and counts of inserted
characters, never page addresses or field contents.

It inserts only into the plain text field that had focus when you pressed
Alt+Shift+V. It skips password fields and fields marked for one-time codes or
payment details, and gives up on a field once its focus, selection, content or
page changes. Chromium starts `/usr/libexec/voco-browser-host` only for the
extension's fixed origin, and the host refuses any other. VOCO expires each
request after 1.5 seconds and each field session after 660 seconds, and never
repeats text the field didn't confirm. The
[Chromium guide](../../integrations/chromium/README.md) covers the protocol.

## Dependency policy

`apps/desktop/src-tauri/Cargo.lock` and `package-lock.json` pin every
dependency. VOCO patches three Rust crates, as [vendor/](../../vendor/README.md)
records:

| Component | Change | Check |
| --- | --- | --- |
| glib 0.18.5 | [Backport](../../vendor/glib/VOCO-PATCH.md) of the RUSTSEC-2024-0429 fix | `scripts/verify-glib-backport.py`, in CI and packaging |
| global-hotkey 0.8.0 | [Event-driven X11 key grab](../../vendor/global-hotkey/VOCO-PATCH.md) | `scripts/verify-shortcut-backport.py`, in `npm test` |
| tray-icon 0.25.1 | [Fixed, caller-owned icon paths](../../vendor/tray-icon/VOCO-PATCH.md) | `scripts/verify-tray-backport.py`, in `npm test` |

CI runs `cargo audit` on the Rust lockfile and `npm run verify:security`, which
is `npm audit` at the moderate level. Scanners that match only version numbers
may still flag glib 0.18.5, because the fix is a backport. `cargo audit` also
warns, without failing, that `proc-macro-error` is unmaintained
([RUSTSEC-2024-0370](https://rustsec.org/advisories/RUSTSEC-2024-0370.html)); it
is a procedural-macro helper that runs only while VOCO builds. The root
`package.json` overrides minimatch to 11.0.1 or later for
[GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249), because
ESLint and typescript-eslint still ask for 10; it runs only while ESLint lints.
Drop the override once they accept 11. Check the warnings again when the
lockfile changes. A clean audit doesn't show that every dependency
is maintained or free of defects. Both packages install the third-party notices in `/usr/share/doc/voco/`.

## Release signing

One OpenPGP key signs every release. Its public half is in [KEYS](../../KEYS):

```text
B33C7C6AAEC8C20433A7A837540796453D8E3865
```

Confirm this fingerprint through a channel you trust other than the clone
itself. Each release has an annotated, signed `voco.<version>` tag and signed
checksum manifests, each with a detached `.asc` signature. `voco_checksums.txt`
lists the release files, including both packages, the installer and KEYS.
`voco_<version>_debian_checksums.txt` lists only the Debian package, and
`voco_<version>_rpm_checksums.txt` only the RPM.

The guided installer carries its own copy of the key and the fingerprint. It
downloads the package, `voco_checksums.txt` and its signature, and checks the
signature with `gpgv` against that key alone, requiring a valid signature from
that fingerprint. Then it checks the package's SHA-256 before APT or DNF sees
the file. If either check fails, it installs nothing.

The RPM itself carries no OpenPGP signature, so DNF warns that it skipped
OpenPGP checks when it installs the file. The signed checksum lists are what
authenticate it, which is why the guided installer and the
[manual install](../install.md#fedora) check them before DNF runs.

To check downloaded files by hand, put a manifest, its signature and the files
it lists in one directory. Then, from a clone, run
`scripts/verify-release.sh --keys KEYS` with the manifest's path. The script
imports only KEYS into a temporary keyring and accepts any key in that file, so
check the file's fingerprint first.

| Status | Meaning |
| --- | --- |
| 0 | Every listed file matches, and a key in KEYS signed the manifest. |
| 1 | A file is missing or differs, an entry isn't a plain file name, the signature is bad, or the check can't run safely. |
| 2 | The files match, but the signature is missing or can't be checked against KEYS. |

Hosted CI builds and tests the release application, but it never packages the
speech runtime or holds the signing key. The maintainer assembles, verifies and
signs each release on a Linux computer, from a clean tree at a signed tag whose
commit passed CI, then uploads it as a draft to check before publishing.
[Release process](../release-process.md) covers the steps.

## Known limits

- Programs that run as you share VOCO's access, including its sockets, its
  files, the paste helpers and `/dev/uinput`.
- Pasted text goes to whatever has focus when the paste happens, and VOCO
  can't tell whether it landed.
- In a terminal, pasted text reaches the program running there. A program that
  doesn't turn on bracketed paste reads it as typed keys, so dictating at a
  prompt that takes one-key answers, such as a coding agent's permission
  prompt, can answer it.
- On X11, every client in the session can read the selections and observe
  keyboard input.
- Dictated text stays in the crash journal until the recording finishes, or
  until the next start when VOCO ends first, and in Review until you discard it.
- Automated tests check these rules with synthetic audio in private sessions.
  They don't replace an independent review.
