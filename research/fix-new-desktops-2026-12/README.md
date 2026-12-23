# Fixing text on Plasma 6, Hyprland and GNOME 50, December 2026

**Question:** Do dictation's paste and fixing text work on KDE Plasma 6, Hyprland
and GNOME 50, which VOCO's fixing had never run on, and why did a fix with the
clipboard refuse in Hyprland?

@ANSWER@

## What was wrong

**KWin 6 hid every window from VOCO.** VOCO asked KWin for each window by its
number. KWin 6.3.4, 6.4.5, 6.6.7 and 6.7.5 lack a `return` in that request's code
that 5.27.11 has (read in their source): KWin makes two objects under one id, the
events go to the wrong one, and VOCO saw no active window. So every fix with keys
refused on Plasma 6. In one run KWin itself ended once the app closed; under a
debugger it didn't, so that crash is seen once and not explained. VOCO asks by the
window's uuid now, which has its own request and code.

**Plasma 6.4 and later offer the clipboard by a newer protocol only.**
wl-clipboard 2.2.1, in Ubuntu 25.10 and 26.04, knows the older one. There
`wl-copy` and `wl-paste` open a window for each copy and each read, which takes the
keyboard from the app; Plasma's task bar shows it. VOCO's chords then went to that
window. VOCO holds and reads the clipboard itself where a compositor offers only
the newer protocol. The text leaves the clipboard when VOCO quits, unless the
desktop's clipboard history keeps it.

**In Hyprland nothing had been built.** VOCO asked Hyprland only for the paste. Its
command socket also names the active window and sends other chords. A launcher
that holds the keyboard isn't Hyprland's active window, so keys for "the focused
window" could reach it; VOCO addresses each chord and the paste to the window it
checked, by its address. One request carries a whole run of chords, which Hyprland
carries out before the next key from a keyboard.

## Results

@RESULTS@

## Limits

@LIMITS@

## Running it

```bash
# KWin 6 alone, headless
VOCO_FIX_SESSION=kwin-wayland VOCO_FIX_KEYS=1 VOCO_FIX_FIELDS="kate qt6-line" \
  dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-native.py TEST_BINARY
# In a throwaway machine's login
VOCO_THROWAWAY_LOGIN=1 VOCO_NATIVE_APP_BINARY=voco scripts/test-fix-login.sh
```
