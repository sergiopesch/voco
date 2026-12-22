#!/usr/bin/env python3
"""A person presses x while VOCO fixes by keys, in a real browser field.

    VOCO_FIX_FIELDS="firefox-textarea" dbus-run-session -- python3 keys-meanwhile.py TEST_BINARY

Each try starts scripts/test-fix-text-browsers.py's field anew, with a dictation
in it, and presses x once: `between` runs of keys at a random moment of the fix,
or `within` one, after a random key event, where Shift or Control may be down.
Where words were lost, it then presses Ctrl+Z, at most eight times.
Prints one JSON line for each try. Synthetic text only.

VOCO_SPACE=0 leaves out the space a dictation ends with. VOCO_TRIES is the tries of each kind (default 20) and VOCO_SEED the random seed.
"""
import collections
import importlib.util
import json
import os
import random
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("browsers", SCRIPTS / "test-fix-text-browsers.py")
browsers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(browsers)
from gi.repository import GLib  # noqa: E402

os.environ["VOCO_FIX_KEYS"] = "1"
# x comes during the fix itself, not while the person still speaks.
os.environ["VOCO_FIX_SPEAK_MS"] = "0"
import fix_text_session  # noqa: E402
fix_text_session.SPEAK_MS = "0"
# As VOCO types it, with a space at its end; "0" leaves that out.
if os.environ.get("VOCO_SPACE", "1") == "1":
    browsers.PASTED, browsers.FIXED = browsers.PASTED + " ", browsers.FIXED + " "
TRIES = int(os.environ.get("VOCO_TRIES", "20"))
chance = random.Random(int(os.environ.get("VOCO_SEED", "1")))
X, FIX_SECONDS, FIX_EVENTS = 45, 2, 110
plans = [(kind, chance.uniform(0, FIX_SECONDS) if kind == "between" else chance.randrange(FIX_EVENTS))
         for kind in ("between", "within") for _ in range(TRIES)]
counts = collections.Counter()


def verdict(outcome, start, end):
    """What the person is told against what the field holds."""
    # A capital one where Shift was down.
    start, end = (text.replace("\xa0", " ").strip("\n") for text in (start, end))
    typed = end.replace("x", "").replace("X", "")
    fixed, kept = typed == start.replace(browsers.PASTED, browsers.FIXED), typed == start
    if outcome == "changed":
        return "right" if fixed else "WRONG, reported as right"
    text = "fixed" if fixed else "as it was" if kept else "text lost"
    return f"{'not sure' if outcome == 'uncertain' else outcome}, {text}"


def web_fix(result, kind, state, before, after, expected, outcome, keyboard, x_env, *_more):
    how, when = plans[int(result["case"])]
    browsers.pump(0.3)
    start = state()
    if start["text"].replace("\xa0", " ").strip("\n") != before + browsers.PASTED or not start["focused"]:
        return {**result, "setup": True, "error": f"not as set up: {start}"}
    press, events = type(keyboard).key, [0, 0]

    def key(code, down):
        press(keyboard, code, down)
        events[0] += 1
        if how == "within" and events[0] == when + 1:
            events[1] = events[0]
            press(keyboard, X, True)
            press(keyboard, X, False)

    def now():
        events[1] = events[0] or 1
        press(keyboard, X, True)
        press(keyboard, X, False)
        return False
    keyboard.key = key
    try:
        timer = GLib.timeout_add(int(when * 1000), now) if how == "between" else None
        report = browsers.run_fix(keyboard, x_env, browsers.PASTED)
        if timer and not events[1]:
            GLib.source_remove(timer)
    finally:
        del keyboard.key
    browsers.pump(0.5)
    end = state()
    got = report.get("outcome", {})
    said = verdict(got.get("outcome"), start["text"], end["text"]) if events[1] else "x never came"
    counts[how, said] += 1
    undone = None
    if said.endswith("text lost") or said.startswith("WRONG"):
        # The person presses Ctrl+Z until the words stand there again.
        plain = lambda: state()["text"].replace("\xa0", " ").strip("\n")
        whole = (start["text"].replace("\xa0", " ").strip("\n"),
                 before + browsers.FIXED)
        for undone in range(1, 9):
            keyboard.hold(29, [44])
            browsers.pump(0.2)
            if plain() in whole:
                break
        else:
            undone = "never"
        counts["undo after " + how, f"{said}: {'never' if undone == 'never' else 'whole again'}"] += 1
    print("TRY", json.dumps({"field": result["field"], "x": how, "at": when, "events": events, "verdict": said,
                             "reason": got.get("reason") or got.get("detail"), "text": end["text"], "undone": undone},
                            ensure_ascii=False), flush=True)
    return {**result, "passed": not said.startswith("WRONG")}


browsers.web_fix = web_fix
browsers.CASES.clear()
browsers.CASES.update({str(index): ("Dear Sam, ", None, "", "changed") for index in range(len(plans))})
browsers.show = browsers.save = lambda *_args: None
try:
    browsers.main()
finally:
    for (how, said), count in sorted(counts.items()):
        print("COUNT", how, said, count)
