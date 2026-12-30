# Linux Mint Cinnamon Wayland investigation · 30 December 2026

[Reporter’s follow-up](https://github.com/sergiopesch/voco/issues/467#issuecomment-8219986044) · [Microphone PR #468](https://github.com/sergiopesch/voco/pull/468) · [Issue process](../../docs/issue-process.md)

The reporter confirmed the microphone worked in the preview. They saw repeated
`t^[[2~` in a terminal, couldn't enter keys in VOCO's shortcut recorder and
successfully bound `voco --toggle` in Mint's keyboard settings.

**Start with the recorder.** Its lost focus is reproducible in the actual
renderer. For paste, we reproduced lost chunks under normal settings in a
nested compositor. Getting the exact leading `t` required an artificial keymap.
The reporter's terminal, keymap, Cinnamon version, attempted chord and focus
history are unknown. Keep the microphone work in #468 separate.

This research branch starts at [master 59a5eb20](https://github.com/sergiopesch/voco/commit/59a5eb20267c5e83487c6aa9721b560b87de6ef6).
Its paste and shortcut sources match [preview source efecdead](https://github.com/sergiopesch/voco/commit/efecdeadd7fb0958dc9a89ba58176e4563de3351).
The dictation trials used the unsigned microphone preview with the 2026.0.82
Debian runtime. The test package SHA-256 was
`47d65277b5c29bafe8724f779e99d6b31a41dca56afe468a22c3d737ad673a28`.
All traces below come from test fixtures. This branch contains no product changes.

## Check the evidence

Run from the repository root. The first command only reads the recorded data.
The second replays control bytes inside private Linux pseudoterminals. Neither
uses a live keyboard, microphone or clipboard.

```sh
study=research/mint-wayland-2026-12
python3 "$study/verify.py"
python3 "$study/terminal/echo.py"
```

For a live reproduction of the recorder, use Node 24 and the repository's
Playwright setup in a disposable Linux checkout. The probe opens VOCO's App
in headless Chromium with mocked native calls. The two runs differ in the
shortcut route before opening Settings.

```sh
npm ci
npx playwright install chromium
study=research/mint-wayland-2026-12
out=$(mktemp -d)
for route in desktop-binding evdev; do
  VOCO_RENDERER_EVIDENCE_DIR="$out/$route" node "$study/shortcut/reproduce.mjs" "$route"
done
```

The [probe](shortcut/reproduce.mjs) **asserts the original failure**. Success
means it observed zero saves and then one on retry. It may time out if the
editor no longer disappears or reappears. For a fix, write a separate test
asserting the desired behavior and leave the historical observations intact.

## 1. The recorder can look active after losing focus

1. Enter Settings. [App.tsx](../../apps/desktop/src/App.tsx#L639-L722)
   invalidates the previous diagnostics. Delay the next result. Choose
   **Shortcut → Change shortcut**. Focus is on the input.
2. Return a `desktop-binding` route. [shortcutPresentation.ts](../../apps/desktop/src/lib/shortcutPresentation.ts#L41-L55)
   hides the key name. [ControlPanel.tsx](../../apps/desktop/src/components/ControlPanel.tsx#L1026-L1056)
   replaces the input with a desktop summary. Focus falls to `BODY`.
3. Stall the next poll. The app polls every second and expires the last
   observation after two seconds. The input returns with “Press your
   shortcut…” still visible. Editing stayed true, so the [focus effect](../../apps/desktop/src/components/ControlPanel.tsx#L440-L444)
   didn't run on remount.
4. Press Ctrl+Alt+K. All three keydowns land on `BODY`. The input's
   [key handler](../../apps/desktop/src/components/ControlPanel.tsx#L647-L678)
   never sees them. **Record keys** explicitly focuses the field. The same
   keys now reach `INPUT` and request exactly one save.

[Chromium from evdev](shortcut/probe-1.jsonl) and [Chromium with the desktop binding already confirmed](shortcut/probe-2.jsonl)
show the same failure. A [WebKitGTK component trial](shortcut/transition.jsonl)
also reproduced it. The timing was supplied by the experiments. The screenshot
in the issue proves only that the prompt was visible.

**Check two other explanations separately.** In the [focused WebKit trial](shortcut/precise.jsonl),
five valid chords saved once each. F8, X, Shift+X, Super alone and Ctrl alone
left the prompt unchanged. The [parser](../../apps/desktop/src/components/ControlPanel.tsx#L145-L160)
expects Ctrl, Alt or Super plus a main key. Test immediate and delayed Super
chords since the first modifier can reach the previous control.

A saved choice may also lack a global listener. In the [Rust route replay](shortcut/routes.txt)
on simulated Cinnamon Wayland without an active IBus route, only Super+X,
Alt+D and Alt+Shift+D triggered the passive listener with a readable keyboard.
None triggered without one. Ctrl+Alt+K, Super+J and Ctrl+Alt+T parsed but
didn't trigger that listener. Cinnamon can independently run `voco --toggle`.
VOCO remembers seeing the command even if launched from a terminal. This
doesn't tell VOCO which keys Cinnamon bound. See [hotkey state](../../apps/desktop/src-tauri/src/hotkey_state.rs),
[readiness](../../apps/desktop/src-tauri/src/shortcut_readiness.rs#L118-L210),
[command binding](../../apps/desktop/src-tauri/src/command_binding.rs) and
[route selection](../../apps/desktop/src-tauri/src/lib.rs#L2300-L2325).

**Checks for a fix**

- During a diagnostics change, keep capture usable or visibly end it and clear
  native capture suppression. Never show an active recorder with focus elsewhere.
- Exercise the two transitions above, prompt diagnostics, unsupported keys,
  Escape, Tab, Cancel and switching sections. Avoid stealing focus after navigation.
- Assert one save per valid capture and test actual global activation separately.
  Preserve the working Cinnamon binding and existing permissions.

## 2. What the terminal receives

In the tested Cinnamon Wayland package path, VOCO [copies to CLIPBOARD and PRIMARY](../../apps/desktop/src-tauri/src/insertion.rs#L1038-L1076)
using `wl-copy`. With no desktop integration, the [paste route](../../apps/desktop/src-tauri/src/insertion.rs#L779-L806)
uses the [virtual keyboard](../../apps/desktop/src-tauri/src/virtual_keyboard.rs#L44-L98).
It sends Linux key codes 42 down, 110 down, 110 up, 42 up with nominal 12 ms gaps.
The device declares only Left Shift and Insert. Check the effective modifier
at the receiving window as well as the order of outgoing events.

| Condition in GNOME Terminal | Input bytes or payload | Canonical TTY echo |
| --- | --- | --- |
| Shift+Insert, PRIMARY has text | PRIMARY text | Text |
| Shift+Insert, only CLIPBOARD has text | None | None |
| Plain Insert, early Shift release or Left Shift used as layout switch | `1b 5b 32 7e` | `^[[2~` |
| Left Shift deliberately mapped to the letter t | `74 1b 5b 32 7e` | `t^[[2~` |

[VTE consumes Shift+Insert](https://github.com/GNOME/vte/blob/0.76.0/src/vte.cc#L5204-L5221)
even without PRIMARY. Plain Insert sends an escape sequence. With ECHOCTL,
the kernel echoes ESC as `^[`. The extra `t` is a separate byte. Bracketed
paste uses `ESC[200~` and `ESC[201~`. Stripping text in speech recognition
would leave this keyboard behavior untouched.

![Synthetic terminal controls showing five outcomes](terminal/terminal-comparison.png)

[112 observations](terminal/trial3.json) cover 128 gestures in GNOME Terminal
and xterm on Ubuntu 24.04 under private Xvfb, including canonical, raw,
bracketed and Bash modes. Bash rows record the Readline buffer. The diagnostic
supplied Ctrl+G after quoted-insert, accounting for the `07` in those rows.
The [TTY controls](terminal/tty-echo.json) isolate kernel echo.

Run `python3 research/mint-wayland-2026-12/terminal/xkb.py` with libxkbcommon
and xkb-data to compile local stock keymaps offline. Across [Ubuntu](terminal/xkb-noble.txt)
and [Debian](terminal/xkb-debian.txt), zero of 1,325 and 1,340 compiled
configurations respectively produced a leading `t`. The stock option
`grp:lshift_toggle` turned Left Shift into ISO_Next_Group and left Insert
unmodified. The scan varied layouts, variants, models and options individually.
Combinations remain untested. The artificial remap is only a positive control.

### Lost chunks with the default layout

[Outgoing keys, target events and final app traces](paste/dictations.json)
cover nine preview dictations with [public speech](../../tests/fixtures/speech/84-121123-0000.wav),
four paste attempts each. The [six VTE results](paste/measurements.json)
distinguish delivery from dispatch.

| Mapping | Insert presses received / issued | Shift active | Result |
| --- | --- | --- | --- |
| Default, three runs | 10/12 | 10 | Two complete sentences. The third retained only `r?` and a space. |
| Left Shift switches layouts | 4/4 | 0 | Four plain Insert sequences, no t |
| Artificial remap, two runs | 8/8 | 0 | Eight plain Insert sequences, seven preceded by t |

In three more trials the same GTK entry remained open. The default mapping
inserted the sentence. Neither changed mapping added text. All nine sessions
returned to idle. A successful dispatch cannot certify application delivery.

Without data-control, [wl-copy 2.2.1 uses a temporary focused surface](https://github.com/bugaevc/wl-clipboard/blob/v2.2.1/src/types/copy-action.c#L160-L173).
Each selection displaced focus. To separate this from speech, we sent
60 unique markers to a fresh GTK entry. [First 30](paste/compare.jsonl) ·
[Second 30](paste/repeat.jsonl) · [Final field](paste/final-field.txt)

| Method | Inserted once | Focus losses |
| --- | --- | --- |
| wl-copy for both selections, immediate paste | 18/20 | 40 |
| Same, with a 150 ms wait | 20/20 | 40 |
| xclip via XWayland | 20/20 | 0 |

For Q00Z and R07Z, focus returned about 25 and 7 ms after the relay issued
Insert. The target saw releases but no press. This explains a real loss mode
in the lab. It doesn't explain the leading letter. Neither a fixed sleep nor
a blanket switch to XWayland is validated by this small comparison.

### Reproduce and verify delivery

- Use a disposable, isolated session with synthetic selections. The receiving
  [GTK/VTE probe](paste/target.py) logs the contents and keys of its own window.
  From this directory, run `GDK_BACKEND=wayland python3 paste/target.py entry`
  or replace `entry` with `vte`. It needs GTK 3, Python GI and VTE 2.91.
  Never use a real shell as the paste target.
- Lab setup was Debian 13, nested Muffin 6.8.9 with matching plugin, VTE
  0.80.1, wl-clipboard 2.2.1 and virtual PipeWire input. The compositor ran
  under private Xvfb. A regular file stood in for /dev/uinput and a relay
  translated only 42 and 110 to XTEST 50 and 118 on that private display.
  No host display, input devices, audio or network were shared. This omits
  native libinput and a full Cinnamon login. The branch includes the receiving
  probe and observations. Supply the compositor and speech runtime separately.
- Focus the target before dictation. Toggle, play the fixture into the virtual
  input, toggle again and wait for idle. Compare emitted reports, focus,
  Insert modifier mask and actual PTY bytes or field contents. Repeat with
  default US and `us,gb` plus `grp:lshift_toggle`. Keep the artificial remap
  isolated. Exclude interrupted capture attempts from paste counts.
- For the speech-independent comparison, write each marker to CLIPBOARD then
  PRIMARY. Use Q00Z through Q29Z then R00Z through R29Z. For each set, rotate
  [wl-copy, xclip, wl-copy with wait] left one position after every triplet.
  Send Shift+Insert as above and observe for 340 ms per trial. Compare the
  final field with expected order, including duplicates and missing markers.
- Confirm on a disposable native Mint Wayland login with the current release,
  including a session without XWayland. Test both selections, a missing PRIMARY,
  slow helpers, a deliberate focus change, lock and session changes. Require
  no wrong-window insertion, blind retries or duplicated chunks. Keep the
  active-session checks. Add a failing regression test before changing delivery.

## Remaining evidence to request

If further clarification is needed, ask for the Cinnamon and terminal versions,
whether a blank GUI editor behaves differently, and whether physical left and
right Shift+Insert behave alike with VOCO stopped and harmless sample text
selected. For the recorder, ask which chord they tried, whether **Record keys**
changes the result and whether the saved keys work outside VOCO. No recording,
personal text or permission changes are needed. Follow the issue process
separately for each accepted fix.
