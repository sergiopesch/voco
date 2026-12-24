#!/usr/bin/env python3
"""What each field shows of a selection made with keys.

Runs scripts/test-fix-text-browsers.py's fields with its fix replaced by the
chords named in CHORDS, and prints what each leaves on the primary selection and
the clipboard, and where the caret then is. CHORDS holds steps separated by
commas; a step is one run of chords joined by `+`, each with an optional count:
`up,up+copy+right,words*3+copy`. Synthetic text only.
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.argv = [sys.argv[0], "/bin/true"]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("browsers", SCRIPTS / "test-fix-text-browsers.py")
browsers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(browsers)

SHIFT, CONTROL = 42, 29
CHORDS = {"up": ([SHIFT], 104), "down": ([SHIFT], 109), "copy": ([CONTROL], 110), "right": ([], 106),
          "words": ([CONTROL, SHIFT], 105), "back": ([SHIFT], 105), "forth": ([SHIFT], 106)}
STEPS = os.environ.get("CHORDS", "up+copy+right,copy").split(",")
MARKER = "marker"


def put(env, selection):
    owner = subprocess.Popen(["xclip", "-selection", selection, "-in", "-quiet"], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    owner.stdin.write(MARKER.encode())
    owner.stdin.close()
    return owner


def get(env, selection):
    try:
        done = subprocess.run(["xclip", "-selection", selection, "-out"], capture_output=True, env=env, timeout=1)
        text = done.stdout.decode(errors="replace")
        return None if text == MARKER else text
    except subprocess.TimeoutExpired:
        return "no answer"


def explore(keyboard, x_env, *_args, **_kwargs):
    env = {**os.environ, **x_env}
    for step in STEPS:
        owners = [put(env, selection) for selection in ("primary", "clipboard")]
        time.sleep(0.12)
        for name in step.split("+"):
            name, _, times = name.partition("*")
            modifiers, key = CHORDS[name]
            for modifier in modifiers:
                keyboard.key(modifier, True)
            for _ in range(int(times or 1)):
                keyboard.key(key, True), keyboard.key(key, False)
            for modifier in reversed(modifiers):
                keyboard.key(modifier, False)
            time.sleep(0.001)
        time.sleep(0.25)
        browsers.pump(0.1)
        state = next(reversed(browsers.Pages.states.values()), {})
        print("STEP", json.dumps({"chords": step, "primary": get(env, "primary"), "clipboard": get(env, "clipboard"),
                                  "before the caret": state.get("before"), "collapsed": state.get("collapsed")},
                                 ensure_ascii=False), flush=True)
        for owner in owners:
            owner.terminate()
    return {"outcome": {"outcome": "refused", "reason": "explored"}}


browsers.run_fix = explore
browsers.main()
