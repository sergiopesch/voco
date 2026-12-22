#!/usr/bin/python3
"""Fixing text through GNOME's input method, without the accessibility bus.

    VOCO_FIX_SESSION=bare VOCO_FIX_FIELDS=... VOCO_FIX_CASES=... VOCO_FIX_REPORT=... \
        dbus-run-session -- /usr/bin/python3 research/fix-through-input-method-2026-12/measure.py

A measurement, not part of VOCO: it swaps the fix of
scripts/test-fix-text-browsers.py for one made by the Shell, and keeps that
harness's fields, cases and checks. Synthetic text only. The test-only Shell
extension reads `Main.inputMethod`, where GNOME Shell keeps the text around the
caret that the focused app sent it for input methods, and answers with one
deletion before the caret and one insertion there. VOCO's own companion runs in
the same place. The words of the fix are the harness's fixed ones.
"""
import importlib.util
import json
import os
import pathlib
import sys
import time

sys.argv = [sys.argv[0], "/bin/true"]
SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("browsers", SCRIPTS / "test-fix-text-browsers.py")
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
from gi.repository import GLib  # noqa: E402

# The probe is the harness's own, or its shared session module's.
session = harness if hasattr(harness, "PROBE_JS") else sys.modules["fix_text_session"]
session.PROBE_JS = session.PROBE_JS.replace("</interface>", """
<method name="Surrounding"><arg type="s" direction="out"/></method>
<method name="ReplaceBefore"><arg type="u" direction="in"/><arg type="s" direction="in"/></method></interface>""").replace(
    "StartingUp() {", """Surrounding() {
        const method = Main.inputMethod, [text, cursor, anchor] = method.getSurroundingText();
        return JSON.stringify({text, cursor, anchor, purpose: method._purpose, focus: Boolean(method.currentFocus)});
    }
    ReplaceBefore(count, text) {
        const method = Main.inputMethod;
        // Always up to the caret: Mutter adds the offset and the length as
        // unsigned numbers, and a range that ends before the caret reads past
        // the text and crashes the Shell (field agent's run, GNOME Shell 46).
        if (count)
            method.delete_surrounding(-count, count);
        method.commit(text);
    }
    StartingUp() {""", 1)
PASSWORD, TERMINAL = 8, 10  # IBus.InputPurpose


def surrounding():
    return json.loads(harness.probe("Surrounding", None, "(s)")[0])


def plain(text):
    return text.replace("\u00a0", " ")


def fix(keyboard, _x_env, pasted=harness.PASTED, _heard=None):
    started = time.monotonic()

    def report(outcome, **more):
        return {"outcome": {"outcome": outcome, **more}, "ms": round((time.monotonic() - started) * 1000)}
    # An app may send its text only with its next key: a lone Shift, one of the
    # two keys VOCO's keyboards have.
    keyboard.tap(keyboard.SHIFT)
    time.sleep(0.05)
    now = surrounding()
    if not now["focus"] or now["text"] is None:
        return report("refused", reason="notShared")
    if now["purpose"] == PASSWORD:
        return report("refused", reason="password")
    if now["purpose"] == TERMINAL:
        return report("refused", reason="terminal")
    if now["cursor"] != now["anchor"]:
        return report("refused", reason="selection")
    text, caret = now["text"], now["cursor"]
    if not plain(text[:caret]).endswith(pasted):
        return report("refused", reason="moved")
    fixed = harness.FIXED if pasted == harness.PASTED else harness.PASTED
    same = len(os.path.commonprefix([pasted, fixed]))
    same = pasted.rfind(" ", 0, same + 1) + 1
    count = len(pasted) - same
    harness.probe("ReplaceBefore", GLib.Variant("(us)", (count, fixed[same:])))
    before = plain(text[:caret - count]) + fixed[same:]
    want = before + plain(text[caret:])
    for nudge in range(12):
        time.sleep(0.05)
        now = surrounding()
        read = plain(now["text"] or "")
        # Monaco's buffer for input methods keeps old text after the new; its
        # file and what is typed next are right.
        if read.startswith(want) and now["cursor"] == now["anchor"] == len(before):
            return report("changed", method="inputMethod", nudges=nudge, **({"tail": len(read) - len(want)} if read != want else {}))
        # Firefox answers the change with the text it knew before it. GTK sends
        # it once more after an insertion, and Firefox makes none of an empty one.
        harness.probe("ReplaceBefore", GLib.Variant("(us)", (0, "")))
    return report("uncertain")


harness.run_fix = fix
harness.main()
