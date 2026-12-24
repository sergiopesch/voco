---
name: verify
description: Prove a VOCO change in the running app or a real field, not only in unit tests. Use before calling a change to capture, recognition, typing, shortcuts, fixing text, the window, settings or packages done.
---

# Verify a change in VOCO

Pick the row for what you changed, run it, and look at what it recorded: the
words in the field, the notification, the screenshot. Every suite here runs in a
private session with synthetic or public speech, never in anyone's login.
[Testing](../../../docs/testing/README.md) describes each in full.

Times are from one 4-core container and only say what to expect; the first
build of `app` or the test binary adds one to two minutes.

## Which check proves it

| You changed | Prove it with | Time | Needs |
| --- | --- | --- | --- |
| React only, or a text in the window | The [renderer suite](../../../docs/testing/README.md#renderer-suites) for that screen; look at its screenshots | 10 to 45 s | Playwright's Chromium |
| Capture, recognition, delivery, Stop | `scripts/test-native-desktop.sh`, case `delivery`, and the case for the moment you changed | 15 s a case | app, speech |
| The lock, held keys, the web process, the launcher | The same script's `lock`, `lockers`, `screensaver`, `modifier-hold`, `held-command`, `web-process`, `launcher` or `autostart` case | not timed | app, speech |
| How a fix reads or changes a field | `scripts/test-fix-text*.py` for that app ([fix suites](../../../docs/testing/README.md#fix-suites)): one field first, then every field you may have touched | 1 min a field, 7 min for all of GTK | test binary, GNOME Shell |
| How a fix hears, decides, or is pressed | The `fix` case on X11, and the fix suite on GNOME or Sway | 1.5 to 2 min each | app, speech |
| A shortcut on KDE Plasma, or one pressed as VOCO types | The fix suite with `VOCO_DELIVERY_PLATFORM=kwin`, and with `VOCO_FIX_RACE=20` on X11 and GNOME | 1 min a field, 3 min | app; `VOCO_FIX_RECOGNIZER=scripted` needs no speech |
| **Fix text in more apps** | `scripts/test-text-sharing.sh`, then a Firefox field with `VOCO_FIX_SESSION=enabled` | 1 s, 2 min | test binary, dconf |
| The GNOME companion | `scripts/test-gnome-panel.sh` and `node --test scripts/test-panel-model.mjs` | 2 min | GNOME Shell |
| The snap's typing or shortcut | `scripts/test-gnome-portals.sh` | not timed | GNOME Shell 50, test binary |
| Anything on Hyprland, or in a whole login of another desktop | `scripts/test-fix-login.sh` in a virtual machine's login ([fix suites](../../../docs/testing/README.md#fix-suites)) | 3 to 6 min a field without KVM | app, a throwaway machine |
| The clipboard on Plasma, Hyprland or Sway | `scripts/test-fix-text-native.py` with `VOCO_FIX_CASES=pieces`, also with `VOCO_FIX_STUTTER=400,300` | 1 min a field | test binary, `VOCO_UINPUT_SHIM` or a throwaway machine |
| Sway's keyboard | `scripts/test-sway-keyboard.sh` | not timed | sway, wev, xkbcli |
| The worker, My words, spelling | `scripts/check-speech.sh`, with `--against` a release's tag to compare. Recognition is deterministic there, so any changed word is real | 6 min, about twice with `--against` | speech |
| Network, update check, worker sandbox | `scripts/check-privacy.sh`; [Security](../../../docs/security/README.md#release-check) says what it must show | 6 min | podman or docker, a release build, speech |
| A state machine with a TLA+ model | `scripts/check-specs.sh` | not timed | Java, `VOCO_TLA_TOOLS` |
| glib or another vendored crate | `python3 scripts/verify-glib-backport.py`, and `scripts/test-glib-variant.py --output` a new folder | 20 s | crates Cargo has fetched |
| The installer or packages | `npm run verify:devops` | 40 s | nothing |

Before that, the checks in [AGENTS.md](../../../AGENTS.md#validation): types and
lint take 5 s, `npm test` 15 s, Clippy and all Rust tests about three
minutes from nothing and seconds for one module after that.

## How to run them

```bash
# app: the debug build with the interface inside. A plain debug build looks for
# a development server and never starts.
npm --workspace @voco/desktop run build:frontend
cargo build --locked --features custom-protocol --bin voco \
  --manifest-path apps/desktop/src-tauri/Cargo.toml
APP=$PWD/apps/desktop/src-tauri/target/debug/voco

# speech: the pinned model and runtime, downloaded into runtime/speech/. Another
# checkout that has them serves too: VOCO_TEST_SPEECH_RUNTIME=/path/runtime/speech
scripts/provision-ci-speech.sh

# Dictate, or fix, in the real app on X11.
VOCO_NATIVE_DEPS=/usr VOCO_NATIVE_APP_BINARY=$APP VOCO_NATIVE_APP_CASE=fix \
  VOCO_NATIVE_EVIDENCE_DIR=$(mktemp -d)/fix scripts/test-native-desktop.sh

# The same through the companion on GNOME, or VOCO_DELIVERY_PLATFORM=sway.
VOCO_DELIVERY_PLATFORM=gnome-wayland VOCO_DELIVERY_SUITE=fix \
  VOCO_NATIVE_APP_BINARY=$APP VOCO_DELIVERY_EVIDENCE_DIR=$(mktemp -d)/fix \
  scripts/test-application-delivery.sh

# test binary: its path, for the fix, text-sharing and portal suites.
cargo test --locked --lib --no-run --manifest-path apps/desktop/src-tauri/Cargo.toml
```

## When the machine is in the way

- `rustc … is not supported`: the default toolchain is another one. Use
  `cargo +<rust-version of Cargo.toml>`.
- `cannot import name '_gi'`: `/usr/bin/python3` isn't the distribution's own
  Python, for which python3-gi is built. In a container, run the command where it
  is, changing nothing outside it:
  `unshare -m sh -c 'mount --bind /usr/bin/python3.12 /usr/bin/python3 && exec …'`.
- `Executable doesn't exist … chromium`: `npx playwright install chromium`, or
  record the renderer suites as unavailable where its download is blocked.
- A run that times out on a busy machine: run it alone before you believe it, and
  say you did. Run one desktop suite or build at a time on four cores.
- `target/` grows by gigabytes; `CARGO_PROFILE_DEV_DEBUG=0` and
  `CARGO_PROFILE_TEST_DEBUG=0` keep it small.

## What a container can't show

A real login and its session bus, a physical microphone or keyboard, evdev and
`/dev/uinput`, a snap under snapd, suspend, GNOME versions it doesn't have, and
how a person speaks. Say so in the report, and leave those to the
[manual acceptance](../../../docs/testing/README.md#manual-acceptance) check.

## Report

Say what you ran, on which system and session, how many of how many trials
passed, first runs included, and what refused, failed or couldn't run. A safe
refusal is a refusal, not a pass. Keep evidence folders out of the repository.
