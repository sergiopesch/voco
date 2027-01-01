# Troubleshooting

Start with the quick checks, then find your symptom below. If nothing here
helps, [report a bug](#report-a-bug).

## Quick checks

Run these in a terminal in your desktop session:

```bash
voco --version
echo "$XDG_SESSION_TYPE"
voco --check-desktop-input
voco --check-panel
```

They show the installed version, whether your session is `x11` or `wayland`,
whether VOCO can paste or what is missing, and what the GNOME panel needs. The
two checks send no keys, leave the clipboard alone and change no settings.
With the `.deb` or RPM on Wayland, `getfacl /dev/uinput` shows whether your
login may use `/dev/uinput`, which VOCO needs to press the paste keys; see
[Access to /dev/uinput](platform/README.md#access-to-devuinput). The snap
doesn't use `/dev/uinput`: on GNOME on Wayland it types through GNOME's Remote
Desktop permission, or through the VOCO panel if you added it. Only the running
VOCO can tell whether the panel is connected, so open VOCO before you run the
checks.

In VOCO, open **Settings** and choose **Help**. The sections
**My microphone is not working**, **My shortcut is not working** and
**My words are not appearing** describe what VOCO sees. **Technical details**
lists runtime checks for your session, the optional IBus shortcut, paste keys
and the clipboard. After you fix something, choose **Refresh runtime checks**.

### Debug log

VOCO writes its log to the terminal it starts from. For more detail, quit VOCO
and start it with debug logging. The log includes file, device and socket paths
from your computer, so read it before you share it.

```bash
RUST_LOG=debug voco
```

### Core dumps

If VOCO crashes, `coredumpctl` lists nothing and Ubuntu offers no report: a
[core dump would hold what you dictated](security/README.md#what-voco-keeps), so
VOCO writes none. To find the cause of a crash that repeats, quit VOCO and start
it with core dumps turned on:

```bash
VOCO_DEV_CORE_DUMPS=1 voco
```

Dictate made-up sentences only. The dump holds everything VOCO had in memory,
words and audio included, so never attach it to a report, and delete it when
you're done. While the system writes it, for up to a minute, the microphone can
stay open and VOCO can't start again.

## The installer stops

The installer prints the reason. When it keeps a log, it prints the path after
`Details:` or `Installation details:`. The log is in `/tmp`, or in `TMPDIR` if
you set it, and only your account can read it.

| Message | What to do |
| --- | --- |
| `VOCO installs with APT on Ubuntu and Debian, or with DNF on Fedora. Neither was found.` | Run the installer on one of the [supported systems](platform/README.md#supported-systems). |
| `The installer needs …, which this system lacks. …` | Run the command it names, then run the installer again. Without `sudo`, as on a Debian system installed with a root password, that is one command as root (`su -`) for the package and one that lets your account use `sudo`. Then sign out and back in first. |
| `VOCO needs glibc 2.39 or later, …` | The system is older than the [supported systems](platform/README.md#supported-systems). Install VOCO on one of them. |
| `VOCO's speech recognition needs a processor with AVX2, FMA and F16C; …` | VOCO can't run on this processor. In a virtual machine, pass the host CPU through, for example with QEMU's `-cpu host`, then run the installer again. |
| `Your account isn't allowed to use sudo, and VOCO needs it to install. …` | As root (`su -`), run the `usermod` command the installer names. Sign out and back in, then run the installer again. |
| `VOCO is installed as a snap, and only one VOCO can run. …` | Nothing was downloaded. To move from the snap to the package, run `sudo snap remove voco`, then run the installer again; VOCO starts with setup. To keep the snap, leave it: the Snap Store updates it. |
| `GitHub hasn't answered yet. …` | Nothing of the download has come for 20 seconds. Check that you're online, and that a VPN or firewall lets you reach github.com. The installer goes on trying, and gives up by itself after a few minutes. |
| `The download stopped.` | Check your connection and run the installer again. If the release file is unavailable, check that the release exists. |
| `It couldn't be saved in /tmp, which needs about 700 MB free.` | The disk is full, or `/tmp` is kept in memory and too small. Make room there, or save the download in another folder: `TMPDIR=/var/tmp bash voco-install`. |
| A key, signature, signer or checksum error | Nothing was installed. Run the installer again. If the check fails again, don't install the file another way, and report it as described in [SECURITY.md](../SECURITY.md). |
| `Installation failed:` | APT or DNF couldn't install the package. Fix the error it shows, then run the installer again. After `Could not get lock` or `Unable to acquire the dpkg frontend lock`, another program is still installing software: let the one the installer or APT named finish first. After `can't create transaction lock` on Fedora, wait for an update in another terminal or in Software. |
| `VOCO is installed, but APT also reported the error above.` | VOCO itself is complete, and the installer carries on. Usually another package was left unfinished before, and APT tried to finish it too. Run `sudo dpkg --configure -a`. If that names a missing dependency, run `sudo apt --fix-broken install`. |
| `Packages were downgraded and -y was used without --allow-downgrades.` | The installers of 2026.0.82 and earlier can't replace a newer VOCO. Run `sudo apt remove voco`, which keeps your settings, then run the installer again. |

On Ubuntu 26.04, the installer of 2026.0.62 or earlier can stop at **Package
setup** and stay there. Ubuntu 26.04's `sudo`, sudo-rs, stops APT when APT reads
the terminal behind the installer's progress display. In another terminal, run
`sudo pkill -CONT apt-get`, and the installer carries on. Later installers keep
APT off the terminal under sudo-rs, so it can't stop there. If APT fails, they
run it again on the terminal, where it can ask, unless it failed because another
program was still installing software.

Exit status 2 means VOCO is installed but can't paste yet. The installer names
the problem. The most common ones are:

| Message | What to do |
| --- | --- |
| `VOCO can't open /dev/uinput, so it can't send the paste keys. …` | Sign out and back in once, then run `voco --check-desktop-input`. If it still fails, follow [Access to /dev/uinput](platform/README.md#access-to-devuinput). |
| `Pasting on … requires: …` | Install the package that provides the named program, such as `wl-clipboard` for `wl-copy`. |
| `Your keyboard layout gives VOCO's paste keys another job, so VOCO can't paste. …` | On X11, and on Cinnamon under Wayland, neither Shift key makes Shift+Insert in your layout. Choose another layout or layout option in the desktop's keyboard settings. |
| `With Caps Lock or Num Lock on, your keyboard layout gives VOCO's paste keys another job, so VOCO can't paste. …` | The same, but only while that lock is on, as with the option that makes Shift cancel Caps Lock. Turn the lock off. |
| `With Slow Keys on, your desktop ignores key presses as short as VOCO's, so VOCO can't paste. …` | Slow Keys ignores a key until it has been held for a moment, and VOCO's keys are shorter than that. Turn it off in the desktop's accessibility settings, on GNOME under **Accessibility**, then **Typing**. |
| `Your desktop's Bounce Keys ignores a key for more than a second after it comes up, so VOCO can't paste. …` | VOCO waits out the delay of Bounce Keys before each paste, up to 1 second. Shorten it in the desktop's accessibility settings. |
| `Your desktop's Bounce Keys ignores Insert for so long after it comes up that VOCO can't paste beside your screen reader. …` | Beside Orca on GNOME 48 or later VOCO presses Insert twice, and the second press must come before a held key repeats. Shorten the delay of Bounce Keys, or set a longer repeat delay. |
| `With key repeat off, KDE Plasma gives every Insert to your screen reader, so VOCO can't paste. …` | An app beside Orca gets Insert only when it is pressed again within the key repeat delay, and Plasma has none with key repeat off. Turn it on in **System Settings**, under **Keyboard**. |

When `voco --check-desktop-input` passes, run `voco --setup-panel` on GNOME 46,
48, 50 or 51, then open VOCO. See [Wayland paste keys](install.md#wayland-paste-keys).

## DNF says it skipped OpenPGP checks

On Fedora, DNF warns that it skipped OpenPGP checks when it installs VOCO. This
is expected: the RPM carries no OpenPGP signature of its own. The guided
installer checked the release's signed checksum list, and the package against
it, before DNF started. After a manual install, the checks in
[Manual install](install.md#fedora) do the same.

## Dictation won't start

| What you see | What to do |
| --- | --- |
| **Desktop setup needed**, or a **Dictation setup incomplete** notification | VOCO doesn't record when it can't paste. Run `voco --check-desktop-input` and fix what it names. |
| **VOCO can't find a desktop session.** | VOCO was started somewhere it can't see your desktop, such as a text console, an SSH session or a script with no desktop variables set, and it closed again. Open VOCO from your desktop. If you start a Wayland desktop such as Sway from a text console, check that `WAYLAND_DISPLAY` is set in the environment VOCO starts from. |
| **Dictation had already stopped** | VOCO ended your dictation by itself just before you pressed the shortcut, so it took the press as your stop. Press the shortcut again to start. |
| **VOCO hidden** | A VOCO window was open. Click where you want the text, then press the shortcut again. |
| **Unsaved shortcut** | VOCO's Settings are open with a shortcut you changed and didn't save, perhaps behind another window. Save or discard it there, then press the shortcut again. |
| **Processor not supported**, with `VOCO's speech recognition needs a processor with AVX2, FMA and F16C; this one lacks …` | VOCO can't recognize speech on this processor, so it doesn't record. The message names the missing features. In a virtual machine, pass the host CPU through, for example with QEMU's `-cpu host`, then open VOCO again. On a computer without them, VOCO can't run. |
| **Dictation could not start** or **Microphone could not start** | Read the reason in the notification. For microphone reasons, see [Microphone problems](#microphone-problems). |
| **Microphone access is blocked** | Allow microphone access in your desktop's privacy settings, then choose **Retry microphone access** on the **Settings** page. |
| **Choose a microphone in Microphone settings.** | Choose a microphone on the **Settings** page. |
| **Streaming dictation is disabled in the desktop environment.** | VOCO started with `VOCO_DESKTOP_STREAM=0`. Quit VOCO and start it without that variable. |
| **VOCO stopped working**: its window keeps closing | VOCO's window crashed again after VOCO had loaded it three times in five minutes, so VOCO stopped loading it, and its tray icon or GNOME panel reads **Quit and reopen VOCO**. Quit VOCO from its menu, or run `pkill -x voco` if there's no tray icon or panel, then open it again. If the notice names Review, choose [Review](everyday-use.md#review) then to copy what VOCO heard. If it happens again, [report a bug](#report-a-bug) with the [debug log](#debug-log). |

## The tray says Speech model needs attention

VOCO couldn't load its speech model when it started, or for your last
dictation. Start a dictation: VOCO loads the model again, and the message goes
once that works. If it stays:

- Close programs you don't need. The model takes about 1 GB of memory, and
  Linux ends programs when memory runs out.
- Install VOCO again. It refuses to run a model file that is damaged.
- If neither helps, [report a bug](#report-a-bug) with the
  [debug log](#debug-log).

## The shortcut does nothing

1. Check that VOCO is running. Its tray icon or GNOME panel shows when it is;
   where your desktop shows neither, open VOCO from your app menu.
   If VOCO didn't start when you signed in, check
   [Start when you sign in](everyday-use.md#start-when-you-sign-in).
2. Open **Help**, then **My shortcut is not working**. It says how the shortcut
   reaches VOCO and whether that works. In an X11 session your desktop or
   another program may already use it, and VOCO notifies **Your shortcut can't
   reach VOCO yet**: choose **Change shortcut** on the **Shortcut** page, or turn
   it off in the other program. VOCO then takes the shortcut within a second or
   two.
3. Run `voco --toggle` in a terminal. Where VOCO shows a tray icon with a menu,
   you can choose **Start dictation** there instead; the GNOME panel's menu has
   no such item. If dictation starts, the problem is the shortcut.
4. On Wayland outside GNOME 46, 48, 50 and 51, bind a key to `voco --toggle`, as
   described in [Wayland compositor shortcuts](install.md#wayland-compositor-shortcuts).
   VOCO can't tell the command you typed in step 3 from a key that runs it, so
   from then on Help says the command has reached VOCO, whether you have bound
   a key or not.

If `voco --toggle` prints `Could not reach VOCO's private control socket`, VOCO
isn't running in this desktop session. Open VOCO, then try again. To record key
events for a bug report, see [Shortcut traces](#shortcut-traces).

While the screen is locked the shortcut starts nothing, and with the `.deb`
and RPM that includes a screen locker left running, such as swaylock or
i3lock: VOCO takes the screen for locked for as long as that program runs. A
VOCO started outside the desktop it types in, as over SSH, follows the lock of
the login it finds its window in, or of each login that could be the one, and
names them when you run `voco` in a terminal. When you press the shortcut and
one of those is locked, it shows **Dictation could not start** with **One of
your desktops on this computer is locked or not in front**: unlock that desktop
or sign out of it. If you started VOCO over SSH, you can also quit it and open it
from the desktop you are using. In a VNC desktop, the locked one can be yours at
the computer: see [Known limits](platform/README.md#known-limits). The voice
test, **Say it** and **Test microphone** open no microphone there either, and say
the same in VOCO's window.

## Dictation stopped by itself

VOCO shows **Dictation stopped** and **VOCO listens for at most 10 minutes at a
time.** when a dictation reaches its time limit. Every word up to then is typed
as after a normal stop. Press your shortcut to start again.

It shows **Dictation stopped** and **VOCO stopped listening when the screen
locked.** when the screen locks, when you switch to another user or to a text
console, and, with the `.deb` or RPM, when a tool such as swayidle or
`loginctl lock-session` asks your session to lock. The words it hadn't typed are on the clipboard. Unlock, or
come back to your session, and start again.

Where VOCO can't tell which of your desktops it is on, any of them that locks
stops it, and it says **VOCO stopped listening because one of your desktops on
this computer was locked or no longer in front**. The shortcut then says what to
do, as in [The shortcut does nothing](#the-shortcut-does-nothing).

The snap also stops a dictation when you turn its session permission off, and
says **VOCO stopped listening because the snap can no longer see whether the
screen is locked**. Turn the permission on again, as in
[The VOCO snap](#the-voco-snap), then start again.

If VOCO keeps listening behind a lock screen instead, it can't see that
locker. [Known limits](platform/README.md#known-limits) lists the lockers it
sees and gives a lock script for any other.

## VOCO is gone

When memory runs out, Linux ends programs. VOCO's speech recognition holds about
1 GB, so it is often the one. With the `.deb` and RPM, VOCO stays: a dictation
that was running ends with **Dictation interrupted**, and the next one loads the
speech model again, which takes a few seconds. If all of VOCO is gone, close
programs you don't need, then open VOCO again.

All of VOCO goes when `systemd-oomd` ends it, which many systems run to act before
memory is quite gone, when you started VOCO from a terminal, and in the snap,
which can't change what systemd does with it.

## The shortcut also reaches your app, or does nothing

On Wayland without the GNOME panel, the `.deb` and RPM watch for `Super+X`,
`Alt+D` and `Alt+Shift+D` but can't stop your app from receiving them. Few apps
act on `Super+X`. On `Alt+D`, browsers jump to the address bar, so your words
land there, and terminals delete a word. VOCO warns once per launch with
**Your shortcut also reached the app**. If VOCO can't read any keyboard either, the shortcut does nothing, and shortly after VOCO starts
it says **Your shortcut can't reach VOCO yet**. The first time, setup's last
screen says it instead. If the GNOME panel stops later, VOCO says **Your shortcut
no longer reaches VOCO**, or during a dictation **VOCO is still listening**, with
how to stop it. The snap can't read keyboards,
so on Wayland its shortcut works only once GNOME holds it. Fix either one of
these ways:

- On GNOME 46, 48, 50 or 51 with the `.deb` or RPM, choose **Enable live panel**
  on the **Help** page, or run `voco --setup-panel`. Then sign out and back in.
- With the snap on GNOME, choose **Add** and your shortcut, such as
  **Add Super+X**, on the **Shortcut** page. VOCO adds it to GNOME's keyboard
  shortcuts at once. If it says another shortcut already uses the keys, choose
  **Change shortcut** and press other keys.
- Elsewhere, bind a shortcut to `voco --toggle` in your desktop's keyboard
  settings. Once it has toggled VOCO, VOCO stops saying its shortcut can't
  reach it. Where your app also receives VOCO's own shortcut, first choose one
  in VOCO other than `Super+X`, `Alt+D` and `Alt+Shift+D`, and bind that one.
- With the `.deb` or RPM, add the
  [VOCO Dictation input source](install.md#ibus-input-source). It keeps the
  shortcut from supported text fields.

Where VOCO watches the keys itself, it goes by their places on a QWERTY
keyboard. If your layout has the shortcut's letter elsewhere, as Dvorak has X
and D, the shortcut does nothing, and the key in the letter's QWERTY place starts
dictation. If the right Alt key is AltGr in your layout, AltGr+D starts dictation
too when the shortcut is `Alt+D`. Use the GNOME panel, or choose a shortcut in
VOCO other than those three and bind it to `voco --toggle`.

On Ubuntu 24.04 under Wayland, with a layout that has no Latin letters, such as
Russian or Greek, `Super+X` can type its letter into the field you're in and
start nothing. GNOME 46 does that to every Super shortcut with a letter. The
[VOCO panel](install.md#gnome-panel) keeps `Super+X` working there. With the
snap, GNOME's own keyboard shortcuts usually hold the keys, even if you added the
panel: choose a shortcut with Ctrl, such as `Ctrl+Super+X`, on VOCO's **Shortcut**
page. `Alt+D` starts VOCO there too, but with it
[words go missing in some apps](#words-go-missing-in-firefox-thunderbird-libreoffice-or-vs-code).

## Super+L doesn't lock the screen while VOCO types

VOCO presses Shift for a moment with each phrase. On GNOME with the VOCO panel,
unless the Orca screen reader runs, and in an X11 session no key of yours falls
into that moment. After an update, sign
out and back in once, since GNOME keeps the panel it loaded until then.

Elsewhere on Wayland, Super+L pressed just as words arrive can turn into
Super+Shift+L, which does nothing: the screen stays open and VOCO keeps listening.
Press it again, and check that the screen locked before you walk away.

## Words don't appear

- Click in the field before you start. VOCO pastes into the window that has
  keyboard focus.
- Run `voco --check-desktop-input` and fix what it names.
- Let go of the shortcut and other modifier keys, such as Alt, Ctrl and Super,
  while VOCO types. VOCO waits up to 1.5 seconds for them before it pastes; if
  they are still down, it holds those words back and types them with your next
  words or when you stop.
- If the last words go missing when you stop with a key you bound to
  `voco --toggle` together with Super or Alt, you held the modifier longer
  than the 0.4 seconds VOCO waits on desktops where it can't see the keyboard:
  GNOME without the VOCO panel, KDE Plasma before 6.3, and compositors other
  than Hyprland and Sway. Let go sooner, or bind a key without a modifier, such
  as F8.
- With the Orca screen reader on, use the `.deb` or the RPM, not the snap. VOCO
  hears what Orca says through speakers and may type it, so use headphones. If
  nothing is typed on KDE Plasma, turn key repeat on in **System Settings**,
  under **Keyboard**.
- On Hyprland, a key you press right after VOCO types, while still holding
  Ctrl, Alt or Super from before, reaches the app without that modifier:
  Hyprland sends VOCO's paste keys itself and then tells the app no modifier is
  down. Press the modifier again.
- On Hyprland, if no words arrive in a terminal you opened right after closing
  another window, move the pointer over it or click it. Until then Hyprland may
  not give the terminal the text that Shift+Insert pastes there, and your own
  Shift+Insert does nothing either.
- With the `.deb` or RPM on Wayland, if VOCO reports that it can't open
  `/dev/uinput`, sign out and back in once, then check again. The snap types on
  Wayland only on GNOME, through GNOME's permission to type or the VOCO panel;
  see [The VOCO snap](#the-voco-snap).
- If VOCO shows **VOCO is waiting to type**, no app has taken your last words. If
  the app hangs, wait: they appear once it responds. If they don't, or you weren't
  in a text field, click in one and press Shift+Insert or Ctrl+V; VOCO then types
  the rest. If it says that GNOME has the keyboard, close the open menu, dialog or
  overview, or press your shortcut to stop: VOCO then copies the words. If it says
  that an open menu has it, do the same with that menu. If it says that no app has
  the keyboard, click in your text field.
  See [If a paste fails](everyday-use.md#if-a-paste-fails).
- If VOCO types into some apps, such as Firefox or LibreOffice, but never into
  others, such as KWrite, Konsole, or some chat apps and browsers, see
  whether Insert is the Compose key in your keyboard settings. Those apps then
  ignore the paste. Choose another Compose key.
- If GVim writes `<S-Insert>` in place of your words, as on Fedora, it has no
  paste on Shift+Insert. Add `map! <S-Insert> <C-R>+` to your `~/.gvimrc`. Vim in a
  terminal needs nothing.
- Apps that remap Shift+Insert, remote desktops and virtual machines may ignore
  the paste. VOCO can't always tell when they do.

When a paste fails, VOCO shows **VOCO stopped typing** and keeps listening. At
Stop, it copies the words it didn't type to the clipboard. See
[If a paste fails](everyday-use.md#if-a-paste-fails).

## VOCO shows no notifications

Sway, Hyprland and i3 show VOCO's notifications only while a notification
service such as mako or dunst runs. Install one and start it when you sign in.
Without one, open VOCO from your app menu, or run `voco` in a terminal: it says
there what you missed, such as whether the rest of your words are on the
clipboard or in [Review](everyday-use.md#review), why VOCO stopped by itself or
didn't start again, or that an update is available. What VOCO says while you
dictate, such as that it waits to type, needs a notification service.

## Words go missing in Firefox, Thunderbird, LibreOffice or VS Code

If your shortcut is `Alt+D` or `Alt+Shift+D`, these apps may open their menu
bar when you press it, and the menu takes the words VOCO pastes, so nothing
appears. GNOME keeps the shortcut's letter from your app, so the app sees Alt
pressed and released on its own, which is how you open their menus from the
keyboard. Press Esc to close the menu, then set `Super+X` on the **Shortcut**
page of VOCO's Settings, or choose **Change shortcut** → **Super+X** in the
tray menu. `Super+X` is the default for new setups, but VOCO keeps a shortcut
you saved. See [Shortcut](everyday-use.md#shortcut).

On Ubuntu 24.04 with GNOME on Wayland, `Super+X` has other faults with the
[VOCO Dictation input source](install.md#ibus-input-source) and, without the VOCO
panel, in a
[layout without Latin letters](#the-shortcut-also-reaches-your-app-or-does-nothing).
The links say what to use instead.

## A word on My words comes out wrong

- Choose **Say it** beside the word on the **My words** page. If VOCO heard
  something else, choose **Teach VOCO**, and it writes your word whenever it
  hears that version. See [Say it](everyday-use.md#say-it).
- Check the entry on the **My words** page: VOCO writes it exactly as listed, so
  a typo there appears in your text.
- An ordinary word typed with a capital, such as "Router", gets that capital
  everywhere. Type it in lower case.
- A word that sounds exactly like another, such as Stephen and Steven, can still
  come out as the other. The list makes VOCO lean toward your words, and a
  taught version covers what VOCO heard; neither can guarantee them.
- An entry made of everyday words run together, such as OneNote, LinkedIn or
  WeWork, is also written when you say those words: "linked in the appendix"
  becomes "LinkedIn the appendix". Remove the entry if you say them more than the
  name.
- VOCO leaves small words such as "is" and "a" as you said them, and ones such as
  "up" and "in" after another word. So "is a" for Isa or "stand up" for standup
  stays that way. **Teach anyway** in **Say it** writes your word every time.
- A word VOCO heard as everyday words, and you taught anyway, also changes
  those words when you mean them. Forget that version under **Heard as**.
- A change applies from your next dictation, not one already running.

## A terminal prompt took your words as an answer

A terminal passes VOCO's paste to the program running in it. A program that
doesn't turn on bracketed paste reads the words as typed keys, so a phrase that
starts with "y" or a digit can answer a one-key prompt, such as a coding agent's
permission prompt. Some prompts take a short paste as an answer even with
bracketed paste on. Answer a waiting prompt yourself, then dictate.

## Dictation interrupted

VOCO stops listening and shows **Dictation interrupted**, with the reason, when
it can't trust the rest of the recording:

| Cause | What to do |
| --- | --- |
| The microphone disconnected or stopped sending audio | Check the connection and your sound settings. |
| Your system paused the microphone, or muted it where VOCO's window records | Check your sound settings, then start again. |
| Some of the microphone's audio was lost | Start again. If it happens again, close busy programs. |
| Your computer went to sleep without locking its screen | Start again. |
| VOCO can't reach your system's sound server, which stopped or restarted | Start again in a moment. If that doesn't help, sign out and back in. |
| Recognition fell more than three seconds behind | Start again. When other programs hold the processors, VOCO starts recognition in a way that keeps up beside them, and your first words appear a few seconds later. If it happens again, close busy programs. On a computer with two processors, or with the snap on Ubuntu 24.04, one can still slow it too much. |
| Recognition revised words it had already given | Start again. |
| The speech model was still loading after a minute | Wait a minute, then start again. A slow disk and busy programs make it load slowly. If it happens every time, [report a bug](#report-a-bug) with the [debug log](#debug-log). |
| Speech recognition stopped unexpectedly, or couldn't start | Start again: VOCO loads its speech model again. If that keeps failing, see [The tray says Speech model needs attention](#the-tray-says-speech-model-needs-attention). |
| VOCO's window stopped unexpectedly and has restarted | Start again. What VOCO heard is in [Review](everyday-use.md#review). |

The words VOCO already typed stay in your app. When recognition fell behind
or stopped answering, VOCO first types the words it had already recognised,
and copies them to the clipboard if it can't. When the speech model hadn't
loaded yet, VOCO recognised nothing, so nothing was typed. When VOCO's window
stopped, all it had heard is in Review. When the microphone or the sound server
failed, VOCO types nothing more: it copies the words it had heard and not typed
yet to the clipboard, and shows **Dictation copied to clipboard** once they are
there, which takes longer while the speech model still loads. Paste them with
Shift+Insert or Ctrl+V. Words that recognition revised aren't kept. Either way
VOCO heard nothing after the interruption, so check the end of your text and
start again. A next dictation you had already asked for doesn't start by itself.

Where VOCO's window records, on X11 with PulseAudio itself or with
`VOCO_WINDOW_CAPTURE=1`, **Dictation won't
be typed** means VOCO can't confirm it receives all of your audio. Stop and try
again. If it happens again, quit and reopen VOCO.

If VOCO or its window closed during a dictation, whether it crashed or you quit
or signed out, or VOCO couldn't paste or copy the rest, the text is in
[Review](everyday-use.md#review). VOCO tells you so. If VOCO closed, it shows
**Dictation saved in Review** the next time it starts. If only its window
crashed, it shows **Dictation interrupted** or **VOCO stopped working** at once,
and the notice names Review. To get the text, open VOCO from your app menu and
choose **Review** at the top. If no window opens, VOCO had only just started:
open it once more.

## Microphone problems

| What you see | What to do |
| --- | --- |
| **No microphone found.** | Connect a microphone, or choose one on the **Settings** page. |
| **Microphone could not be read; it may be busy.** | Close other programs that use the microphone, or choose another one. |
| **VOCO couldn't record from the microphone.** | Try again, then choose a microphone on the **Settings** page. If it still happens, tell us with Help's **Report a problem**. |
| **Microphone changed** | The microphone you chose was disconnected or stopped working, or your system's sound server restarted, so VOCO uses the system default. Choose it again when it's connected. |
| `VOCO requires a microphone sample rate from 8 to 96 kHz.` | Choose a supported format in your sound settings, then restart VOCO. |
| **Microphone setup required**, with **No default microphone is available.** | Connect a microphone, or choose one on the **Settings** page. If your system's default input is a speaker monitor, choose a microphone instead. |
| `Your system's snap service isn't answering, so VOCO can't use the microphone. …` | Ubuntu shows the snap no microphone while snapd, the service that manages snaps, is stopped. Restart the computer, or run `sudo systemctl start snapd`. Then start again. |
| **Microphone setup required** after the microphone you chose failed or was unplugged | VOCO stopped using it. Choose one again on the **Settings** page, or press your shortcut to dictate with the system default. |
| **The microphone was disconnected or stopped working.** or **The microphone sent no audio.** | Check its connection and your sound settings, then start again. |
| **The microphone list changed.** | A microphone came or went, or the sound server restarted, since VOCO read the list. Choose **Refresh devices**, then pick the microphone again. |
| **VOCO can't reach your system's sound server.** | The sound server isn't running or doesn't answer. Try again in a moment, then sign out and back in. |
| **VOCO couldn't verify the selected microphone.** | VOCO stopped before recording because the sound server didn't confirm the input. In **Settings**, choose **Refresh devices** and select the microphone again. |
| **VOCO couldn't find PipeWire's PulseAudio service.** | VOCO records through `pipewire-pulse`, also where other apps play sound without it. Install it if your desktop came without it, as a Sway or Hyprland session can, then sign out and back in. |
| **The sound server couldn't provide the required audio format** | Try another input in **Settings**. The sound server needs to supply 16-bit stereo at 44,100 Hz to VOCO. It can convert a mono microphone or a different sample rate. |
| Every microphone in the list ends with **— identity unavailable** | On Wayland, VOCO needs PipeWire's PulseAudio service. `pactl info` shows `Server Name: PulseAudio (on PipeWire …)` when it runs; if it shows only `pulseaudio`, switch to PipeWire's service, `pipewire-pulse`, then sign out and back in, or use an X11 session. Until then the voice test can't pass. |
| In an X11 session, VOCO hears nothing or stops listening by itself, and your sound server is PipeWire | VOCO records by itself there. Start it once with `VOCO_WINDOW_CAPTURE=1 voco`, which lets its window record as it does with PulseAudio itself, and tell us what happened with Help's **Report a problem**. |
| **VOCO heard nothing** | From start to stop your microphone sent only silence, as a muted one does. Unmute it, or turn its input level up from zero, in your sound settings. A mute switch or key on the microphone or keyboard counts too. With **The microphone sent no audio.** not even silence came: check its connection too, then start again. |
| Missing or wrong words | Set the input level in your sound settings so your voice is clear but not distorted, and reduce background noise. |

## The GNOME panel doesn't appear

The panel works on GNOME 46, 48, 50 and 51, and shows only while VOCO is running.
Run `voco --check-panel` and follow the line it prints. It exits with status 2
when the panel needs a step.

- If the panel isn't enabled, choose **Enable live panel** on the **Help** page,
  or run `voco --setup-panel`. Then save your work and sign out and back in.
  GNOME loads the panel, and any update to it, when you sign in. After an
  upgrade that brought a new panel, VOCO says once that it waits for that, with
  **VOCO's panel was updated**. The snap doesn't need the panel. To add it
  anyway, choose **Get the VOCO panel** on the **Help** page and install it from
  extensions.gnome.org, which loads a first install at once.
- If you turned the panel off, in the Extensions app or with
  `gnome-extensions disable voco-panel@sergiopesch.com`, GNOME keeps it off,
  whether or not VOCO is installed, until something turns it on again:
  **Enable live panel**, `voco --setup-panel`, which the guided installer
  runs, or VOCO's switch in the Extensions app. If VOCO says a desktop policy
  keeps the panel turned off, ask your administrator.
- If the GNOME extensions you added are turned off, turn them on in the
  Extensions app, which Ubuntu doesn't install, or with
  `gsettings set org.gnome.shell disable-user-extensions false`. The panel then
  loads at once. GNOME turns them off by itself when it crashes within a minute
  after you sign in, so your shortcut and the panel are gone at the next
  sign-in. Ubuntu's own extensions, such as its dock, stay on. If a policy
  blocks extensions, ask your administrator.
- With the `.deb` or RPM, if it names another copy of the panel in your home
  folder, usually
  `~/.local/share/gnome-shell/extensions/voco-panel@sergiopesch.com` from
  extensions.gnome.org, remove that folder, then sign out and back in. GNOME
  loads that copy instead of the one the package installed, and it isn't the
  version your VOCO needs. With the snap, that copy is the only panel, so keep
  it.
- With the `.deb` or RPM, if the panel files are missing, reinstall the VOCO
  package. With the snap, install the panel again from extensions.gnome.org.
- On other GNOME versions, `voco --check-panel` says that the panel supports
  GNOME 46, 48, 50 and 51. There and on other desktops, use your shortcut or
  the key you bind to `voco --toggle`, and the tray menu if your desktop shows it.

On Debian 13 and Fedora 44, VOCO's tray icon needs an AppIndicator extension,
which they don't turn on, so until the panel loads VOCO has no icon in the top
bar, and shortly after it starts VOCO says **VOCO has no icon in the top bar**,
with what the panel still needs. After a fresh install that's signing out and
back in, since the installer has turned the panel on. Where the shortcut waits
for the same panel, one notice, **Your shortcut can't reach VOCO yet**, says
both. While setup is open neither notice comes: its last screen says it. Open
VOCO from your app menu in the meantime.

While you dictate, GNOME's microphone privacy indicator appears and moves the
VOCO panel to the left. This is expected.

## VOCO settings need attention

VOCO pauses dictation and shows **VOCO settings need attention** when it can't
safely load `~/.config/voco/config.json`, or in the snap
`~/snap/voco/current/.config/voco/config.json`. This happens when the file
isn't valid JSON in UTF-8 or has a value VOCO doesn't accept, or when the file
or its folder is a symbolic link, even one that leads nowhere, or belongs to
another user. It also happens when VOCO can't make the folder, as when your disk
is full, or `~/.config` belongs to another user or is a link to a folder that
isn't there. The panel names the file or folder, the line of a mistake in the
file, or the shortcut VOCO can't use. If you keep your settings with your
dotfiles, copy the file into place rather than linking it. VOCO fixes the
permissions itself. On a first start VOCO copies an older
`~/.config/voice/config.json` if it finds one, and shows the panel when that
file is a symbolic link, isn't a regular file or belongs to another user, or
when `~/.config/voice` is a link to a folder that isn't there.
A **Dictation paused** notification may ask you to open VOCO, and the shortcut
shows it again until the settings load.

- **Retry loading settings** tries again after you correct the file.
- **Open config directory** opens the folder that holds the file.
- **Reset to defaults**, then **Confirm reset**, renames the file to
  `config.recovery-backup-<numbers>.json` in the same folder and writes default
  settings. Your shortcut returns to `Super+X`, and VOCO runs the voice test
  again. If your desktop or another program already uses `Super+X` in an X11
  session, choose another shortcut in Settings afterwards. VOCO keeps that
  backup until you delete it or reset again. A reset also deletes
  `config.json.last`, VOCO's copy of your settings, and the backups of earlier
  resets.

## Chromium extension problems

The Chromium extension comes with the `.deb` and RPM, not the snap.

| Toolbar button tooltip | What to do |
| --- | --- |
| **Start VOCO, then click again** | VOCO isn't running, or the browser can't reach it. Open VOCO, then click the button again. If VOCO is running, another browser or browser profile may be connected, and VOCO serves one at a time: quit that one first. |
| **VOCO cannot access this page** | Browser pages and some sites block extensions. Use a normal web page. |
| **Enable VOCO in this tab** | The extension is off in this tab. It turns off when the tab loads a page, the page crashes or VOCO quits. Click it to turn it on. |

**Dictation could not start** with **VOCO couldn't use the text field in your
browser.** means the field changed or lost focus just as VOCO started. Click in
the field, then start again.

The package registers VOCO for Google Chrome and Chromium in
`/etc/opt/chrome/native-messaging-hosts` and
`/etc/chromium/native-messaging-hosts`. A browser that doesn't read those
folders can't reach VOCO. If `Alt+Shift+V` does nothing in a field, check that
the field is one VOCO accepts, as described in
[Browser fields](everyday-use.md#browser-fields). In a page where the extension
of VOCO 2026.0.82 or earlier was on before you reloaded it at
`chrome://extensions`, the key does nothing though the button shows **ON**: load
the page again, then click the button.

## IBus input source problems

The input source comes with the `.deb` and RPM, not the snap.

Open **Help**, then **Technical details**, and read **IBus shortcut (optional)**:

- **Input source not enabled:** add and select **VOCO Dictation**, as described
  in [IBus input source](install.md#ibus-input-source).
- **Package refresh required:** the input source and the app are from different
  versions. Quit VOCO, run `ibus restart` or sign out and back in, then open
  VOCO. Switching input sources isn't enough.
- **Desktop session unavailable:** sign out and back in.

## Opening VOCO does nothing

While you dictate, opening VOCO from the app menu doesn't show the popover.
Finish dictating first. Otherwise, a **VOCO could not start** notification
gives the reason:

| Reason | What to do |
| --- | --- |
| `VOCO is running but could not receive the launcher request` | The running VOCO didn't answer. This can happen with a copy started before an upgrade. Choose **Quit VOCO** in its tray or panel menu, or run `pkill -x voco`, then open VOCO again. |
| `VOCO is already running but doesn't answer` | The running VOCO or its window is frozen, or it crashed and hasn't ended yet. Wait a moment, then open VOCO again. If it still doesn't answer, run `pkill -KILL -x voco`, or sign out and back in, then open VOCO. If you were dictating, what VOCO heard is then in [Review](everyday-use.md#review). |
| `could not write the tray icons: …` or `could not make a folder for its window: …` | VOCO keeps its tray icons in `$XDG_RUNTIME_DIR/voco`, and its window's data too when it can't make a folder in `~/.local/share`. It is usually a small memory-backed folder. Free space there, or sign out and back in, then open VOCO again. |

## Install update didn't install

Nothing is installed unless every check passes, and VOCO deletes what it
downloaded. The message says which step stopped:

| Message | What to do |
| --- | --- |
| `This release has no package for this system yet.` | The release doesn't have this system's package yet. Try again later, or use the installer. |
| `The download stopped.` or `GitHub answered the download with status …` | Check your connection, then choose **Try again**. |
| `The release's signature didn't verify with VOCO's release key.` | Don't install this download. Choose **Try again**; if it repeats, use the installer from the release page, which checks the same signature, and report it. |
| `Dictation didn't end within 15 minutes` | VOCO installs an update only while you aren't dictating. Finish dictating, then choose **Try again**. |
| `The password prompt was dismissed` | Choose **Try again** and enter an administrator's password. |
| `No program in this session can ask for an administrator's password` | The password prompt comes from a polkit authentication agent, a small program that Sway and Hyprland don't start by themselves. Install one, start it from the compositor's configuration, sign out and back in, then choose **Install update** again. Or run the installer, which asks in the terminal. |
| `Your system didn't allow the update` | If a password prompt appeared, the password wasn't accepted, or it wasn't an administrator's. Choose **Try again** and enter an administrator's password. If none appeared, for example because the session isn't local and active, trying again there won't help: run the installer. The [log](#debug-log) has the system's reason. |
| `The update was refused: can't prepare /var/cache/voco-update: not a folder only root can change.` | On Debian 13, Ubuntu 26.04 and Fedora 44, VOCO 2026.0.66 to 2026.0.68 can't install updates, and an update runs the installed VOCO's helper. Upgrade once with the installer command from the release page; later versions update normally. |
| `The update was refused: another VOCO update is still running.` | An update started earlier, or by someone else signed in to this computer, isn't finished. It goes on even when the VOCO that started it was quit. Wait for it, then quit VOCO and open it again. |
| `The package manager couldn't install the update: …`, or `The update was refused: VOCO isn't installed by the package manager`, on Fedora, from VOCO 2026.0.82 or earlier | These versions can't install updates on Fedora: they pass DNF an argument it refuses, or download the Debian package where APT is installed too, and an update runs the installed VOCO's helper, so trying again fails the same way. Upgrade once with the installer command from the release page; later versions update normally. |
| `The package manager couldn't install the update: …` anywhere else | If the message names a lock, another program is installing software. Wait for it to finish, then choose **Try again**. If you put VOCO on hold with APT, run `sudo apt-mark unhold voco` first. Otherwise fix what the message names. If it gives only an exit status, as on Fedora and from VOCO 2026.0.82 or earlier, or too little to go on, run the installer, which shows the package manager's own words. Later versions also write them to the [log](#debug-log). |
| `VOCO … is installed, but VOCO couldn't restart itself.` | Choose **Quit VOCO** in its tray or panel menu, or run `pkill -x voco`, then open VOCO again. |

## The VOCO snap

The snap, `voco` in the Snap Store, runs strictly confined. The store turns on
its microphone and session permissions when you install it. If one was turned
off, turn it back on in Ubuntu's **Settings** → **Apps** → **VOCO**, or with the
`snap connect` command below. These messages come only from the snap:

| Message | What to do |
| --- | --- |
| `The VOCO snap can't use the microphone yet. …, then try again.` | In Settings, open **Apps**, then **VOCO**, and allow the microphone. Or run `snap connect voco:audio-record`, which asks for your password. Then start dictation again. |
| `The VOCO snap can't use the microphone yet. … Then quit VOCO and open it again.` | In an X11 session, a VOCO that couldn't use the microphone when it started lists microphones once, at startup. Allow the microphone in Settings, under **Apps**, then **VOCO**, or run `snap connect voco:audio-record`. Then quit VOCO and open it again. |
| `The VOCO snap can't see whether this session is active or locked, so it sent no paste keys. …` | Allow it in Settings, under **Apps**, then **VOCO**, or run `snap connect voco:login-session-observe`. Then dictate again. VOCO checks the session before each paste. |
| `The VOCO snap can't see whether the screen is locked, so it opens no microphone. …` | The voice test, **Say it** and **Test microphone** need the same permission: nothing else could close the microphone when the screen locks. Allow it as above, then try again. |
| `VOCO stopped listening because the snap can no longer see whether the screen is locked. …` | Its session permission was turned off while VOCO listened, for a dictation, the voice test or **Say it**, so VOCO could no longer stop when the screen locks. Allow it in Settings, under **Apps**, then **VOCO**, or run `snap connect voco:login-session-observe`. Then start again. |
| `VOCO was updated. Quit VOCO and open it again.` | The Snap Store updated VOCO while it ran, and the running one can't save anything any more. Choose **Quit VOCO** in the tray or panel menu, or run `pkill -x voco`, then open VOCO again. If it stopped listening in the middle of a dictation and names **Review**, all you said is there. If it says that it copied your words, paste them before you quit. Otherwise it typed them. |
| `VOCO types into your apps through GNOME, which asks you once. …` | Choose **Allow typing** in setup or on the **Help** page. In GNOME's **Remote Desktop** dialog, turn on **Allow Remote Interaction**, then choose **Share**. |
| `GNOME didn't remember the permission. …` | **Remember This Selection** was unticked in GNOME's dialog, so its answer counted once only. Choose **Allow typing** again, leave that box ticked, turn on **Allow Remote Interaction**, then choose **Share**. |
| `VOCO isn't allowed to type yet. …` | The same: choose **Allow typing** on the **Help** page and allow it in GNOME's dialog. |
| `GNOME's Stop ended VOCO's typing, so it sent no paste keys.` | You chose **Stop** on GNOME's orange icon. VOCO stopped and copied the rest of your words; paste them with Shift+Insert or Ctrl+V. The next dictation connects again by itself. |
| `The VOCO snap types only on GNOME and in X11 sessions. …` | The snap can't type on other Wayland desktops. Install the `.deb` or RPM from VOCO's [GitHub releases](https://github.com/sergiopesch/voco/releases) instead. |

A screen reader reads nothing in the snap's window, and without the [VOCO
panel](install.md#gnome-panel) the snap's words don't reach your apps beside Orca
on GNOME 48 or later. No permission changes either. Install the `.deb` instead,
as in [Snap Store](install.md#snap-store).

The Snap Store updates the snap. While VOCO runs, snapd holds an update back and
notifies you that it is pending. Choose **Quit VOCO** in the tray or panel menu,
or run `pkill -x voco` where your desktop shows neither, so the update can
apply. Then open VOCO again. After 14 days the update goes in even while VOCO
runs, as
[Snapcraft's page on refresh awareness](https://snapcraft.io/docs/explanation/how-snaps-work/refresh-awareness/)
describes, and the VOCO that still runs has to be reopened before it dictates
again.

## Performance logs

Performance logs record how long each step of a dictation takes. They are off
by default. To turn them on, quit VOCO and start it from a terminal. They stay
on until VOCO quits.

```bash
VOCO_PERFORMANCE_LOG=1 voco
```

VOCO writes `performance/performance.jsonl` and
`stream-performance/worker.jsonl` in `~/.local/state/voco`, or in
`$XDG_STATE_HOME/voco` if you set it. The snap writes them in
`~/snap/voco/current/.local/state/voco`. Only your account can read them. At
8 MiB, VOCO starts a new file. It keeps one older performance file and up to
three older worker files.

The logs contain timings, counts, sizes, status codes, processor and memory
use, the app and model versions, and hashed session IDs. They never contain
audio, dictated text, clipboard contents, window titles, web addresses or
device names. If the disk can't keep up, VOCO drops log events instead of
slowing dictation.

The package includes two summary scripts. Quit VOCO first so the files are
complete:

```bash
python3 /usr/share/doc/voco/report-performance.py
python3 /usr/share/doc/voco/report-speech-performance.py ~/.local/state/voco
```

The snap carries them in `/snap/voco/current/usr/share/doc/voco`. Give each
one the snap's folder:

```bash
python3 /snap/voco/current/usr/share/doc/voco/report-performance.py ~/snap/voco/current/.local/state/voco/performance
python3 /snap/voco/current/usr/share/doc/voco/report-speech-performance.py ~/snap/voco/current/.local/state/voco
```

`report-performance.py` summarizes the latest run. Add `--run` with a run ID to
pick another, or `--json` for the full report.

### Shortcut traces

To record shortcut events, start VOCO with `VOCO_HOTKEY_TRACE=1 voco`. VOCO
writes event names, timings, the shortcut route and your session type to
`~/.local/state/voco/hotkey-trace.jsonl`, or in the snap
`~/snap/voco/current/.local/state/voco/hotkey-trace.jsonl`. At 8 MiB, it
renames the file to `hotkey-trace.previous.jsonl` and starts a new one.

## Report a bug

Open VOCO's **Settings**, then **Help**, and choose **Report a problem**. Your
browser opens VOCO's bug form on GitHub with your version, package and desktop
filled in; GitHub asks you to sign in first if you aren't. VOCO sends nothing
itself: you finish the form and decide whether to submit it. Or open an issue
from the
[issue templates](https://github.com/sergiopesch/voco/issues/new/choose).
Include:

- The output of `voco --version`, your distribution and desktop, X11 or
  Wayland, and the app you dictated into
- The steps to reproduce, what you expected and what happened
- The exact error text, or a summary from the report scripts

Don't post recordings, transcripts, credentials or full logs. Use made-up
sample sentences, and remove personal text and paths from anything you share.
Report security problems privately, as described in [SECURITY.md](../SECURITY.md).
