# Combined Mint preview

The [test source](https://github.com/sergiopesch/voco/commit/f0e2cf82c2ba9cf1772a7098b2f1a8c1a6a11a14) combines #470 at 52f86cfa with the lockfile in #469 at c71592a1 and the microphone changes in #468 at 551666fd. It excludes the branch-only code guide pin. The [build](https://github.com/sergiopesch/voco/actions/runs/52811886479) produced an unsigned amd64 test package for extraction alongside an existing VOCO 2026.0.82 Debian installation. The [artifact](https://github.com/sergiopesch/voco/actions/runs/52811886479/artifacts/18267340660) expires on 13 January 2027. It shares settings and history with the installed application. Use a test account and a terminal running a harmless input sink, never a shell prompt.

| File | SHA-256 |
| --- | --- |
| ZIP | `f99a9ddb777cc1b0b792e95d49ec147cd9fc0bd11c29fd7c44a009cb06b91409` |
| Debian package | `b29425d32a6dbdec78a6d3ee13efd6a54f7f8d00376530abf8c09e5d4e661112` |
| Extracted executable | `d5f6eeeb4e7e5cee8eea2e9df278182aa2ac02f6bf76a9a26038a67415968489` |

The [full Frontend Checks job](https://github.com/sergiopesch/voco/actions/runs/52812350179/job/163477064085) passed on that same source, including the dependency audit, branding regression, GNOME companion, browser delivery, application delivery, IBus, GTK/WebKit and native Wayland. The job definition matches the repository's CI except for the pinned checkout. This separate job does not update any PR's checks.

We verified the local combined tree's tracked files against the build source before testing. The audit reported zero vulnerabilities. TypeScript, lint, npm test (including 461 Vitest tests), 100 native callback cases under sanitizers, nine guide tests and Rust across all targets with update-helper (631 passed, 12 ignored) succeeded.

See also the [delayed terminal experiment](delayed/README.md) with the same build and a competing reader.

## Package checks

Run `python3 check.py` here for the offline replay. The data are from private containers with networking off, no sound hardware and no physical input devices. The tests use the installed VOCO speech runtime, its `voco --toggle` command, the downloaded executable and the repository fixture `tests/fixtures/speech/84-121123-0000.wav`.

- **Microphone.** On headless Weston with PipeWire 1.0.5, the initial fixture without /dev/uinput failed before recording. A traced repeat showed “Dictation setup incomplete”. With a regular placeholder file satisfying the desktop access check, all [three microphone names](microphones.txt) opened the expected source at 44.1 kHz stereo, then closed it. Each test confirmed no active VOCO recording stream before and after. These checks test capture only.
- **Terminal.** The second fixture used Debian 13, Muffin 6.8.9 with its matching default plugin, nested Wayland on a private Xvfb, XWayland, xclip 0.13-4, xkb-data 2.42-1, libxkbcommon 1.7.0 and VTE 0.80.1. The test file standing in for /dev/uinput recorded the executable's actual event stream. A relay forwarded only evdev codes 42, 54 and 110 through XTEST into that private server. The GTK VTE target had a pseudoterminal and no shell. This exercises the packaged app, with simulated input hardware and no IBus delay. It is not a physical Mint login.
- **What was measured.** Each file below starts with timestamps, evdev codes and key transitions, followed by VTE's key events, modifier state and exact terminal bytes. Speech recognition and chunk boundaries varied. The assertions check the gesture and terminal escape bytes, not transcription accuracy. No real user speech or clipboard data were used.

| Setting at start | Trials | Observed first Insert |
| --- | --- | --- |
| Stock US | [1](default-1.txt) | Left Shift held |
| Left Shift switches layouts | [1](switch-1.txt) | Right Shift held |
| Synthetic left Shift types t | [1](remap-1.txt) | Right Shift held |
| US, shift:both_capslock_cancel, Caps Lock off | [1](nocaps-1.txt), [2](nocaps-2.txt) | Left Shift held |
| US, shift:both_capslock_cancel, Caps Lock on | [1](caps-1.txt), [2](caps-2.txt), [3](caps-3.txt) | Caps Lock without Shift, then ESC [ 2 ~ |
| Stock US, Caps Lock on | [1](stocklock-1.txt) | Both Shift and Caps Lock held |

To repeat the differential test in a disposable session, select the US layout and enable the XKB option `shift:both_capslock_cancel`. Start with Caps Lock off, dictate into an empty terminal input sink, then turn Caps Lock on immediately before the next dictation. Repeat three times, re-enabling the lock each time. Remove the option and repeat with Caps Lock on. Check the first Insert and the final Caps Lock state. The [offline XKB probe](../keymap/README.md) isolates the same effect without desktop input. This option has never been confirmed on the reporter's machine.
