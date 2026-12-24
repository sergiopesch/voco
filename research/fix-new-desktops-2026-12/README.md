# Fixing text on Plasma 6, Hyprland and GNOME 50, December 2026

**Question:** Do dictation's paste and fixing text work on KDE Plasma 6, Hyprland
and GNOME 50, which VOCO's fixing had never run on, and why did a fix with the
clipboard refuse in Hyprland?

**Answer:** Yes, after five changes. On KWin 6.6.7, fixes with the clipboard went
from none to all 45 tried, and in Firefox from none to 10 of 10 steps in each of four
runs. In Hyprland they work now and refuse in terminals. GNOME 50.1 needed no
change. The logins ran on an emulated machine, 10 to 20 times slower than a real
one, where Kate in Hyprland still often ended with "not sure".

## What was wrong

**KWin 6 hid every window from VOCO.** VOCO asked KWin for each window by its
number. KWin 6.3.4, 6.4.5, 6.6.7 and 6.7.5 lack a `return` in that request's code
that 5.27.11 has (read in their source): KWin makes two objects under one id, the
events go to the wrong one, and VOCO saw no active window. So every fix with keys
refused on Plasma 6. In two runs KWin itself ended once an app closed, and VOCO
with it; under a debugger it didn't, so that isn't explained. VOCO asks by the
window's uuid now, which has its own request and code.

**Plasma 6.4 and later offer the clipboard by a newer protocol only.**
wl-clipboard 2.2.1, in Ubuntu 25.10 and 26.04, knows the older one. There
`wl-copy` and `wl-paste` open a window for each copy and each read, which takes the
keyboard from the app; Plasma's task bar shows it. VOCO's chords then went to that
window. VOCO holds and reads the clipboard itself where a compositor offers only
the newer protocol. The text leaves the clipboard when VOCO quits, unless the
desktop's clipboard history keeps it.

**VOCO took its own Ctrl for the person's.** Where VOCO can't read the keyboards,
which is usual, KWin says which modifiers are held, a moment after the fact. In a
run such as Shift+Page Up, Ctrl+Insert, Shift+Page Down, VOCO asked before KWin had
seen its own Ctrl go up, and stopped with the page still selected. KWin now has
150 ms to catch up. The harness had hidden this one: there it pressed the keys, not
VOCO.

**The kernel dropped keys.** It keeps 64 events, 16 presses, for a compositor that
hasn't read them, and drops them all when more come. VOCO sent 16 presses a
millisecond. In Plasma's emulated login 11 to 34 of 60 presses arrived, in 8 tries
of 8, and Kate kept words selected, which the next typed key replaces. Eight presses
every 16 ms all arrived, in 5 tries of 5. A real machine loses them only when its
compositor falls a millisecond or two behind, which wasn't measured.

**In Hyprland nothing had been built.** VOCO asked Hyprland only for the paste. Its
command socket also names the active window and sends other chords. A launcher
that holds the keyboard isn't Hyprland's active window, so keys for "the focused
window" could reach it; VOCO addresses each chord and the paste to the window it
checked, by its address. One request carries a whole run of chords, which Hyprland
carries out before the next key from a keyboard.

## Results

"Before" is VOCO without these changes. A refusal in a terminal or a password field,
with the text untouched, is the right result and is counted apart.

One fix in one field, the harness pressing the keys on KWin alone:

| KWin 6.6.7 on Ubuntu 26.04 | Fixed or rightly refused | Refused untouched | Wrong |
| --- | --- | --- | --- |
| Before, a Qt field and Kate | 0 of 4 | 1 | 3; KWin ended |
| Windows by uuid, wl-clipboard 2.2.1 | 5 of 12 | 0 | 7, one of which lost words |
| VOCO's own clipboard: Kate, KWrite, four Qt 6 fields, six cases each | 36 of 36 | 0 | 0 |
| The same: Writer twice, Kate's find bar | 9 of 9 | 0 | 0 |
| The same: Konsole, a password field | 0 of 6 | 6 | 0 |

The whole app with a scripted recognizer, from the shortcut to the field and the
notification. Ten fixes and refusals for each field:

