#!/usr/bin/env python3
"""What a person does while VOCO fixes by keys, in a real browser field.

    VOCO_FIX_FIELDS="firefox-textarea" dbus-run-session -- python3 meanwhile.py TEST_BINARY

Each try starts scripts/test-fix-text-browsers.py's field anew, with a dictation
in it, and does one thing once, as VOCO_KINDS says:

- `between`: presses x at a random moment of the fix.
- `after`: presses x right after one of VOCO's runs of keys, each in turn, while
  what it selected still is.
- `within`: presses x after a random key event within a run, where Shift or
  Control may be down. Only this harness's keyboard lets a key in there: VOCO's
  send each run as one piece (chord_keys.rs).
- `click`: clicks at the start of the text at a random moment.
- `none`: nothing.

Where words were lost, it then presses Ctrl+Z, at most eight times. Prints one
JSON line for each try, and the count of each verdict. Synthetic text only.

VOCO_SPACE=0 leaves out the space a dictation ends with. VOCO_AFTER is text
after the caret. VOCO_TRIES is the tries of each kind (default 20) and VOCO_SEED
the random seed. This follows ../fix-through-keys-2026-12/keys-meanwhile.py,
which waited for ever for a rich field in Firefox: innerText leaves out the last
space there, so the field never looked set up.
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
X, FIX_SECONDS, FIX_EVENTS, FIX_RUNS = 45, 2, 110, 12
KINDS = os.environ.get("VOCO_KINDS", "between after").split()
AFTER = os.environ.get("VOCO_AFTER", "")
MOMENTS = {"between": lambda _: chance.uniform(0, FIX_SECONDS), "click": lambda _: chance.uniform(0, FIX_SECONDS),
           "within": lambda _: chance.randrange(FIX_EVENTS), "after": lambda index: index % FIX_RUNS,
           "none": lambda _: 0}
plans = [(kind, MOMENTS[kind](index)) for kind in KINDS for index in range(TRIES)]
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


def shown(state, kind):
    """The field's text, with its last space: innerText leaves that out where it
    isn't drawn, as in Firefox."""
    text = state["text"].replace("\xa0", " ").strip("\n")
    all_of_it = state.get("before", "").replace("\xa0", " ")
    return all_of_it if kind in ("contenteditable", "paragraphs") and all_of_it.rstrip() == text.rstrip() else text


def click_at_the_start(keyboard):
    """In the field's first line, by relative steps from the screen's corner."""
    def move(x, y):
        keyboard.session("NotifyPointerMotionRelative", GLib.Variant("(dd)", (x, y)))
    move(-3000.0, -3000.0)
    for _ in range(6):
        move(*(step / 6 for step in CLICK))
    for pressed in (True, False):
        keyboard.session("NotifyPointerButton", GLib.Variant("(ib)", (272, pressed)))


CLICK = tuple(float(at) for at in os.environ.get("VOCO_CLICK", "12,140").split(","))


def web_fix(result, kind, state, before, after, expected, outcome, keyboard, x_env, *_more):
    how, when = plans[int(result["case"])]
    browsers.pump(0.3)
    start = state()
    whole = before + browsers.PASTED + AFTER
    if shown(start, kind) != whole and shown(start, kind).rstrip() != whole.rstrip() or not start["focused"]:
        print("SETUP", json.dumps(start, ensure_ascii=False), flush=True)
        return {**result, "setup": True, "error": f"not as set up: {start}"}
    # Its last space may only be seen once the fix is over.
    begun = {**start, "text": whole}
    press, events, runs = type(keyboard).key, [0, 0], [0]

    def key(code, down):
        press(keyboard, code, down)
        events[0] += 1
        if how == "within" and events[0] == when + 1:
            events[1] = events[0]
            press(keyboard, X, True)
            press(keyboard, X, False)

    def now():
        events[1] = events[0] or 1
        if how == "click":
            click_at_the_start(keyboard)
        else:
            press(keyboard, X, True)
            press(keyboard, X, False)
        return False

    def run(send):
        def sent(*args):
            send(*args)
            if how == "after" and runs[0] == when:
                now()
            runs[0] += 1
        return sent
    if how == "none":
        events[1] = 1
    keyboard.key, keyboard.chords, keyboard.paste = key, run(keyboard.chords), run(keyboard.paste)
    try:
        timer = GLib.timeout_add(int(when * 1000), now) if how in ("between", "click") else None
        report = browsers.run_fix(keyboard, x_env, browsers.PASTED)
        if timer and not events[1]:
            GLib.source_remove(timer)
    finally:
        del keyboard.key, keyboard.chords, keyboard.paste
    browsers.pump(0.5)
    end = state()
    got = report.get("outcome", {})
    # After a click the caret isn't at the end, so whether the last space is
    # still there can't be seen in a rich field: it counts as there.
    text = shown(end, kind) if how != "click" else end["text"].rstrip("\n")
    fine = [begun["text"], begun["text"].replace(browsers.PASTED, browsers.FIXED)]
    if text not in fine and text.replace("x", "").rstrip() in [each.rstrip() for each in fine]:
        # Whether the last space is gone shows by what is typed after it.
        browsers.type_text(keyboard, x_env, "|") if how != "click" else None
        browsers.pump(0.3)
        text = shown(state(), kind).replace("|", "", 1) if how != "click" else text + " "
    said = verdict(got.get("outcome"), begun["text"], text) if events[1] else "it never came"
    counts[how, said] += 1
    undone = None
    if said.endswith("text lost") or said.startswith("WRONG"):
        # The person presses Ctrl+Z until the words stand there again.
        plain = lambda: shown(state(), kind).rstrip()
        whole = tuple(each.rstrip() for each in fine)
        for undone in range(1, 9):
            keyboard.hold(29, [44])
            browsers.pump(0.2)
            if plain() in whole:
                break
        else:
            undone = "never"
        counts["undo after " + how, f"{said}: {'never' if undone == 'never' else 'whole again'}"] += 1
    print("TRY", json.dumps({"field": result["field"], "x": how, "at": when, "events": events, "verdict": said,
                             "reason": got.get("reason") or got.get("detail"), "ms": report.get("ms"), "text": text, "undone": undone},
                            ensure_ascii=False), flush=True)
    return {**result, "passed": not said.startswith("WRONG")}


browsers.web_fix = web_fix
browsers.CASES.clear()
browsers.AFTER = AFTER
browsers.CASES.update({str(index): ("Dear Sam, ", "inside" if AFTER else None, "", "changed") for index in range(len(plans))})
browsers.show = browsers.save = lambda *_args: None
try:
    browsers.main()
finally:
    for (how, said), count in sorted(counts.items()):
        print("COUNT", how, said, count)
