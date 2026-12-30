# Independent validation of the Mint Wayland investigation · 30 December 2026

[Issue #467](https://github.com/sergiopesch/voco/issues/467) · [Microphone, #468](https://github.com/sergiopesch/voco/pull/468) · [Fixes, #470](https://github.com/sergiopesch/voco/pull/470) · [First investigation](https://github.com/sergiopesch/voco/blob/investigate/467-mint-wayland/research/mint-wayland-2026-12/README.md)

This is for whoever works on the issue next. It says what was reproduced, what
was fixed, what was ruled out and what is still unknown. All text is synthetic.
There were two rounds. The second answered an independent review of #470, and it
corrects the first: read [What the second round changed](#what-the-second-round-changed)
before quoting a first-round number.

## Where each problem stands

| Problem | State | Cause |
| --- | --- | --- |
| Microphone doesn't start | #468, reviewed and sound. The reporter confirmed it. | **Confirmed.** PipeWire opened the wrong input by name |
| The shortcut box takes no keys | Fixed in #470 | **Confirmed.** The field came back without the keyboard |
| `^[[2~` in place of words | Fixed in #470 | **Confirmed as a mechanism** on native Cinnamon 6.8: Shift was up before Cinnamon delivered Insert. That it is the reporter's cause is likely, not proven |
| A paste refused after 5 s | Fixed in #470 | **Confirmed there:** `wl-copy` never finished, so VOCO stopped. 7 of 638 copies, 0 of 429 with the new copy |
| A paste whose keys never arrive | Not seen again, not explained | **Unknown.** 1 of 110 in the nested lab. See [below](#the-dropped-paste) |
| The `t` before `^[[2~`, 14 times out of 14 | Reproduced and handled where the layout causes it | **Plausible only.** Nobody has seen the reporter's keymap |

## The `t` is not settled

The reporter saw 14 pastes, each a `t` and then a plain Insert, with no words.
Two halves need explaining.

- **The plain Insert** needs nothing unusual. A stock US layout on Cinnamon 6.8
  gives it with the old code: 6 of 50 pastes on a busy computer, 10 of 10 where
  the input method takes 45 ms a key. On an idle computer it gave none in 65.
- **The `t`** has two known mechanisms, and neither is confirmed for the reporter:
  1. A left Shift that types `t`. It gives exactly the reporter's output, every
     time, on the native desktop too. No stock layout or option does it, so the
     reporter would need a layout of their own.
  2. A shortcut with T, such as Super+T, pressed while VOCO holds Shift. The
     desktop then sees Super+Shift+T, which starts nothing, and with a slow input
     method the terminal gets a bare `t`. This needs no unusual layout, but it is
     occasional: 3 of 24 presses at 150 ms a key. It can't be the whole story of
     14 out of 14.

#470 fixes the first where the keymap shows it. It can't fix the second. A
shortcut that is also bound with Shift held avoids it, as `docs/install.md` says.

## What the second round changed

- **The first fix was not enough.** It held Shift for a fixed 60 ms. At 80 ms a key
  or more it lost every paste. Shift now stays down until the
  app has read the paste, for 1 s at most.
- **The first round's lab waited 150 ms between copy and keys.** VOCO doesn't.
  That wait hid lost pastes. The native rows call VOCO's own `desktop_paste`, with
  nothing added.
- **`wl-copy` takes the focus.** It opens a window for each copy, so the terminal
  lost the focus twice in every paste, just before the keys: 50 times in 25 pastes.
  Now and then it also never finished, and on one very slow start-up all 15 copies
  of a run did that with both older versions (no trace kept). Cinnamon pastes now
  copy through `xclip`, as GNOME's do: 0 times in 25 pastes, and no copy stalled.
- **A key's name proved nothing.** A key can be called Shift_R and hold Control.
  VOCO would have sent Ctrl+Insert. It now asks libxkbcommon what the whole
  gesture does.
- **The shortcut fix lost unsaved shortcuts.** The editor now closes only when the
  person closes it.

## Native results

A virtual computer that boots a kernel, signs in on seat0 and runs Cinnamon's own
Wayland session: Cinnamon 6.8.7, Muffin 6.8.9, IBus 1.5.35, VTE. VOCO's keyboard is
a real `/dev/uinput` device, opened through the packaged udev rule. The mouse and
keyboard are emulated hardware. There was no KVM, so everything runs several times
slower than on a real computer.

Each cell is pastes that arrived, once and whole, out of pastes asked for. `master`
is 59a5eb20, `first fix` is f96254d1 and `final` is e5e5a191.

| US layout, each version's pastes | master | first fix | final |
| --- | --- | --- | --- |
| Idle, 0.7 s apart | 25 of 25 | 25 of 25 | 25 of 25 |
| Idle, no pause | 40 of 40 | | 40 of 40 |
| Idle, into a text field | | | 15 of 15 |
| 8 busy processes on 4 processors | 21 of 25, 4 plain Inserts | 25 of 25 | 25 of 25 |
| The same again | 23 of 25, 2 plain Inserts | 25 of 25 | 25 of 25 |
| Input method, 0 ms a key | 9 of 10 | 10 of 10 | 10 of 10 |
| Input method, 45 ms | 0 of 10 | 10 of 10 | 10 of 10 |
| Input method, 80 ms | | 0 of 10 | 10 of 10 |
| Input method, 150 ms | | 0 of 10 | 10 of 10 |
| Input method, 300 ms | | 0 of 10 | 10 of 10 |
| Input method, 600 ms | | 0 of 10 | 10 of 10, and 40 plain Inserts besides |
| Input method, 1200 ms | | 0 of 10 | 0 of 10 |
| Fcitx 5 | 8 of 8 | | 8 of 8 |

| Layout | master | final |
| --- | --- | --- |
| Left Shift switches layouts (a stock option) | 0 of 14, plain Inserts | 14 of 14 |
| Left Shift types `t` | 0 of 14, each `t` then `ESC[2~` | 14 of 14 |
| Left Shift types `t`, Shift_R holds Control | 0 of 14, each `t` then `ESC[2~` | 14 of 14 refused, nothing sent or copied |
| Only Shift_R holds Control | 14 of 14 | 14 of 14 |

| A shortcut pressed during pastes | master | final | Presses that ran it, final |
| --- | --- | --- | --- |
| Super+T, input method 0 ms | 5 of 8, 2 refused | 8 of 8 | 20 of 20 |
| Alt+T, 0 ms | 2 of 8, 1 refused | 8 of 8 | 20 of 20 |
| Super+T, 150 ms | 0 of 8, 2 refused | 8 of 8 | 21 of 24, and the terminal got `ttt` |
| Alt+T, 150 ms | 0 of 8, 1 refused | 8 of 8 | 20 of 24, and it got `t` or `ESC t` |
| T held down throughout | 1 of 6 | 6 of 6 | |

With master, every press but one of 148 ran its shortcut. Holding Shift for longer is
what costs the presses, and only with a slow input method. So Shift comes up as soon
as a terminal reads the paste.

| Cinnamon 6.6.9, Muffin 6.6.3 | master | final |
| --- | --- | --- |
| US layout, two runs | 40 of 40 | 40 of 40 |
| Into a text field | | 10 of 10 |
| Left Shift switches layouts | 0 of 10, plain Inserts | 10 of 10 |

**Runs to read with care**, kept because they were made:

- `early-busy-*`: the first controlled busy runs began 5 s after VOCO's keyboard was
  made. Every version lost its first 3 to 4 pastes or more: master landed 15 and 17 of
  25, the first fix 22 and 21, the final code 21. No key reached the window for the
  first ones. The runs above waited 30 s and lost none that way, so the likely reason
  is that the desktop had not added the keyboard yet. VOCO makes it at startup, not
  before a paste. The second final run was stopped.
- `host-busy-*`: slowed by other work on the host, by an amount nobody measured.
  master landed 21 and 7 of 25, the first fix 23 and 25, the final code 25 and 25.
- `busy-2-*` was meant to run with VOCO's input method on. Setting it failed, so it
  counts as a repeat of `busy-*`.

Every row has its [trace](native/): the paste calls, then each key, focus change and
byte the window got. `python3 lab/native/verdict.py` counts one.

"Input method" is VOCO's own IBus engine, which slept that long before it answered
each key. At 600 ms and more the terminal also repeats keys by itself, so nothing
is clean there.

### The dropped paste

In the nested lab 1 of 110 pastes got no Insert at all. That one is not explained.
`wl-copy` taking the focus just before the keys could do it, and one native trace
([`host-busy-first-fix.txt`](native/host-busy-first-fix.txt), paste 000) looks like
it: the focus leaves at 3820.931, comes back at 3821.027, and no key arrives. But that
is the first paste of its run, and first pastes were lost with `xclip` too, where the
focus never left. So it proves nothing. In the runs that waited, the final code lost
no paste at up to 600 ms a key.

## Which Shift key

`paste_keymap.rs` plays the gesture through libxkbcommon in every layout of the
session's keymap. A Shift key passes only where Shift and nothing else goes down,
Insert is Insert under it, and nothing stays held, locked or switched. Left first,
then right. Where neither passes, VOCO refuses before it copies.

- `lab/stock-layouts.sh` compiled every layout, variant and option of
  xkeyboard-config, alone and beside another layout: 1,626 keymaps. 1,624 keep the
  left Shift. The other two are `grp:lshift_toggle`, where the left Shift switches
  layouts, and they use the right one. None is refused.
- Unit tests cover Shift keys that hold Control, Shift and Super, a lock or nothing;
  both keys reassigned; each key Shift in one layout only; and Insert reassigned.
- A keymap doesn't say which of its layouts is in use, so a key must pass in all of
  them. That can refuse a layout pair that would have worked. No stock pair tried
  is refused.

## Ruled out for the `t`

- **keyd.** With `leftshift = t` for every keyboard, keyd doesn't take VOCO's, and 6 of
  6 pastes landed with both versions. A first run with master landed 3 of 6, the
  rest plain Inserts. No `t` in any. A rule that names VOCO's device by its ID was not tried, nor was
  input-remapper, which acts on devices the person picks.
- **Fcitx 5** through Cinnamon's own route. Pastes land and add nothing.
- **T held down through the pastes**, alone or with its modifier. No `t`.
- **VOCO's own output.** It prints nothing to that terminal, and its helpers' output
  is closed or captured. Its IBus engine never commits text.
- **Muffin's temporary typing keymap.** It uses a spare key code, never 50.

## Still unknown

- The reporter's keymap, input method and shortcut. Any of the three would settle
  the `t`.
- A physical Mint computer. Mint's own builds of these versions were not tested.
- Why a paste's keys once never arrived in the nested lab.
- Input methods slower than 300 ms a key. At 1200 ms every paste is still lost.
- Other desktops that use VOCO's uinput keyboard, such as KDE Plasma, likely press a
  plain Insert too when left Shift switches layouts. That is untested, and left alone.

## First round, kept as it was

Nested Cinnamon in a private Xvfb, keys through XTEST, **with 150 ms added between
copy and keys** except in the 45 ms rows. "After" is the first fix.

| Setup | Before | After | Traces |
| --- | --- | --- | --- |
| Left Shift types `t` | 14 of 14 gave `t` and `ESC[2~`, no words | 14 of 14 pasted | [before](traces/letter-before.txt), [after](traces/letter-after.txt) |
| Left Shift switches layouts | 8 of 8 gave `ESC[2~` | 8 of 8 pasted | [before](traces/switch-before.txt), [after](traces/switch-after.txt) |
| Stock US layout, IBus answers 45 ms late | 10 of 10 gave `ESC[2~`, twice | 10 of 10 pasted, twice | [before](traces/delay45-before.txt), [after](traces/delay45-after.txt) (first run) |
| Stock US layout, one busy CPU, Python driver | 4 of 56 lost Shift | 0 of 56 | |
| Stock US layout, idle | pasted | 8 of 8 pasted, still with the left Shift | [after](traces/us-after.txt) |

The first investigation's own findings held: its recorder probe fails the same way,
its terminal table passes `verify.py`, and its artificial remap was right about the
letter. Its Muffin lab had no IBus route, which is where a stock layout loses Shift.

## The lab

Use only disposable roots, never a real session.

**Native**, in `lab/native/`. `prepare.sh ROOT` turns a root folder with Cinnamon, a
kernel and systemd into the computer. `boot.sh ROOT IMAGE SHARE` starts it in QEMU.
Copy `vmtrial.sh`, `verdict.py`, `slow-ibus.sh`, `layout.sh`, `toggle.sh`,
`bind-native.sh` (as `bind.sh`) and `lab/target.py` to SHARE. `buildlab.sh CHECKOUT
TARGET OUT` builds a VOCO test binary that pastes through `desktop_paste`
(`lab_paste.rs`); put it in the computer's `/lab`.

- `trial.sh` runs one trial. `delays.sh`, `layouts.sh`, `loads.sh` and `c66.sh` run
  the tables above.
- `chords.sh` presses a shortcut during pastes, `holds.sh` keeps it down, and
  `remap.sh` puts keyd in between.

**Nested**, in `lab/`: `restart.sh`, `trial.sh`, `gesture.sh`, `pin.sh`, `chord.py`.
`gesture.sh` has the added wait, so don't use it to judge lost pastes. It needs the
`lab_paste.rs` of f96254d1.

## Good next steps

Sergio decides each merge. Nobody writes to the reporter until he says so.

1. **#469** goes first. It clears the dependency audit that stops Frontend Checks on
   #468 and #470. Then both branches need master merged in, so that the later steps run.
2. **#468**: remove its second commit, the code guide pin, before the squash merge. The
   pin names a commit that only that branch has, and the guide's tests then fail.
3. **#470 needs a fresh review.** The independent review read f96254d1. Start with
   `paste_keymap.rs`, the wait for the app's read in `virtual_keyboard.rs` and
   `selection_owner.rs`, and the shortcut editor in `ControlPanel.tsx`.
4. **A test build of all three together**, tried on a real Mint computer. The preview on
   `test/467-mint-preview` holds #468 alone, so its pastes still fail.
5. **The first investigation** is only on `investigate/467-mint-wayland`. Give it its own
   pull request before that branch goes, because this page links to it. It merges cleanly
   with #470.
6. **The code guide.** After #468 and #470 are on master, pin it to that commit and add
   the Cinnamon exception.
