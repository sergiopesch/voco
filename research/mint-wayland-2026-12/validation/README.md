# Independent validation of the Mint Wayland investigation · 30 December 2026

[Issue #467](https://github.com/sergiopesch/voco/issues/467) · [Microphone, #468](https://github.com/sergiopesch/voco/pull/468) · [Fixes, #470](https://github.com/sergiopesch/voco/pull/470) · [First investigation](../README.md)

This is for whoever works on the issue next. It says what was reproduced, what
was fixed, what was ruled out and what is still unknown. All text is synthetic.
There were three rounds. The second and third each answered an independent review of
#470 and correct what came before: read [What the third round
changed](#what-the-third-round-changed) and [the second](#what-the-second-round-changed)
before quoting an older number.

## Where each problem stands

| Problem | State | Cause |
| --- | --- | --- |
| Microphone doesn't start | #468, merged. The reporter confirmed it. | **Confirmed.** PipeWire opened the wrong input by name |
| The shortcut box takes no keys | Fixed in #470 | **Confirmed.** The field came back without the keyboard |
| `^[[2~` in place of words | Fixed in #470 | **Confirmed as a mechanism** on native Cinnamon 6.8: Shift was up before Cinnamon delivered Insert. That it is the reporter's cause is likely, not proven |
| A paste refused after 5 s | Fixed in #470 | **Confirmed there:** `wl-copy` never finished, so VOCO stopped. 7 of 638 copies, 0 of 429 with the new copy |
| A paste whose keys never arrive | Not seen again, not explained | **Unknown.** 1 of 110 in the nested lab. See [below](#the-dropped-paste) |
| The `t` before `^[[2~`, 14 times out of 14 | Reproduced and handled where the layout causes it | **Plausible only.** Nobody has seen the reporter's keymap |

## The `t` is not settled

The reporter saw 14 pastes, each a `t` and then a plain Insert, with no words.
Two halves need explaining.

- **The plain Insert** needs nothing unusual. A stock US layout on Cinnamon 6.8
  gives it with the old code: 22 of 25 pastes on a busy computer with IBus, 6 of 50
  with Fcitx 5, and 10 of 10 where the input method takes 45 ms a
  key. On an idle computer it gave none in 65. Caps Lock on, with the option that makes
  Shift cancel it, gives it on the first paste.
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

## The whole app, end to end

VOCO's released 2026.0.82 package on native Cinnamon 6.8.7 Wayland with the stock US layout and Cinnamon's
own IBus, and the same package with #470's build in place of its executable (19f66c3f).
Recorded speech from `tests/fixtures/speech` plays into a virtual microphone. VOCO
records it, recognizes it, copies and pastes it into a terminal or a text field. A
dictation counts when the window got exactly the text the speech model gave, and the
space after it.

| Dictations that arrived whole | 2026.0.82 | #470 |
| --- | --- | --- |
| Short phrase, terminal | 0 of 6 | 6 of 6 |
| Six seconds, terminal | 0 of 5 | 5 of 5 |
| Six seconds, text field | 0 of 4 | 4 of 4 |
| Terminal that asks 175 ms late | 0 of 5 | 5 of 5 |
| That, and another program that reads first | 0 of 5 | 5 of 5 |
| Started and stopped with real Super+X presses | 0 of 12 | 12 of 12 |
| Input method takes 45 ms a key | 0 of 5 | 5 of 5 |
| `shift:both_capslock_cancel`, Caps Lock off | 0 of 3 | 3 of 3 |
| That option, Caps Lock on | 0 of 1 | Not started: "Dictation setup incomplete", with the reason. Caps Lock stays on |

The released app printed `^[[2~` in place of most words, 142 times in 42 terminal
dictations. That is the reporter's symptom without the `t`, on a stock layout, with nothing
added to slow it down but the emulated computer itself. [Traces](native/app/).

- **A stop key can be missed**, before and after #470. A Super+X pressed while VOCO holds
  Shift is Super+Shift+X to the desktop, which starts nothing, and the terminal gets an
  `X`. It happened once in 12 dictations with 2026.0.82 and once in 17 with #470; that run is
  [kept](native/app/superx-missed-stop-final.txt) and not in the table, since the presses
  after it did the opposite of what the test meant. Where Super+Shift+X is bound as
  well, a press under Shift counts: 3 of 3, against 0 of 3 without, and [12 of 12
  dictations](native/app/superx-both-final.txt) with both bound. VOCO's shortcut help now
  says to assign the key with Shift too.
- **What is not real here.** The processor is emulated and too slow for the speech model,
  so the model runs beside it, at full speed, over a pipe. Longer recordings, up to 15
  seconds, sometimes ended early because recognition fell behind or the emulated sound card dropped
  sound; VOCO stopped them itself, with both versions, and those early tries are not in the table.
- The speech library of 2026.0.82 doesn't load with the `libsentencepiece0` 0.2.3 of
  Ubuntu 26.10, which this lab computer runs and VOCO doesn't support yet. The model
  beside it uses 24.04's. That has nothing to do with #467.

## What the third round changed

The [second review](https://github.com/sergiopesch/voco/tree/review/470-mint-wayland/research/mint-wayland-2026-12/review)
read 52f86cfa. All three of its findings are real, and #470 fixes them.

- **A read says nothing about who read.** Another program that read PRIMARY first let
  the next copy go out at once. A terminal that read later then pasted that text twice
  and lost its own. A read now only lets Shift up. The next copy waits until 300 ms after
  Insert. The review's probe on the new code: the late reader got its own text in 18 of 18
  competing trials, against 1 of 18 ([first](native/review/selection-1.csv),
  [second](native/review/selection-2.csv)).
- **The Shift check left out Caps Lock.** With `shift:both_capslock_cancel`, both Shift
  keys release Caps Lock while it is on and leave a plain Insert. In the xkeyboard-config
  of Ubuntu 24.04 `shift:breaks_caps` does the same. VOCO now tries every key with Caps Lock and Num Lock
  on too, reads the keyboards' lights to know which are on, and refuses while no key
  pastes. The review's sweep finds [no accepted gesture that
  misses](native/review/keymap-probe.txt), against 4 of 5,356.
- **Apply could save a shortcut that a recording covered.** It does nothing now until the
  recording ends.

A test of our own then found one more. A program that reads PRIMARY before the terminal
also lets Shift up before the terminal has its Insert. Shift now stays down for at least
60 ms after Insert, whatever read. In the table, `early` is the third round without that
minimum and `final` is with it.

| Native Cinnamon 6.8.7 | master | early | final |
| --- | --- | --- | --- |
| Idle, IBus | | | 25 of 25 |
| 8 busy processes, IBus | 3 of 25, 22 plain Inserts | | 25 of 25 |
| Input method, 150 ms a key | | 15 of 15 | 15 of 15 |
| Input method 45 ms, and a program that reads PRIMARY once a second | | 14 of 15 | 15 of 15 |
| The same, ten times a second | | 12 of 15 | 14 of 15 |
| Input method 150 ms, and that program once a second | | 15 of 15 | |
| The same, ten times a second | | 14 of 15 | **6 of 15** |
| Super+T or Alt+T during pastes, commands run | | 43 of 44 | 44 of 44 |
| Idle, Fcitx 5 | | 25 of 25 | |
| No pause, Fcitx 5 | | 40 of 40 | |
| No pause, Fcitx 5, and that program ten times a second | | 40 of 40 | |
| `shift:both_capslock_cancel`, Caps Lock off | 10 of 10 | 10 of 10 | |
| That option, Caps Lock on | 8 of 10, and Caps Lock went off | 10 of 10 refused, nothing sent, Caps Lock still on | |
| Caps Lock on, no option | | 10 of 10 | |

Every loss in this table was a plain Insert. The two versions differ only in how long Shift stays, so
the layout rows hold for both. The [traces](native/review/) have every run but six
meant for a slow input method that turned out not to be running.

**The review's slow terminal.** The review lost the end of 5 of 5 dictations with a
terminal that asks for the text 175 ms after Shift+Insert, while another program reads
PRIMARY first. `lab/target.py` now has that terminal, and `lab/native/late.sh` runs it on
native Cinnamon, ten back-to-back pastes a trial. The emulated computer copies more
slowly than the review's, so 175 ms alone doesn't fail there. 290 ms does.

| The terminal asks after | Other program | c7abc9c2 | final |
| --- | --- | --- | --- |
| 175 ms | no | 10 of 10 | 60 of 60 |
| 175 ms | reads first | 10 of 10 | 60 of 60 |
| 290 ms | no | 60 of 60 | 60 of 60 |
| 290 ms | reads first | **38 of 60** | 58 of 60 |

A text counts when it arrives exactly once. Final's one failure is the first paste of a trial,
where the second text came twice. The whole gesture took 331 ms there, against about 160 ms, so the keys
most likely reached the window late and the terminal asked more than 300 ms after VOCO's
Insert. That is the limit below. [Traces](native/late/).

**When another read does harm.** One read by another program at a set time after each Insert,
with VOCO's IBus engine taking 45 or 150 ms a key ([traces](native/offsets/)):

| Read after Insert, ms | 45 ms a key | 150 ms a key |
| --- | --- | --- |
| About 110 to 150 | 14 of 15 | **0 of 15** |
| About 200 to 300 | 15 of 15 | 13 of 15 |
| 360 and later | 15 of 15 | 15 of 15 |

So it takes both: a program that reads before the input method has passed Insert on, and an
input method that takes longer than the 60 ms. One of the two losses in the middle row had
no keys at all, at the start of its run. Holding Shift for a fixed time long enough for 150 ms a key would
make everyone's stop key miss more often, so this stays a limit.

**Corrections to the second round**

- The busy runs (`busy-*`, `busy-2-*`, `early-busy-*`) ran with **Fcitx 5** on, left over
  from the Fcitx trial, not with IBus. That is why VOCO's input method couldn't be set.
- The archived tally of stock layouts counted the US layout three times: 1,628 keymaps,
  1,626 of them left. The right count is 1,626 and 1,624. The [new
  list](native/review/stock-layouts-by-lock.txt) has every lock state.
- "None is refused" holds for the layouts in `evdev.lst`. The review also swept
  `evdev.extras` and found `apl(dyalog)`, which has no Insert key at all. Refusing is
  right there: the paste would type another symbol.
- At 1200 ms a key, "every paste is lost" hid the worse half. Five texts never came and the
  other five came 120 times in all.

**Left as it is**

- A program that reads PRIMARY can still let Shift up too early when the input method is
  slow as well. Final holds Shift at least as long as early, so its lower count at 150 ms is most
  likely chance in when the program read.
  xclip doesn't say who read. Telling the two apart would take a clipboard helper of
  VOCO's own that looks at the reader's window.
- An app that reads later than 300 ms after Insert can still paste the next text.
- GNOME uses the same xclip reads and still lets the next copy go at once. That is what
  VOCO ships today, and this pull request doesn't touch it. It deserves its own issue.
- A keyboard without a Caps Lock light counts as off.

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
| 8 busy processes on 4 processors, Fcitx 5 on | 21 of 25, 4 plain Inserts | 25 of 25 | 25 of 25 |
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
- `busy-2-*` was meant to run with VOCO's input method on. Setting it failed, because
  Fcitx 5 was still on, so it counts as a repeat of `busy-*`.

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
  layouts, and they use the right one. Four more, the two options above in both
  settings, are refused while Caps Lock is on.
- Unit tests cover Shift keys that hold Control, Shift and Super, a lock or nothing;
  both keys reassigned; each key Shift in one layout only; and Insert reassigned.
- A keymap doesn't say which of its layouts is in use, so a key must pass in all of
  them. That can refuse a layout pair that would have worked. No stock pair tried
  is refused with the locks off.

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
- Input methods slower than 300 ms a key. At 1200 ms pastes are lost and
  others come many times.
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
- `review.sh`, `readers.sh`, `reader-ime.sh`, `caps.sh` and `late.sh` run the third round's.
- `chords.sh` presses a shortcut during pastes, `holds.sh` keeps it down, and
  `remap.sh` puts keyd in between.

**The whole app**, in `lab/app/`: put these beside the native scripts, `app.sh`,
`dictate.sh`, `far_worker.py`, `bridge.py` and the recordings in SHARE. `near_worker.py`
runs the package's own speech worker outside the lab computer. `e2e.sh` runs one row, and
`keysay.sh` one with real key presses. Turn off Cinnamon's idle lock first: VOCO rightly
types nothing behind it.

**Nested**, in `lab/`: `restart.sh`, `trial.sh`, `gesture.sh`, `pin.sh`, `chord.py`.
`gesture.sh` has the added wait, so don't use it to judge lost pastes. It needs the
`lab_paste.rs` of f96254d1.

## Good next steps

Sergio decides each merge. Nobody writes to the reporter until he says so.

1. **#469, #468 and #471** are merged, and #470 has master merged in.
2. **#470**: check the third round's three fixes. The second review's probes need two small
   edits to run on the new code: `paste_shift` takes the locks, and `settle_from` takes
   whether the desktop is Cinnamon.
3. **A new test build with #470's latest code.** The second review's build is from 52f86cfa,
   before these fixes, all of which the full app has now run with here. Try it on a real Mint computer.
4. **The code guide.** After #470 is on master, pin it to that commit and add
   the Cinnamon exception.
