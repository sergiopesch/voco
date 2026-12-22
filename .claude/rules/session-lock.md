---
paths:
  - "apps/desktop/src-tauri/src/{desktop_session,locker_processes}.rs"
---

# Session and lock

Which login VOCO types into, and what counts as a locked screen.

## The origin login

- Keys reach seat0's active session.
  - Bind the originating local login at startup through process membership or a
    validated session ID, where it is graphical or the text console a compositor
    such as Sway was started from (logind types that `tty`), or else a unique
    graphical user session for apps launched by the user manager. Never select
    logind's elected user Display or whichever login is active.
  - Retain that identity for the process; a departed, ambiguous, foreign or
    wrong-seat origin rejects.
  - Check before the clipboard copy (`no-mutation`) and again just before keys.
  - Resolution has a 16-session cap and a 750 ms logind lookup budget. Genuine
    unavailable logind state retains the existing fail-open policy.
- A locked origin rejects too, and so does one the person switched away from.
  - Read logind's `LockedHint` and `Active` and follow their changes: while the
    hint is set or the origin isn't active, both checks reject (`no-mutation`)
    and no shortcut route starts dictation, a toggle that waited for the
    renderer is dropped, and the change to locked stops a running one and
    cancels one still starting where it stands, even before the renderer shows
    "starting", so no typing session or microphone opens behind the lock.
  - A Stop of the person's own asked of a start in flight is queued and runs the
    moment the microphone is live.
  - An origin that isn't active is behind a greeter, as light-locker's lock
    leaves it without setting the hint, behind another login or behind a
    console, on X11 as on Wayland: its keys and its microphone have no business
    there, and it counts as locked until logind says it is active again.
  - Subscribe, then read both values on the same main context, so the read can't
    undo a newer change: an origin that isn't active yet when VOCO starts counts
    as away only until logind says it is.
  - While logind doesn't answer, or the origin isn't bound yet, keep trying, up
    to every 30 s. A logind that answers without `LockedHint` reads as unlocked.

## Lock signals

- logind's `Lock` signal for the origin, which `loginctl lock-session` sends and
  idle tools such as swayidle, hypridle and xss-lock answer with a locker, stops
  a running dictation and cancels one still starting, once, as an event
  (`lock_asked`). It joins no set and refuses nothing afterwards: logind sends
  it whether or not a locker hears it, and no `Unlock` says when the person is
  back. The signal doesn't reach the snap.
- GNOME and KDE Plasma set `LockedHint`. The Xfce, Cinnamon and MATE
  screensavers never do, so outside the snap VOCO also follows those three on
  the session bus (`org.xfce.ScreenSaver`, `org.cinnamon.ScreenSaver` and
  `org.mate.ScreenSaver`, each at the path and interface of its name): their
  `ActiveChanged`, subscribed by bus name before anything is read, and one
  `GetActive` each time the name gets an owner, so a screensaver that starts
  after VOCO, or again, is followed too.
  - VOCO never starts one. A screensaver that leaves the bus covers the screen
    no longer and reads as not active.
  - The screen is locked while `LockedHint`, an origin that isn't active, any of
    those screensavers or a locker's process (below) says so (`Lockers` in
    `desktop_session.rs`, one set, never a flag for each), and only the change
    from none to one stops dictation. An active screensaver counts whether or
    not it asks for a password, which VOCO can't tell.
  - Never follow `org.gnome.ScreenSaver` or `org.freedesktop.ScreenSaver`: GNOME
    and KDE report their lock through `LockedHint`, so those names would only
    add stops at a screensaver that locks nothing.
  - A strict snap may neither call a screensaver nor receive its signals, so the
    snap follows `LockedHint` and `Active` alone.
  - The Xfce, Cinnamon and MATE screensavers empty the clipboard when they show
    their password field, so the remainder a lock's Stop copied is gone after
    unlocking there.
  - A screensaver takes the keyboard before it emits `ActiveChanged`, about
    0.7 s before when Cinnamon's has to start first, and a paste sent in between
    reaches the lock screen: VOCO has no earlier signal.
  - The full-app `screensaver` case covers the Xfce name, with a stand-in that
    starts after VOCO, already active, and is killed while active.

## Lockers known by their process

- The lockers that tell neither logind nor a bus run only while they cover the
  screen, so outside the snap VOCO knows them by their process
  (`locker_processes.rs`): while a process of this login whose `/proc/PID/comm`
  is one of `LOCKERS` exists, the screen counts as locked.
  - `LOCKERS` is swaylock, hyprlock, gtklock, waylock, i3lock, slock,
    xsecurelock, xtrlock, physlock, xlock and, of xscreensaver 6,
    `xscreensaver-gfx`, which runs while it blanks or locks, and
    `xscreensaver-auth`, each as the kernel cuts it to 15 bytes.
  - Never add a program that also runs while the screen is free, such as
    `xscreensaver` itself, swayidle or light-locker. xscreensaver's daemon runs
    `xscreensaver-auth` once as it starts, for a few milliseconds, or for the
    five seconds of its splash when it is started without `--no-splash`: the
    screen counts as locked for that long, and a dictation running then stops.
    Keep the name all the same: it is the program that takes the password.
  - A process is of this login when its `/proc/PID/loginuid` is VOCO's own,
    which a setuid locker keeps, as slock does when it drops to nobody, or when
    it runs as VOCO's user, the first `Uid` of its `status`. The kernel's
    all-ones value is no login, and never compare two of them: every program of
    a login through Ubuntu's LightDM carries it, another person's locker
    included, and so does a locker that a system unit runs as the user, as a
    sleep hook does, behind which VOCO kept typing while it compared logins
    alone.
  - VOCO reads `comm` of each process and, of a locker's, `loginuid` and then
    those users, and never starts, signals or reads anything else of one. One
    look takes about 2 ms where some 470 processes run, so VOCO looks only when
    the answer is needed: once a second while a dictation runs or starts
    (`watch_lockers`, a thread that ends with the dictation), for each shortcut,
    and before a paste's copy and its keys, where a look younger than 100 ms
    answers again.
  - While a dictation is watched the locker's process is one of `Lockers`, so
    its start stops the dictation as any lock does, at the next look: about a
    second, during which the microphone stays open, or at the next paste, which
    types nothing. Only a paste whose look was made in the 100 ms before the
    locker started still sends its keys.
  - Idle, a look answers only the shortcut that asked: nothing would look again
    to see the locker end, so nothing is recorded.
  - The full-app `lockers` case covers the process with a stand-in named
    swaylock, the `Lock` signal and an origin that turns inactive.

## What VOCO can't see

- VOCO still can't see a locker that is not in `LOCKERS`, such as xscreensaver
  before version 6, whose one program runs all the time, or that runs under
  another name; from the snap any of them, and the Xfce, Cinnamon and MATE
  screensavers, since a strict snap may neither read another program's process
  nor reach those screensavers; and a Wayland session lock whose locker ended
  without unlocking, which the compositor keeps locked while VOCO reads it as
  free. A dictation running when such a lock begins keeps listening and its keys
  go to the lock screen or are lost behind it, and the docs say to stop
  dictation before locking there, or to lock through a script that sets
  `LockedHint`.
