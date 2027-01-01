#!/usr/bin/env bash
# VOCO's keyboard and its copies in Sway (wayland_keyboard.rs,
# wayland_selection.rs) against a real Sway, headless: no desktop session,
# microphone or input device. A second keyboard, with a full keymap of two
# layouts, holds Super while VOCO's sends its paste gesture three times. wev,
# the client with the keyboard focus, must be told Super is down
# before, and must then receive Shift, Insert and their releases under Shift
# alone each time, with those symbols and nothing else. Then VOCO holds a copy
# itself: wl-paste must get all of it from both selections, and VOCO must learn
# of both reads and of wl-copy's copy in its place. At last foot, a terminal that
# pastes from the copy its keys came with, hangs while the person stops: it must
# get every word once it goes on, and both selections must still have the last
# copy once VOCO is gone.
#
# Needs sway, wev, foot with a font, xkbcli (libxkbcommon-tools), wl-clipboard,
# dbus-run-session and cargo. The evidence folder VOCO_SWAY_EVIDENCE_DIR, when
# set, keeps the compositor's and the clients' logs.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TEST=wayland_keyboard::tests::a_real_compositor_gives_the_keyboard_and_takes_the_gesture
COPY_TEST=wayland_selection::tests::a_real_compositor_lets_voco_hold_its_copy
STOP_TEST=insertion::tests::a_terminal_that_hangs_past_stop_gets_every_word_and_the_last_outlive_voco
for tool in sway swaymsg wev foot xkbcli wl-copy wl-paste dbus-run-session stdbuf cargo python3; do
  command -v "$tool" > /dev/null || { echo "test-sway-keyboard: $tool is not installed" >&2; exit 1; }
done