| Desktop | GTK 3 | GTK 4 | Firefox, by keys | foot |
| --- | --- | --- | --- | --- |
| KWin 6.6.7, before | 10 of 10 | not run | 0 of 1, refused | KWin had ended |
| KWin 6.6.7 | 10 of 10, twice | 10 of 10 | 10 of 10, four times | refused, 6 of 6 |
| GNOME Shell 50.1, headless, with the panel | 10 of 10 | 10 of 10 | not run | not run |
| Sway | 10 of 10 | not run | 10 of 10 | refused, 2 of 2 |
| Hyprland 0.53.3, a login | 10 of 10 | not run | not run | refused, 2 of 2 |
| Plasma 6.6.7, a login | 10 of 10 | not run | dictation too slow | refused, 2 of 2 |
| GNOME 50.1, a login, with the panel | 8 of 9, then stopped | not run | not run | refused, 2 of 2 |

On KWin the suite's part about System Settings and another program that takes
Super+Z passed too, each time. The one GNOME step that failed was a held Super+Z:
recognition fell 3 s behind and VOCO said so. In that login, Plasma's too, a whole
spoken clip fell behind, so the harness played one second of sound.

A login here is the whole of Ubuntu 26.04 in a virtual machine without KVM: SDDM or
GDM, logind, the user's systemd and session bus, the desktop's own bars and
notifications, and keys from the kernel's `/dev/uinput`. One fix in one field, VOCO
copying, pressing the keys and finding the window by itself:

| Login | Fixed or rightly refused | Refused untouched | Not sure or wrong |
| --- | --- | --- | --- |
| Hyprland: Qt 6 and Qt Quick fields | 17 of 17 | 0 | 0 |
| Hyprland: Kate and KWrite | 16 of 28 | 0 | 11 not sure; 1 was the harness |
| Plasma 6.6: Kate and KWrite before the paced keys | 0 of 12 | 0 | 12 |
| Plasma 6.6: Kate and KWrite | 12 of 12 | 0 | 0 |

Not counted: 5 Hyprland tries where the harness typed before a window had opened.

In Hyprland all 32 selected characters copied in 8 tries of 8, after 1.5 to 2.0 s.
VOCO waits 0.7 s, so there it gave up on an app that was only slow. The text was
unharmed or rightly fixed in all but one of those; in that one, text after the
caret was gone once the harness typed on.

## Limits

- No real machine, graphics card or monitor. Hyprland's paste and chords were
  measured at 0.53.3 only; its Lua form (0.55 and later) was read in the source and
  has unit tests.
- Firefox and other browsers weren't fixed in a login, nor Chromium anywhere here.
- A launcher over a window in Hyprland was read in its source, not tried.
- GNOME 51 and Plasma 6.7 and later weren't run.
- Plain dictation through `wl-copy` 2.2.1 arrived on KWin 6.6.7 in the few tries
  made, so nothing here shows that it lost words before.

## Note, 23 December 2026: slow apps, and dictation's own pastes

The same Ubuntu 26.04 and emulated logins, VOCO with later changes. The guess above,
that Kate in Hyprland was only slow, was half right: VOCO gave up too soon, and what
it did then lost text. These faults were found and fixed.

- **"Not sure" and lost text after the caret.** VOCO learnt an app's pace only from
  right answers, took a late answer for the next question's, and undid a selection
  that was already gone, which selected the text after the caret instead.
- **A caret before all of the text**, in Kate, Writer and Kate's find bar, at any
  speed: a refused fix left all of the text selected, and the next dictation
  replaced it.
- **A paste overtaken by keys.** GTK asks for a paste's text and goes on. In a slow
  Writer the next question's keys came first, and the words went in elsewhere. Now
  no key goes out until the app has taken the text.
- **Dictation pieces lost and doubled.** Where an app stalled for more than 0.15 s,
  VOCO replaced the clipboard before the app had read it. VOCO now holds the
  clipboard itself on Hyprland and Sway as on Plasma 6.4 and later, and waits for
  the read, for 1 s at most.

"Stalls" stop the app for that long after each 0.1 s in which it runs, or 0.4 s for
the pieces. Set-up errors are counted apart.

