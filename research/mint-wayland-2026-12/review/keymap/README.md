# Checking Shift+Insert against XKB state

At `52f86cfa`, the new selector rejects the earlier counterexample in which
`Shift_R` activates Control. There is a separate failure with the stock option
`shift:both_capslock_cancel` and Caps Lock already on. Both Shift keys act as
Caps Lock, leaving Insert unshifted and turning Caps Lock off. This is a way
to lose Shift. We do not know the reporter's XKB options or initial lock state.

## Reproduce offline

Run from the repository root on x86-64 Linux with Python 3, Rust, a linker,
libxkbcommon.so.0 and the system XKB rules under `/usr/share/X11/xkb`.

```sh
python3 research/mint-wayland-2026-12/review/keymap/run.py --stock --strict
```

Omit `--stock` for the focused cases. `--strict` exits 1 on the reviewed
revision when an accepted gesture misses Shift+Insert or changes the final
modifier mask or group. Without that flag these observations are reported
alongside the action regression assertions.

The probe compiles the checkout's unchanged `paste_keymap.rs` in a temporary
directory. The Rust wrapper supplies evdev constants and dynamic loader
declarations. Python serializes each real XKB keymap to NUL-terminated text
for Rust and independently replays the events on the original map. It sends
no input to the desktop. In a row marked `neither`, the replay demonstrates
what one rejected key would do. Hex masks and group numbers are sampled
before Shift, immediately before Insert, and after both releases. Shift is
`01`, Lock is `02`, Control is `04` and Mod2 is `10`.

## Observations

[Results](results.txt) were collected using Debian libxkbcommon0 1.7.0-2,
xkb-data 2.42-1, Python 3.12.14 and rustc 1.99.0. Five production unit tests
passed. The ignored test requires a separate corpus. The independent sweep
uses evdev.xml and evdev.extras.xml. It checks each layout and variant alone,
each option with US and US/GB, and each model with US.

Of 1,343 cases, three custom entries were unavailable, two used the right
Shift, 1,337 used the left and one refused both. The sweep replayed 1,339
accepted maps from group zero with four initial key sequences (none, a Caps
Lock tap, a Num Lock tap, both taps). Four of 5,356 replays missed. All four
used `shift:both_capslock_cancel` with Caps Lock on. A synthetic map also
produces a `t` keysym followed by unshifted Insert, and another resolves
Insert to Delete. The synthetic cases demonstrate what can happen in XKB.
The terminal output and cause of issue #467 remain unverified here.

## Why the selector misses this

`paste_keymap.rs:145–154,170–202` tests every layout starting with all
modifier masks zero. Both checks in `virtual_keyboard.rs:183–204,273–279`
use that same initial state. `wayland_keyboard.rs:171–199` reads the map.
[Muffin 6.8.9 sends modifier changes to focused resources](https://github.com/linuxmint/muffin/blob/479957e9a7a2e6e13eb3a90fe75b4731d181acf2/src/wayland/meta-wayland-keyboard.c#L617-L647),
so the fresh connection cannot assume it will receive current locks.

Exercise each candidate under the common Lock and Num Lock combinations,
checking that the original masks and group survive. Keep a control for
`shift:breaks_caps`, where the first symbol may be absent even though the
effective modifiers and Insert are correct. Unreadable maps still take the
documented left-Shift fallback. This probe does not exercise Wayland IPC,
uinput, input-method timing, or application shortcuts.
