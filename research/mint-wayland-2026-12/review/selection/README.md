# Selection timing under competing requests

At `52f86cfaf5e9a36a544acaf8d56282ad411458fd` an xclip request count has no requester identity. A second program can satisfy both the Cinnamon Shift hold and the next-copy check while the intended client still needs the old selection. The conditional failure requires overlapping requests and a prompt next copy. This test cannot establish whether those conditions occurred on the reporter's machine.

## Scope

The probe uses the revision's full `selection_owner.rs`, process launcher and extracted gesture, pause, paste transaction, read and settle functions. It replaces key emission with timestamps and substitutes two key labels for evdev values. It omits the session checks and treats helper warnings as failures. It uses real xclip owners and readers in a private Xvfb server. The manager and recipient are scripted clients. The two Xvfb runs omit Muffin and XWayland. None of these selection probes use a terminal or VOCO's speech pipeline. No key events are sent. It tests the selection protocol and timing logic in isolation.

In each trial except `no_owner`, the first copy claims both selections with A. Except in `late_manager` and `no_manager`, the program models the expected manager by reading CLIPBOARD in the before-paste callback, before the simulated Insert. The callback runs after the normal manager wait has expired. The delayed target asks for PRIMARY at +175 ms, or CLIPBOARD in `clipboard` and `no_manager`. The competing reader, when present, starts at +5 ms. These are requested offsets. Process startup and scheduling affect actual times. As soon as the normal settle logic permits another copy, the probe starts claiming both selections with B. That models a second chunk ready to send, with no additional queue or application delay.

All milliseconds in `results.csv` are relative to Insert down except `settle_ms`, which measures the extra wait. `hold_signal` is the result of the hold callback, `release_ms` marks simulated Shift up, `transaction_read` is the paste metric and `next_copy_ms` marks the start of the next copy. Reader cells show the returned fixture and completion time. A dash means no reader. `no_read` has a manager and no target. `no_owner` measures the timing when the owner callback returns None immediately and the transaction is unobserved. It does not execute wl-copy or claim selections.

## Captured outcomes

| Cases | Three trials per case |
| --- | --- |
| `primary`, `clipboard`, `pre_insert_primary`, `targets` | A in all 12. The extra PRIMARY read before Insert and the later PRIMARY format list query do not release Shift early. |
| `other_primary` | The extra PRIMARY content request released Shift at 26–78 ms. The delayed target received B in all three. |
| `other_clipboard` | The extra CLIPBOARD request released Shift at 72–141 ms. The target received B twice and A once. The start of a copy does not guarantee ownership by the time another client asks. |
| `timestamp` | A PRIMARY TIMESTAMP query returned fixture A on this xclip build and advanced the request counter. The target received B in all three. |
| `late_manager` | The first CLIPBOARD request after Insert was discounted. PRIMARY ended the hold, the transaction stayed unobserved, and the extra wait was 150 ms. All three targets received A. |
| `no_manager` | The only CLIPBOARD reader got A but Shift remained down for 1000–1006 ms. The transaction stayed unobserved with at least 150 ms extra wait. |
| `no_read` | Shift remained down for 1000–1001 ms. The transaction reported no read and no extra wait. |
| `no_owner` | Simulated Shift release at 72–73 ms followed by 150 ms extra wait. |

A [second run](replay.csv) from an independent build gave A in the same 12 controls and B in all 9 competing cases. Across the [first run](results.csv) and replay, 24 of 24 controls received A and 17 of 18 competing cases received B. These are deliberately scheduled races, not field failure rates.

The count is a signal that xclip served a request. The code at `selection_owner.rs:285–348` cannot identify the reader. At `virtual_keyboard.rs:136–159` that signal can shorten the hold. At `insertion.rs:1301–1351` a pre-Insert CLIPBOARD request enables read classification, and at `insertion.rs:481–492` a classified read lets the next copy proceed immediately. Results depend on the event order. The trials demonstrate the possibility of misattribution, without estimating its frequency in actual use.

## Additional test through Muffin and XWayland

The [third run](muffin.csv) used the same isolated [preview lab](../preview/README.md) after the nine dictations had finished. The X server for this probe was Muffin's XWayland display. The normal manager ran without the scripted CLIPBOARD read. The controls all returned A (12/12). Competing readers yielded B in 9/9 delayed targets. The xclip version was Debian 0.13-4. Simulated Shift came up between 24 and 74 ms in the competing cases. This confirms the same ordering is possible through the bridge. It does not show that a particular application on Mint will make the extra request.

The optional `--nested-lab` argument runs those seven cases three times. Use it **only in the disposable nested test container** with the simulated regular file at /dev/uinput, no /dev/input devices, the lab's /h/muff68 script, DISPLAY=:0, WAYLAND_DISPLAY=wayland-0 and XAUTHORITY for the private XWayland server. It changes both selections. The separate Xvfb recipe below is sufficient for the two controlled runs.

## Reproduce on private Xvfb

Run from this directory on Linux with a checkout containing the pinned commit, Python 3, Cargo, Rust, Docker and a non-root user. Use an empty output directory. The only Cargo dependency is libc 0.2.183. The capture used Rust 1.99.0, Ubuntu 24.04, xclip 0.13-3 and Xvfb 2:21.1.12-1ubuntu1.9. The following container recipe installs the subset needed by the probe.

```sh
repo=$(git rev-parse --show-toplevel)
out=$(mktemp -d)
python3 assemble.py "$repo" "$out"
cargo build --manifest-path "$out/Cargo.toml" --target-dir "$out/target"
cp "$out/target/debug/probe" run.sh "$out/"
docker build -t voco-selection-probe - <<'IMAGE'
FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends xclip xvfb
IMAGE
docker run --rm --network none --read-only --tmpfs /tmp --shm-size 32m \
  --user "$(id -u):$(id -g)" -v "$out:/lab:ro" voco-selection-probe \
  sh /lab/run.sh >"$out/replay.csv"
cat "$out/replay.csv"
```