| One fix in one field | Before | After |
| --- | --- | --- |
| KWin 6.6.7, seven earlier cases, Kate, KWrite, Writer, find bar | 28 of 28 | 36 of 36, with Qt and the new cases |
| KWin 6.6.7, caret first or third, 5 fields | 15 of 20; 3 lost all text | 0 lost |
| KWin 6.6.7, Kate, stalls of 1 s | 2 of 8, 1 damaged | 12 of 12 |
| KWin 6.6.7, Kate, Writer, Qt line and password, stalls of 0.3 s | not run | 19 of 20; in the password field the caret ended one off |
| GNOME 50.1, Writer, stalls of 0.9 s | 4 of 6, 1 damaged | 6 of 6 |
| Hyprland login, Kate and KWrite | 22 of 28; 2 were the harness | 53 of 54; 1 was the harness |
| Hyprland login, Writer, two fixes one after another | 0 of 3, misplaced | 3 of 3; 1 more had a wrong set-up |
| Hyprland login, Qt line, password, Konsole | not run | 11 of 12; in the password field the caret ended one off |
| Plasma 6.6 login, Kate, KWrite, Writer, Qt line, Konsole | not run again | 22 of 22 |

| Twelve pieces a field | Before, lost or doubled | After |
| --- | --- | --- |
| KWin 6.6.7, no stalls | 0 of 96 | not run again |
| KWin 6.6.7, stalls of 0.3 s | 17 of 96 | 0 of 96 |
| KWin 6.6.7, stalls of 0.7 s | 20 of 48 | 0 of 48 |
| KWin 5.27, `wl-copy`, stalls of 0.3 s | 2 of 24 | unchanged |
| Hyprland login, stalls of 0.7 s | 9 of 36 | 0 of 36 |
| Hyprland login, no stalls | 0 of 36, 0.55 s each | 0 of 96, 0.25 s each |
| Plasma 6.6 login, no stalls | not run | 0 of 60 |
| X11, stalls of 0.7 s | 15 of 36 | 0 of 36 |
| GNOME 50.1 login, no stalls | not run | 0 of 24 |

Pieces typed before a window had opened aren't in the table: a first run in the
Plasma login gave the harness no time for that, and 9 of its 20 results were its own
faults. One run in GNOME's login lost pieces too, beside another run of VOCO that
was using the same clipboard. On X11 the next copy now also waits 1 s at most for
the app's read, and no longer 0.3 s, and so it does on GNOME, where that wasn't
tried with stalls.

Whole app with the scripted recognizer: KWin 6.6.7 with GTK 3, GTK 4 and Firefox, 10
of 10 steps each, and GNOME 50.1 with the panel the same; foot refused, 2 of 2 on
each. Hyprland's and Plasma's logins: GTK 3 10 of 10, foot refused. GTK 4 in
Hyprland's login 10 of 10. GNOME's login: GTK 3 9 of 9 until its time was up, after
four tries that never got to a fix, for a desktop that was still starting, the open
overview, and dictation that fell behind in two fields. Firefox in Hyprland's login never got through: dictation
fell behind in two tries, and in a third its fix ended "not sure" with the text as it
was. In Plasma's login it got no dictation at all, in one try. Firefox's and Chromium's text areas with stalls of 0.5 s, in GNOME: 12 fixed or
rightly refused and 4 refused untouched, of 16.

Bursts of 30 key events, as VOCO sends them, 60 presses each: all arrived in 8 tries
of 8 with 32 ms between them, which is what VOCO waits, and in 4 of 8 with 16 ms.
KWin ran through the whole evening in the login.

What the clipboard holds once VOCO has quit: the last piece on Hyprland, by `wl-copy`,
and in Plasma's login, by its clipboard history. On KWin alone nothing.

Still open: KWin before 6.4 takes 0.1 s and more over each new connection, so there
VOCO keeps `wl-copy`, which doesn't tell of a read, and an app that stalls for longer
than 0.15 s can still lose a piece.

How a fix waits for a slow app has since been joined with another change to the same
code: [24 December's note](../fix-keys-robust-2026-12/README.md#note-24-december-2026-apps-that-answer-late).

## Running it

```bash
# KWin 6 alone, headless
VOCO_FIX_SESSION=kwin-wayland VOCO_FIX_KEYS=1 VOCO_FIX_FIELDS="kate qt6-line" \
  dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-native.py TEST_BINARY
# In a throwaway machine's login
VOCO_THROWAWAY_LOGIN=1 VOCO_NATIVE_APP_BINARY=voco scripts/test-fix-login.sh
```
