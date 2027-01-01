# Install VOCO

VOCO 2026.0.82 comes as a Debian package for Ubuntu and Debian, an RPM for
Fedora and a snap in the Snap Store. Each includes the English speech model and
everything needed to run it, so VOCO needs no downloads after installation.

## Requirements

| Requirement | Details |
| --- | --- |
| Processor | 64-bit Intel or AMD (x86-64) with AVX2, FMA and F16C |
| System | Ubuntu 24.04 LTS, Ubuntu 26.04 LTS or Debian 13, which install the Debian package with APT, or Fedora 44 Workstation, which installs the RPM with DNF. [Supported systems](platform/README.md#supported-systems) lists their desktops. |
| Desktop | A Wayland or X11 session. GNOME 50 has no X11 session, so on Ubuntu 26.04 and Fedora 44 VOCO runs on Wayland. |
| Audio | A microphone, with PipeWire's PulseAudio service (`pipewire-pulse`), which the supported systems include. PulseAudio itself works only on X11 (see [Microphone problems](troubleshooting.md#microphone-problems)) |
| Wayland typing | Access to `/dev/uinput`, which the package gives the user of the active local session (see [Wayland paste keys](#wayland-paste-keys)) |
| Wayland shortcut | Outside GNOME 46, 48, 50 and 51, a desktop shortcut that runs `voco --toggle` (see [Wayland compositor shortcuts](#wayland-compositor-shortcuts)) |

To check the processor, run this command. It must print all three names.

```bash
grep -o -w -E 'avx2|fma|f16c' /proc/cpuinfo | sort -u
```

The guided installer checks this for you; APT, DNF and the Snap Store don't.
On a processor without them, VOCO shows **Processor not supported** when it
starts, names what's missing, and doesn't record.

## Guided install

Open a terminal in your desktop session and run the installer as your normal
user:

```bash
wget -qO voco-install https://raw.githubusercontent.com/sergiopesch/voco/voco.2026.0.82/install && bash voco-install
```

The installer asks for your password when APT or DNF needs it, and:

1. Checks that it runs on x86-64 Linux, and picks APT or DNF, whichever the
   system has. On a system with both, it picks the one the system itself was
   installed with. Then it checks for the other tools it needs, for glibc 2.39
   or later, that the processor has AVX2, FMA and F16C, that your account can
   use `sudo`, and that VOCO's [snap](#snap-store) isn't installed.
2. Downloads the package for that package manager, the Debian package for APT
   or the RPM for DNF, and the release's signed checksum list, trying each
   download up to three times.
3. Checks the list's signature with the release key built into the installer,
   then the package's checksum. If a check fails, it installs nothing.
4. Installs the package with APT or DNF, then checks that exactly this release
   is installed. If another program is installing software, such as an automatic
   update, it waits for it: for up to two minutes, and in a terminal DNF waits
   until it has finished. Over the same release it installs the package again,
   which puts back any file that is missing or damaged.
5. Runs `voco --check-desktop-input` to check [desktop input](#desktop-input).
6. Runs `voco --setup-panel`, which on GNOME 46, 48, 50 and 51 turns on the
   [VOCO panel](#gnome-panel) for your account.
7. Opens VOCO for a short voice test.

The last three steps belong to your desktop session. As root, over SSH or on a
text console the installer ends after step 4, with status 0. Then sign in to
your desktop as your own user, run `voco --setup-panel`, and open VOCO.

The installer doesn't touch your settings. VOCO keeps a saved shortcut, and
uses `Super+X` when it starts without one. Super is the key with the Windows or
logo symbol.

| Exit status | Meaning |
| --- | --- |
| 0 | VOCO is installed and desktop input works. As root, over SSH or on a text console, desktop input isn't checked. |
| 1 | The installer stopped. It prints the reason and, when it keeps one, the path of a private log. |
| 2 | VOCO is installed, but desktop input needs one more step. |
| 130 or 143 | The installer was stopped: 130 by Ctrl+C, 143 by a termination signal, as `kill` sends. Stopped while APT or DNF works, it says whether VOCO is installed already. Run it again. Where `sudo` lets your account run only APT or DNF, or asks for no password only for them, Ctrl+C may end just that command. |

After status 2, fix the problem the installer names until
`voco --check-desktop-input` passes. On Wayland it's usually
[access to `/dev/uinput`](#wayland-paste-keys): sign out and back in once. The
installer stops before panel setup, so on GNOME also run `voco --setup-panel`.
Then open VOCO.
[Troubleshooting](troubleshooting.md#the-installer-stops) explains the common messages.

### Install a specific release

Set `TAG` to the release you want. Download the installer and read it before
you run it.

```bash
TAG="voco.2026.0.82"
BASE="https://raw.githubusercontent.com/sergiopesch/voco"
wget "$BASE/$TAG/install" -O voco-install
less voco-install
bash voco-install
```

Each installer installs only its own release and carries the release key's
fingerprint. It also goes back from a newer VOCO, and says so before the
download. The installers of 2026.0.82 and earlier go back without a word on
Fedora, and can't on Ubuntu and Debian: run `sudo apt remove voco` first, which
keeps your settings.

## Snap Store

VOCO is in the Snap Store as [`voco`](https://snapcraft.io/voco). Install it
from the App Center, or run:

```bash
sudo snap install voco
```

The store connects the microphone (`audio-record`) and the session checks
(`login-session-observe`) itself, and keeps VOCO up to date, so the snap has no
Install update. It is strictly confined, which decides where it can type:

- **GNOME on Wayland:** through GNOME's own Remote Desktop permission, with
  nothing else to install. Setup asks for it once: choose **Allow typing**, turn
  on **Allow Remote Interaction** in GNOME's dialog, then choose **Share**. GNOME
  remembers the answer. While you dictate, GNOME shows an orange icon in the top
  bar, for at least five seconds; choosing **Stop** there ends the dictation and
  copies the rest of your words. Setup then adds **Super+X** to GNOME's keyboard
  shortcuts by itself, with nothing to confirm, so the shortcut works as soon
  as setup ends and the app you're typing in never receives it. Change it in
  VOCO's **Settings**, on the **Shortcut** page. If something else in GNOME
  already uses Super+X, setup says what and offers VOCO's other shortcuts.
- **X11 sessions:** through its own connection to the X server.

On GNOME, the [VOCO panel](https://extensions.gnome.org/extension/11710/voco/)
is optional: it adds live microphone bars and Stop to the top bar, and VOCO then
types through it, without GNOME's orange icon. Help in VOCO's Settings links to
it.

- **Other Wayland desktops:** it can't type, and setup says so. Use the Debian
  package or the RPM.

**With a screen reader, install the [Debian package](#guided-install), not the
snap.** A screen reader finds the snap's window but nothing in it, neither
setup nor Settings: confinement refuses the part of WebKit that draws the window
its name on the desktop's accessibility bus, and no permission allows it. The
Debian package isn't confined, and there a screen reader finds every control.
Without the [VOCO panel](#gnome-panel) the snap's typing doesn't reach your apps
beside Orca either, on Ubuntu 26.04 and other systems with GNOME 48 or later.

The snap also leaves out the IBus input source and the Chromium extension. Its
settings live in `~/snap/voco`, apart from the packages', so moving between the
snap and a package starts setup again. Install only one of them: both claim the
same name on the session bus. Remove the snap with `sudo snap remove voco`; the
installer stops before its download while the snap is installed.

The Snap Store updates the snap in the background. While VOCO runs, snapd holds
an update back and notifies you that it is pending: choose **Quit VOCO** in the
tray or panel menu, or run `pkill -x voco` where your desktop shows neither, so
the update can apply. Then open VOCO again. snapd waits 14 days at most. Then
the update goes in while VOCO runs, and VOCO starts no dictation until you do
the same: it says **VOCO was updated. Quit VOCO and open it again.**

If you turn off the microphone or session permission, VOCO says which one it
needs. Turn it back on in Ubuntu's **Settings** → **Apps** → **VOCO**, or run
`snap connect voco:audio-record` or `snap connect voco:login-session-observe`.
GNOME's Settings has no switch for the Remote Desktop permission. VOCO keeps
GNOME's answer in its own settings folder, so `sudo snap remove --purge voco`
removes it, and a new install asks again. Removing the snap can't reach your
GNOME settings, so VOCO's shortcut stays in GNOME's **Settings** → **Keyboard**
→ **View and Customize Shortcuts** → **Custom Shortcuts**. It runs nothing
without the snap, but GNOME gives its keys to nothing else: delete it there. A
new install of the snap takes the entry over, and VOCO from a package removes it
when it starts.

## Manual install

These commands download the latest published release, check the release key's
fingerprint and the signature, verify the package checksum and install the
package. Each block stops at the first command that fails, so the package is
installed only after every check passes. `gpgv` must report a good signature.

The release key's fingerprint is `B33C7C6AAEC8C20433A7A837540796453D8E3865`.
It also appears in [KEYS](../KEYS) and on each release page. Compare it with a
copy you trust before you rely on it.

A manual install doesn't check desktop input or turn on the panel, so
afterwards run `voco --check-desktop-input` (see [Desktop input](#desktop-input)),
follow [GNOME panel](#gnome-panel), then open VOCO from your app menu.

### Ubuntu and Debian

The commands need `curl`, `gpg` and `gpgv`:

```bash
sudo apt install curl gpg gpgv
```

```bash
(
  set -e
  mkdir -p ~/Downloads/voco-install
  cd ~/Downloads/voco-install
  curl -fLO https://github.com/sergiopesch/voco/releases/latest/download/voco_latest_amd64.deb
  curl -fLO https://github.com/sergiopesch/voco/releases/latest/download/voco_latest_checksums.txt
  curl -fLO https://github.com/sergiopesch/voco/releases/latest/download/voco_latest_checksums.txt.asc
  curl -fLo KEYS https://raw.githubusercontent.com/sergiopesch/voco/voco.2026.0.82/KEYS
  fingerprints="$(gpg --show-keys --with-colons KEYS | awk -F: '$1 == "fpr" { print $10 }')"
  test "$fingerprints" = B33C7C6AAEC8C20433A7A837540796453D8E3865
  gpg --dearmor < KEYS > voco-release-keyring.gpg
  gpgv --keyring ./voco-release-keyring.gpg voco_latest_checksums.txt.asc voco_latest_checksums.txt
  sha256sum -c voco_latest_checksums.txt
  sudo apt install ./voco_latest_amd64.deb
)
```

`sha256sum -c voco_latest_checksums.txt` must print `voco_latest_amd64.deb: OK`.

### Fedora

The commands need `curl`, and `gpg` and `gpgv` from `gnupg2`:

```bash
sudo dnf install curl gnupg2
```

```bash
(
  set -e
  mkdir -p ~/Downloads/voco-install
  cd ~/Downloads/voco-install
  curl -fLO https://github.com/sergiopesch/voco/releases/latest/download/voco_latest_x86_64.rpm
  curl -fLO https://github.com/sergiopesch/voco/releases/latest/download/voco_latest_rpm_checksums.txt
  curl -fLO https://github.com/sergiopesch/voco/releases/latest/download/voco_latest_rpm_checksums.txt.asc
  curl -fLo KEYS https://raw.githubusercontent.com/sergiopesch/voco/voco.2026.0.82/KEYS
  fingerprints="$(gpg --show-keys --with-colons KEYS | awk -F: '$1 == "fpr" { print $10 }')"
  test "$fingerprints" = B33C7C6AAEC8C20433A7A837540796453D8E3865
  gpg --dearmor < KEYS > voco-release-keyring.gpg
  gpgv --keyring ./voco-release-keyring.gpg voco_latest_rpm_checksums.txt.asc voco_latest_rpm_checksums.txt
  sha256sum -c voco_latest_rpm_checksums.txt
  sudo dnf install ./voco_latest_x86_64.rpm
)
```

`sha256sum -c voco_latest_rpm_checksums.txt` must print
`voco_latest_x86_64.rpm: OK`. The RPM carries no OpenPGP signature of its own,
so DNF warns that it skipped OpenPGP checks for it. The signed checksum list you
just checked is what proves the file.

### Verify with the repository script

In a clone of this repository, `scripts/verify-release.sh` checks every file a
checksum list names, then the list's signature against [KEYS](../KEYS). It
accepts any key in the KEYS file you give it, so check the fingerprint yourself.

```bash
bash scripts/verify-release.sh --keys KEYS ~/Downloads/voco-install/voco_latest_checksums.txt
```

The files must sit beside the list. `voco_latest_checksums.txt` names only the
Debian package, `voco_latest_rpm_checksums.txt` only the RPM, and
`voco_checksums.txt` every release file.

## First launch

VOCO first asks which English you write, then runs a short voice test that uses
your default microphone, then offers to check your name. The test and the check
only show your words in the VOCO window.

1. Choose **British English** or **American English**, then **Continue**.
   British is preselected.
2. Choose **Start test** and say a sentence. Your words appear as you speak, in
   your spelling.
3. Choose **Finish test**, then **Continue**.
4. VOCO shows the name on your account. Change it if you like, choose
   **Say it** and say your name. If VOCO heard it wrong, choose **Teach VOCO**.
   Add any other word VOCO should know, then choose **Continue**, or
   **Skip for now**. See [Say it](everyday-use.md#say-it).
5. Choose **Done**. If the button says **Check desktop setup**, fix what VOCO
   shows, then choose it again. If the step says `Super+X` doesn't reach VOCO
   yet, or also reaches the app you are dictating into, do what it says before
   you dictate. After a fresh install on GNOME, that's signing out and back in
   to load the panel: until then the shortcut does nothing. In an X11 session
   the step can say that your desktop or another program may already use it:
   choose another one in Settings then.

To dictate, click where you want the text, press `Super+X` and speak. Press
`Super+X` again to finish. See [Everyday use](everyday-use.md).

From then on, the packages and the snap start VOCO when you sign in, without
opening a window. To turn that off, see
[Start when you sign in](everyday-use.md#start-when-you-sign-in).

## Desktop input

VOCO types by pasting. It puts each phrase on the clipboard and presses
Shift+Insert in the app that has keyboard focus. Helper programs set the
clipboard. VOCO presses the keys itself: on X11 through the X server's XTEST
extension, on Wayland through its own virtual keyboard, or on GNOME through
the [GNOME panel](#gnome-panel) while it's on. On Hyprland and Sway the
compositor sends the keys for VOCO:

| Session | Keys | Clipboard | Setup |
| --- | --- | --- | --- |
| X11 | VOCO, through the X server's XTEST extension | `xclip` | None; the package depends on `xclip` |
| Wayland | VOCO's virtual keyboard, the GNOME panel, or on Hyprland and Sway the compositor | VOCO and `wl-copy`, or `xclip` on GNOME and Cinnamon | [Access to `/dev/uinput`](#wayland-paste-keys), from the package's udev rule |

To check, run `voco --check-desktop-input`. It doesn't record, copy or type
anything.

### Wayland paste keys

On Wayland, VOCO sends the paste keys through a virtual keyboard it creates on
`/dev/uinput`, the kernel's interface for virtual input devices. No daemon,
service or group is involved. The package installs a udev rule that gives the
user of the active local session access to `/dev/uinput`, and applies it as it
installs, so your session usually has access straight away. On GNOME the panel
presses the keys from inside GNOME Shell while it's on, and VOCO's keyboard
takes over whenever it isn't, so VOCO needs this access either way. On
Hyprland and Sway the compositor sends the keys, so a modifier you still hold
can't join them; VOCO keeps its own keyboard for when the compositor's route
can't be used, so it needs the access there too.

If `voco --check-desktop-input` says VOCO can't open `/dev/uinput`, sign out and
back in once, then check again. [Access to /dev/uinput](platform/README.md#access-to-devuinput)
explains the rule, how to check it and how to use a different policy.

## GNOME panel

On GNOME 46, 48, 50 and 51, VOCO includes an optional top-bar panel with live
microphone bars, a menu and a Stop control. On Wayland it also keeps your
`Super+X`, `Alt+D` or `Alt+Shift+D` shortcut from reaching the app you are
typing in, and presses VOCO's paste keys. The
guided installer turns it on. Otherwise, run `voco --setup-panel` or choose
**Enable live panel** on VOCO's Help page. Save your work, then sign out and
back in to load the panel. To check it without changing anything, run
`voco --check-panel`.

Panel setup adds only VOCO to GNOME's enabled extensions, and takes only VOCO
off GNOME's list of extensions that are turned off, where the Extensions app
and `gnome-extensions disable` put it. It doesn't change
other extensions or settings an administrator controls. Other GNOME versions
and other desktops use the system tray. On GNOME the tray needs an AppIndicator
extension. Ubuntu includes one, so without the panel VOCO shows a tray icon
there. Debian 13 and Fedora 44 don't turn one on, so there the panel is VOCO's
only icon in the top bar unless you add such an extension. See the
[panel guide](../integrations/gnome/README.md).

## Wayland compositor shortcuts

The compositor is the part of a Wayland desktop that draws windows and handles
shortcuts. Without the [GNOME panel](#gnome-panel), VOCO can't reserve a
global shortcut on Wayland. Instead, bind a key to `voco --toggle` in your
desktop settings. The command asks the running VOCO to start or stop dictation.
It never opens VOCO, so keep VOCO running. The panel handles only `Super+X`,
`Alt+D` and `Alt+Shift+D`, so with the panel bind any other key the same way.

Pick an unused key such as F8. VOCO briefly holds Shift while it pastes, so the
binding must also work with Shift held. Either let it ignore modifiers or add a
second binding for Shift+F8.

| Desktop | Binding |
| --- | --- |
| GNOME | Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts. Add `voco --toggle` for F8, and a second entry for Shift+F8. |
| KDE Plasma | System Settings → Keyboard → Shortcuts. Add the command `voco --toggle`, then assign F8 and Shift+F8. |
| Cinnamon | System Settings → Keyboard → Shortcuts → Custom Shortcuts. Add the command `voco --toggle`, then give it both F8 and Shift+F8. |
| Sway (`~/.config/sway/config`) | `bindsym F8 exec voco --toggle` and `bindsym Shift+F8 exec voco --toggle`. Sway can't ignore modifiers, so it needs both lines. |
| Hyprland (`hyprland.lua`) | `hl.bind("F8", hl.dsp.exec_cmd("voco --toggle"), { ignore_mods = true })` |
| Hyprland (`hyprland.conf`, which a first start writes) | `bind = , F8, exec, voco --toggle` and `bind = SHIFT, F8, exec, voco --toggle` |

Sway and Hyprland have no keyboard settings, so there setup's last screen,
VOCO's notice and Settings give these lines, never a shortcut of VOCO's, and
the installer ends by saying to bind a key.

Sway and Hyprland run no startup apps unless a session manager such as uwsm
runs them, so otherwise VOCO doesn't start at sign-in there by itself: setup's
last screen gives the
[line to add to their configuration](everyday-use.md#start-when-you-sign-in).
For VOCO's tray menu, use a bar that shows tray menus, such as waybar; Sway's
own bar shows VOCO's icon and its meter while you dictate, but no menu. For its
notifications, run a notification service, such as mako or dunst; without one,
[VOCO's window says what you missed](troubleshooting.md#voco-shows-no-notifications).

Holding the key down toggles once, like a tap: your desktop runs the command
again for each repeat, and VOCO ignores those. If you slowed your keyboard's
repeat to fewer than ten a second, or set it to start after 2 seconds or more,
tap the key instead: VOCO can take those repeats for new presses.

A key bound with Super or Alt works too. On Hyprland and Sway the compositor
sends VOCO's paste keys, which a modifier you still hold can't change. On other
compositors, where VOCO can't see your keyboard, let go of the modifier
promptly when you press the key to stop: VOCO waits 0.4 seconds after the press
before it types the last words, and a modifier still down after that turns
VOCO's paste into another shortcut, so those words aren't typed. A key without
a modifier, such as F8, has no such limit. Test start and stop in the app you
plan to use.

VOCO can't see which key your desktop assigned. Where that key is the only
shortcut that reaches VOCO, VOCO names no keys and says to press the key you
bind to `voco --toggle`; elsewhere it keeps showing its built-in shortcut.

## Chromium extension

VOCO Exact Field is an optional extension for Google Chrome and Chromium. In a
tab where you turn it on, `Alt+Shift+V` dictates straight into one plain text
field instead of pasting. The package installs the extension at
`/usr/share/voco/chromium` and registers its native messaging host, the small
program that connects the browser to VOCO.

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Choose **Load unpacked** and select `/usr/share/voco/chromium`.
3. Click the extension's toolbar button in each tab where you want it.

After each upgrade of VOCO, choose **Reload** on the extension's card at
`chrome://extensions`, then click its toolbar button again in your tabs. Until
then the browser keeps running part of the earlier extension, even after it
restarts. A page where the extension of VOCO 2026.0.82 or earlier was on must
be loaded again before that click. Otherwise the button shows **ON**, but
`Alt+Shift+V` does nothing there.

See [Browser fields](everyday-use.md#browser-fields) and the
[extension guide](../integrations/chromium/README.md).

## IBus input source

IBus is the input method framework that GNOME and many other desktops use. The
optional **VOCO Dictation** input source reserves your shortcut in text fields
while it is selected, so the key press doesn't also reach the app. It never
types; VOCO still pastes as usual. It ignores password, PIN and terminal fields.
In an X11 session you don't need it: VOCO's shortcut never reaches the app there.

On Ubuntu 24.04 with GNOME on Wayland, use the [GNOME panel](#gnome-panel)
instead of this source: it keeps `Super+X` from your app as well. With this
source, GNOME opens the Activities overview as you let go of Super, and the text
field loses the keyboard. `Alt+D` opens no overview, but with it
[words go missing in some apps](troubleshooting.md#words-go-missing-in-firefox-thunderbird-libreoffice-or-vs-code).

To use it, add **VOCO Dictation** as an input source in your desktop's keyboard
settings and select it. VOCO never switches input sources for you. After an
upgrade, sign out and back in, or restart IBus, to load the new version.

## Upgrade

When VOCO finds a newer release, open **Settings**, go to **Updates** and
choose **Install update**. VOCO downloads the release's package for your
system, with its signed checksums, from GitHub, and checks the signature with
its release key and the package's SHA-256. Your system then asks for an
administrator's password, and APT or DNF installs the package. VOCO restarts on
the new release once no dictation is running. If you quit VOCO after giving the
password, the installation still finishes. If anything fails, nothing is
installed and VOCO says why. Install update isn't available in the snap, which
the [Snap Store](#snap-store) updates, or in a source build.

To upgrade by hand instead:

1. Finish any dictation, and copy anything you need from
   [Review](everyday-use.md#review).
2. Quit VOCO. Choose **Quit VOCO** in the tray or panel menu. If your panel
   has no **Quit VOCO**, or there's no tray icon, run `pkill -x voco`.
3. Run the installer for the new release, or repeat the manual install.

A VOCO that stays open meanwhile keeps running the release it was opened with.
The installer then says so instead of opening VOCO: quit it, and open VOCO again.

Your settings are kept. An earlier release that you
[go back to](#install-a-specific-release) removes the settings it doesn't know,
such as My words in 2026.0.61, and upgrading again brings them back, unless you
reset the settings in between. If you use the
[Chromium extension](#chromium-extension), reload it as described there.

GNOME loads VOCO's panel when you sign in, so after an upgrade that brought a
new one it keeps the earlier panel until the next time. The installer says so,
and where it didn't run, VOCO does once, with **VOCO's panel was updated**. Save
your work, then sign out and back in.

## Remove

Quit VOCO, then remove the package. On Ubuntu and Debian:

```bash
sudo apt remove voco
```

On Fedora:

```bash
sudo dnf remove voco
```

This also removes the package's `/dev/uinput` rule, but the access the rule
gave lasts until you restart the computer.

For the snap, run `sudo snap remove voco`, and remove the VOCO panel in the
Extensions app if you added it from extensions.gnome.org. On GNOME, also delete
the **VOCO** entry in **Settings** → **Keyboard** → **View and Customize
Shortcuts** → **Custom Shortcuts**, which the snap can't take with it. snapd
keeps a snapshot of the snap's data, including My words and any text saved for
Review, for about 31 days. To remove the data at once, run
`sudo snap remove --purge voco` instead.

On GNOME, also turn off the VOCO panel in the Extensions app, or run
`gnome-extensions disable voco-panel@sergiopesch.com`. Remove the
**VOCO Dictation** input source and the Chromium extension if you added them.

Removing the package keeps your settings and any text saved for Review. See
[What VOCO keeps](everyday-use.md#what-voco-keeps) for the folders to delete if
you want them gone.

It also keeps the entry that starts VOCO when you sign in,
`~/.config/autostart/voco-login.desktop`. Your desktop skips it once the package
is gone; delete it with `rm ~/.config/autostart/voco-login.desktop`. If you
move to the snap, do delete it: an entry with the line `Exec=voco`, as an
earlier VOCO wrote it, starts the snap at every sign-in, even with the snap's
own **Start VOCO when you sign in** off. Removing the snap deletes the snap's
own entry with the rest of `~/snap/voco`.

## Installer output

In a terminal that shows 24-bit colour, as GNOME's terminals do, and at least
64 columns by 23 rows, the installer opens with VOCO's microphone and name on a
graphite card and shows its progress beneath it. Terminals that show images
through the kitty graphics protocol, such as Ghostty, kitty and WezTerm, show
the microphone as a picture; others draw it in block symbols. Other colour
terminals at least 64 × 12 get a compact progress view. The installer prints
plain lines instead when its output isn't a terminal, `NO_COLOR` is set or
`TERM` is `dumb`. GNOME's reduced-animation setting keeps either view still.
Behind either view APT's own messages are in English; plain lines keep them in
your language. On Fedora the view steps aside while DNF installs, and DNF shows
its own output.
You can also choose:

```bash
VOCO_INSTALL_PLAIN=1 bash voco-install      # plain lines without colour
VOCO_INSTALL_NO_MOTION=1 bash voco-install  # progress view without animation
VOCO_INSTALL_ART=quadrant bash voco-install # the microphone in the plainest block symbols
```

To choose how the card shows the microphone, the installer briefly asks the
terminal what it can draw. [Branding](branding.md#installer) describes the
choices.

## Build from source

Install Node.js 24 and Rust first. [CONTRIBUTING.md](../CONTRIBUTING.md)
describes the development setup. The common checks are:

```bash
npm ci
npm run check
npm test
npm run build
```

Git doesn't contain the speech model or the native speech libraries. Before you
build a complete package, provision them as described in
[Runtime provisioning](linux-packaging.md#runtime-provisioning). Then
`./scripts/setup.sh --install` builds, checks and installs the Debian package
with APT. Both packages are built on an APT system;
[Linux packaging](linux-packaging.md) covers the RPM.