run=$(mktemp -d)
finish() {
  status=$?
  kill "${wev_pid:-}" "${foot_pid:-}" "${sway_pid:-}" 2> /dev/null || true
  if [[ -n ${VOCO_SWAY_EVIDENCE_DIR:-} ]]; then
    mkdir -p "$VOCO_SWAY_EVIDENCE_DIR"
    cp "$run"/*.log "$VOCO_SWAY_EVIDENCE_DIR/" 2> /dev/null || true
  fi
  rm -rf "$run"
  exit "$status"
}
trap finish EXIT
mkdir -m 700 "$run/runtime"
export XDG_RUNTIME_DIR=$run/runtime
export WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman
unset WAYLAND_DISPLAY DISPLAY SWAYSOCK

# The test binary first, so the compositor waits for nothing.
(cd "$ROOT/apps/desktop/src-tauri" && cargo test --locked --lib --features update-helper --no-run)

xkbcli compile-keymap --layout us,de > "$run/keymap.xkb"
printf 'xwayland disable\n' > "$run/sway.conf"
sway -c "$run/sway.conf" > "$run/sway.log" 2>&1 &
sway_pid=$!
for _ in $(seq 1 100); do
  display=$(find "$run/runtime" -maxdepth 1 -name 'wayland-*' ! -name '*.lock' -printf '%f\n' | head -1)
  [[ -n $display ]] && break
  kill -0 "$sway_pid" 2> /dev/null || { cat "$run/sway.log" >&2; echo "test-sway-keyboard: Sway didn't start" >&2; exit 1; }
  sleep 0.1
done
[[ -n ${display:-} ]] || { cat "$run/sway.log" >&2; echo "test-sway-keyboard: Sway opened no display" >&2; exit 1; }
export WAYLAND_DISPLAY=$display
SWAYSOCK=$(find "$run/runtime" -maxdepth 1 -name 'sway-ipc.*.sock' | head -1)
export SWAYSOCK

stdbuf -oL -eL wev > "$run/wev.log" 2>&1 &
wev_pid=$!
# The seat has no keyboard yet, so the client learns of its focus only from
# its window: Sway's tree names it focused and its surface is activated.
focused() {
  swaymsg -t get_tree 2> /dev/null | grep -q '"focused": true' && grep -q 'activated' "$run/wev.log"
}
for _ in $(seq 1 100); do
  focused && break
  sleep 0.1
done
focused || { cat "$run/wev.log" >&2; echo "test-sway-keyboard: the client's window never got the focus" >&2; exit 1; }

real_sway() {
  (cd "$ROOT/apps/desktop/src-tauri" &&
    VOCO_TEST_KEYMAP="$run/keymap.xkb" dbus-run-session -- cargo test --locked --lib --features update-helper -- --ignored --exact "$1") 2>&1 | tee "$run/$2.log"
  grep -q "^test $1 \.\.\. ok$" "$run/$2.log" || { echo "test-sway-keyboard: $1 didn't run" >&2; exit 1; }
}
real_sway "$TEST" test
sleep 0.5

python3 - "$run/wev.log" << 'PY'
import re
import sys

# wev prints each wl_keyboard event on a line, with its details on the lines after.
events = []
lines = open(sys.argv[1], errors="replace").read().splitlines()
for index, line in enumerate(lines):
    after = "\n".join(lines[index + 1:index + 4])
    key = re.search(r"wl_keyboard\] key: .*state: (\d)", line)
    if key:
        symbol = re.search(r"sym: (\S+)", after)
        events.append(("key", symbol.group(1) if symbol else "?", int(key.group(1))))
    elif re.search(r"wl_keyboard\] modifiers:", line):
        depressed = re.search(r"depressed: ([0-9a-f]{8})", after)
        events.append(("modifiers", int(depressed.group(1), 16)))

SUPER, SHIFT = 0x40, 0x01
gesture = [("key", "Shift_L", 1), ("modifiers", SHIFT), ("key", "Insert", 1),
           ("key", "Insert", 0), ("key", "Shift_L", 0), ("modifiers", 0)]
def fail(reason):
    for event in events:
        print("  ", event)
    raise SystemExit(f"test-sway-keyboard: {reason}")

# The client binds the keyboard once the seat has one, with Super already
# down: it learns of it from the modifiers, not from a key event.
if ("modifiers", SUPER) not in events:
    fail("the client was never told the other keyboard holds Super")
start = events.index(("modifiers", SUPER))
shifts = [index for index, event in enumerate(events) if event == ("key", "Shift_L", 1)]
if len(shifts) != 3 or shifts[0] < start:
    fail(f"expected three gestures after Super went down, found {len(shifts)}")
for index in shifts:
    if events[index:index + len(gesture)] != gesture:
        fail(f"a gesture arrived as {events[index:index + len(gesture)]}")
    # Sway names the keyboard's own modifiers, none, before its first key.
    if events[index - 1] != ("modifiers", 0):
        fail(f"the gesture's Shift arrived after {events[index - 1]}")
typed = events[shifts[0]:shifts[-1] + len(gesture)]
extra = [event for event in typed if event not in gesture]
if extra:
    fail(f"between the gestures the client also received {extra}")
if any(event[0] == "modifiers" and event[1] & SUPER for event in typed):
    fail("Super reached the client under VOCO's keys")
print(f"test-sway-keyboard: 3 of 3 gestures arrived as Shift+Insert under Shift alone "
      f"while another keyboard held Super ({len(events)} keyboard events)")
PY
real_sway "$COPY_TEST" copy

# foot writes what it is given to a file, as it comes.
kill "$wev_pid"
wait "$wev_pid" 2> /dev/null || true
: > "$run/typed"
export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=sway VOCO_FIXTURE_TYPED=$run/typed
foot sh -c 'stty raw -echo; exec cat > "$VOCO_FIXTURE_TYPED"' > "$run/foot.log" 2>&1 &
foot_pid=$!
for _ in $(seq 1 100); do
  swaymsg -t get_tree 2> /dev/null | grep -q '"app_id": "foot"' && break
  sleep 0.1
done
swaymsg -t get_tree | grep -q '"app_id": "foot"' || { cat "$run/foot.log" >&2; echo "test-sway-keyboard: foot opened no window" >&2; exit 1; }
VOCO_FIXTURE_BUSY_APP=$foot_pid real_sway "$STOP_TEST" stop
for selection in -- --primary; do
  left=$(timeout 5 wl-paste --no-newline "$selection" || true)
  [[ $left == " three and four" ]] || { echo "test-sway-keyboard: without VOCO the clipboard ($selection) has '$left'" >&2; exit 1; }
done
errors=$(grep -c '\[ERROR\]' "$run/sway.log" || true)
[[ $errors == 0 ]] || { grep '\[ERROR\]' "$run/sway.log" >&2; echo "test-sway-keyboard: Sway logged $errors error(s)" >&2; exit 1; }
echo "test-sway-keyboard: passed on $(sway --version 2>&1)"
