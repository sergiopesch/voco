"""Validate the saved preview's key reports, VTE events and microphone checks offline."""

import ast
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRIALS = ["default-1", "switch-1", "remap-1", "caps-1", "nocaps-1", "caps-2",
          "nocaps-2", "caps-3", "stocklock-1"]


def check(condition, name):
    if not condition:
        raise ValueError(f"Unexpected result in {name}")


def trial(name):
    right = name.startswith(("remap-", "switch-"))
    locked = name.startswith("caps-")
    shift = 54 if right else 42
    file = (HERE / (name + ".txt")).read_text()
    before, after = file.split("VTE events\n")
    sent = [(int(k), int(v)) for _, k, v in re.findall(
        r"^([0-9.]+) (\d+) ([01])$", before, re.M)]
    check(len(sent) and len(sent) % 4 == 0, name)
    n = len(sent) // 4
    check(sent == [(shift, 1), (110, 1), (110, 0), (shift, 0)] * n, name)
    states = list(map(int, re.findall(r"key-press-event 118 Insert (\d+)", after)))
    check(len(states) == n, name)
    check([i for i, state in enumerate(states) if not state & 1] ==
          ([0] if locked else []), name)
    if locked:
        check("key-press-event 50 Caps_Lock 2" in after and states[0] == 2, name)
    if name.startswith("stocklock-"):
        check(all(state & 2 for state in states), name)
    payload = bytearray()
    for raw, literal in re.findall(r" pty (\w+) (b.*)", after):
        check(ast.literal_eval(literal) == bytes.fromhex(raw), name)
        payload.extend(bytes.fromhex(raw))
    check(bool(payload) and payload.count(b"\x1b") == int(locked), name)
    check(payload.startswith(b"\x1b[2~") == locked, name)
    check("focus-out-event" not in after, name)
    print(name, "Shift", shift, "Insert states", states, bytes(payload))


if __name__ == "__main__":
    for label in TRIALS:
        trial(label)
    mic = (HERE / "microphones.txt").read_text()
    for source in ["2ch_mic", "echo.monitor", "voco_fixture"]:
        check(re.search(
            rf"Default Source: {re.escape(source)}\n\[\]\n"
            r"\[\(\d+, 's16le 2ch 44100Hz', False\)\]\n\[\]\n"
            rf"PASS: preview, {re.escape(source)}, installed toggle, test source verified, stream closed",
            mic), source)
    print("All three isolated PipeWire sources passed")
