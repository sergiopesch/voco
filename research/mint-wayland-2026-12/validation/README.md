# Independent validation of the Mint Wayland investigation · 30 December 2026

[Issue #467](https://github.com/sergiopesch/voco/issues/467) · [Microphone, #468](https://github.com/sergiopesch/voco/pull/468) · [Fixes, #470](https://github.com/sergiopesch/voco/pull/470) · [First investigation](https://github.com/sergiopesch/voco/blob/investigate/467-mint-wayland/research/mint-wayland-2026-12/README.md)

This is for whoever works on the issue next. It says what was reproduced, what
was fixed, what was ruled out and what is still unknown. All text is synthetic.

## Where each problem stands

| Problem | State | Cause |
| --- | --- | --- |
| Microphone doesn't start | #468, reviewed and sound. The reporter confirmed it. | PipeWire opened the wrong input by name |
| The shortcut box takes no keys | Fixed in #470 | The field came back without the keyboard |
| `^[[2~` now and then | Fixed in #470 | Shift was up before Cinnamon 6.8 delivered Insert |
| `t^[[2~` on every paste | Reproduced byte for byte. Fixed in #470 where the layout causes it. | Left Shift isn't a Shift key |

**What nobody has confirmed:** why the reporter's left Shift would type `t`. The
fix reads the session's keymap, so it covers any cause that shows there. A key
remapper below the desktop, such as keyd or input-remapper, doesn't show there.

## The first investigation, checked

- The recorder finding holds. Its probe fails the same way here for both routes.
- The terminal table holds, and its recorded evidence passes `verify.py`.
- Its Muffin 6.8.9 lab ran without a full Cinnamon, so it had no IBus route. That
  route is where a stock US layout loses Shift.
- "Lost chunks" appeared once in 110 wl-copy pastes here, and in 0 of 80 with
  xclip. That is too rare to act on. Nothing in #470 changes it.
- Its artificial remap was right about the letter. A layout like it is the only
  thing found that gives the reporter's output every time.

## Why the left Shift explains the `t`

The reporter saw 14 pastes, each a `t` and then a plain Insert, with no words.
VOCO sends Shift down, Insert down, Insert up, Shift up. One wrong key explains
both halves: a left Shift that types `t` leaves Insert unmodified. Timing can't,
because it loses Shift only sometimes and never adds a letter.

VOCO ran in the foreground of that terminal, as the test build's README asks.
So the terminal echoed the bytes, as `^[[2~`, instead of a shell reading them.

## Results

Cinnamon 6.8.7, Muffin 6.8.9, IBus 1.5.35 and VTE, nested in a private Xvfb. The
Rust rows run VOCO's own `gesture()`, with the old and the new choice of key and
timing.

| Setup | Before | After | Traces |
| --- | --- | --- | --- |
| Left Shift types `t` | 14 of 14 gave `t` and `ESC[2~`, no words | 14 of 14 pasted | [before](traces/letter-before.txt), [after](traces/letter-after.txt) |
| Left Shift switches layouts | 8 of 8 gave `ESC[2~` | 8 of 8 pasted | [before](traces/switch-before.txt), [after](traces/switch-after.txt) |
| Stock US layout, IBus answers 45 ms late | 10 of 10 gave `ESC[2~`, twice | 10 of 10 pasted, twice | [before](traces/delay45-before.txt), [after](traces/delay45-after.txt) (first run) |
| Stock US layout, one busy CPU, Python driver | 4 of 56 lost Shift | 0 of 56 | |
| Stock US layout, idle | pasted | 8 of 8 pasted, still with the left Shift | [after](traces/us-after.txt) |

Cinnamon 6.6.9 never lost Shift, idle, under load or with IBus up to 60 ms late.
There a Shift press doesn't pass through IBus.

Count a trace's bytes with `grep ' pty ' traces/letter-before.txt`.

## Ruled out for the `t`

- **A Cinnamon shortcut for `voco --toggle` that leaks its key.** Super, Alt,
  Ctrl, Ctrl+Alt, Shift+Super, Shift, Shift+Alt or nothing, plus T. No `t`
  reached the terminal, with T held through the paste or let go before it.
- **VOCO's own output.** The app prints nothing to that terminal, and its helpers
  have their output closed or captured.
- **VOCO's IBus engine.** It never commits text.
- **A physical T held down.** Only its own press types.
- **Muffin's temporary typing keymap.** It uses a spare key code, never 50.
- **Stock layouts.** No xkeyboard-config symbols file puts `t` on `<LFSH>`.

Not tested: Fcitx, keyd, input-remapper, and uinput on a real Mint computer. The
lab has no `/dev/uinput`, so keys came in through XTEST.

## What changed in VOCO

- On Cinnamon Wayland, VOCO reads the seat's keymap before each paste. It took
  0.9 ms in the lab. It uses the right Shift only where the left one is something
  else and the right one is Shift. Anything unclear keeps the left one.
- On Cinnamon, Shift stays down 60 ms after Insert.
- Other desktops keep the same keys, timing and declared device.

Tests: `the_right_shift_is_used_only_where_the_left_one_is_not_shift`,
`the_shift_key_comes_from_the_seats_keymap_and_types_nothing`,
`the_right_shift_is_let_up_too_when_a_paste_stops_early`,
`cinnamon_gets_shift_held_past_insert_and_other_desktops_the_same_gaps`, and
the shortcut editor cases in `scripts/test-update-checks-renderer.mjs`.

## Good next steps

1. **Remappers.** On a computer with `/dev/uinput`, map left Shift to `t` in keyd
   and see whether it takes VOCO's keyboard. The keymap can't show it. VOCO could
   see another keyboard press T just after its own Shift, before Insert goes out.
2. **The code guide.** After #468 and #470 are on master, pin it to that commit and
   add the Cinnamon exception. The pin in #468 names a commit on its branch. After
   a squash merge and branch deletion that commit is gone, and the guide's tests
   fail. A simulation showed it.
3. **The left Shift option elsewhere.** Other desktops that use VOCO's uinput
   keyboard likely press a plain Insert too when left Shift switches layouts. That
   is untested, and left alone so nothing that works there changes.

## The lab

Use only a disposable root with Cinnamon 6.8, never a real session. The scripts
expect that root in `ROOT`, with `lab/` copied to `$ROOT/lab`.

- `restart.sh` starts Xvfb :77, Cinnamon and the receiving window (`target.py`).
- `gesture.sh LABEL DESKTOP N` pastes with VOCO's own gesture. It needs `BIN`, the
  test binary built with `lab_paste.rs` added to the tests, and the private X
  socket linked into `/tmp/.X11-unix`. `KDE` gives the old keys and timing,
  `X-Cinnamon` the new.
- `trial.sh` and `paste.py` are the Python driver. `pin.sh` holds the session on
  one busy CPU.
- `bind.sh` and `chord.py` set a Cinnamon shortcut and press it around a paste.
- For the layout rows, add `key <LFSH> { [ t, T ] };` or
  `key <LFSH> { [ ISO_Next_Group ] };` to the `basic` section of that root's
  `/usr/share/X11/xkb/symbols/us`. The second is what the stock option
  `grp:lshift_toggle` does. The nested session ignored the option itself.
- For the 45 ms row, VOCO's IBus engine slept before it answered each key.
