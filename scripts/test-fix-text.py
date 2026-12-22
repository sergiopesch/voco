#!/usr/bin/python3
"""Fixing text in real GTK fields, in a headless GNOME Shell on Wayland.

    dbus-run-session -- /usr/bin/python3 scripts/test-fix-text.py TEST_BINARY

TEST_BINARY is the desktop crate's library test binary (cargo test --lib
--no-run). For each field and case, the harness opens a synthetic window with
one focused field, pastes the text there as VOCO does, with Shift+Insert,
runs the binary's ignored `fix_in_a_real_field` test, which makes one fix
through fix_field.rs, and reads the field back. Meanwhile a case may type, turn
to another window or stop the app. Synthetic text only. VOCO_FIX_FIELDS and
VOCO_FIX_CASES name some of them, VOCO_FIX_REPEATS runs all of them again, and
a failure ends with its report and a non-zero exit.
"""
import json
import os
import random
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fix_text_session import (  # noqa: E402
    DISPLAY, FIXED, GTK_FIELDS, HEARD, PASTED, GnomeWayland, Unprepared, active, chosen, focused_field, gtk_field,
    ours, private, probe, pump, run_fix, text_of, type_text,
)
from gi.repository import Atspi, GLib  # noqa: E402


WEBKIT = r"""
import sys, gi
gi.require_version("Gtk", "3.0"); gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2
window = Gtk.Window(title="voco-fix-field"); window.set_default_size(700, 300)
view = WebKit2.WebView(); window.add(view); window.connect("destroy", Gtk.main_quit)
def loaded(view, event):
    if event == WebKit2.LoadEvent.FINISHED:
        view.grab_focus()
        view.evaluate_javascript("document.querySelector('textarea, input').focus()", -1, None, None, None, None, None)
view.connect("load-changed", loaded)
view.load_html("<input type=password>" if sys.argv[1] == "password" else
               "<textarea style='width:90%;height:200px'></textarea>", "about:blank")
window.show_all(); Gtk.main()
"""


def launch(field, env):
    """The field's window, which the probe activates by its process."""
    if field.startswith("webkit-"):
        command = ["/usr/bin/python3.12", "-c", WEBKIT, field.split("-")[1]]
    elif field in ("gedit", "gnome-text-editor"):
        command = [field, "--new-window"] if field == "gedit" else [field, "--standalone", "--new-window"]
    else:
        return gtk_field(*field.split("-"), env, PASTED)
    return subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


SAM = "Dear Sam, "
# Lines of 44 characters before the dictation in the long case.
LONG = int(os.environ.get("VOCO_FIX_LONG", "4500"))

# name: (text before the paste, what happens, expected outcome or refusal,
#        and (pasted, heard, fixed) where they aren't the ones above)
CASES_ALL = {
    "fixes": (SAM, None, "changed"),
    "after-a-line": ("Hello\n", None, "changed"),
    "accented": ("Café rendez-vous: ", None, "changed"),
    "combining": ("Cafe\u0301 rendez-vous: ", None, "changed",
                  ("we meet at the cafe\u0301 on Friday", "at the pier on", "we meet at the pier on Friday")),
    "right-to-left": ("שלום דן, ", None, "changed",
                      ("נפגש ליד החוף ביום שישי", "ליד המזח ביום", "נפגש ליד המזח ביום שישי")),
    "no-break-space": ("Dear\u00a0Sam,\u00a0", None, "changed",
                       ("meet me at the\u00a0beach on Friday", HEARD, "meet me at the\u00a0pier on Friday")),
    # The words before the dictation read the same: only the dictation's change.
    "said-twice": (PASTED + ". " + PASTED + ". ", None, "changed"),
    "long": ("All work and no play makes for a long page.\n" * LONG, None, "changed"),
    "removes": (SAM, None, "changed", ("meet me at at the pier on Friday", "me at the pier", FIXED)),
    "adds": (SAM, None, "changed", ("meet me at the pier on Friday", "at the old pier on",
                                    "meet me at the old pier on Friday")),
    "repeats": (SAM, None, "changed", ("meet me and say no", "say no no", "meet me and say no no")),
    "selection": (SAM, "select", "selection"),
    "caret-moved": (SAM, "caret", "moved"),
    "typed-after": (SAM, "type", "moved"),
    # The person is in another window, whose field holds other words.
    "other-window": (SAM, "other", "moved"),
    # They turn to it, or type, between VOCO's copy and its keys.
    "turned-away": (SAM, "turn", "notActiveWindow"),
    "typed-meanwhile": (SAM, "type-meanwhile", "moved"),
    # Or while they speak, after VOCO has found the field.
    "turned-speaking": (SAM, "turn-speaking", "moved"),
    "typed-speaking": (SAM, "type-speaking", "moved"),
    # They type on from some moment of the fix, another each time: any outcome,
    # but never a lost or misplaced word.
    "typing-through": (SAM, "keep-typing", None),
    # The app is stopped as VOCO looks for its field, or before the keys.
    "app-stopped": (SAM, "stop", "noAnswer"),
    "app-stopped-meanwhile": (SAM, "stop-meanwhile", "unreadable"),
    # Fixed, undone with one Ctrl+Z, and fixed again: VOCO's record is of the fix.
    "undone": (SAM, "undo", None),
    "emoji-before": ("Hi 🙂 ", None, None),
}
CASES = {name: CASES_ALL[name] for name in chosen("VOCO_FIX_CASES", CASES_ALL)}
FIELDS = chosen("VOCO_FIX_FIELDS", [*GTK_FIELDS, "gedit", "gnome-text-editor", "webkit-textarea", "webkit-password"],
                "3-entry 3-textview 4-entry 4-textview gedit gnome-text-editor webkit-textarea "
                "3-password 4-hidden 4-passwordentry webkit-password "
                "3-readonly 3-readonlyentry 4-readonly 4-readonlyentry 3-rewriting".split())
# Fields VOCO never changes take one case each: the refusal, or, where the app
# rewrites the text, no claim that it is as asked.
ALWAYS = {"password": "password", "passwordentry": "password", "readonly": "readOnly", "readonlyentry": "readOnly",
          "rewriting": "uncertain",
          # GTK 4 reports an entry that hides its text as any other, so VOCO
          # can't tell it is a password's: only its password entry says so.
          "hidden": "changed"}
ENTRIES = ("3-entry", "4-entry")
# Only a paste has a copy to do something during: EditableText changes at once.
PASTE_ONLY = ("turned-away", "typed-meanwhile", "app-stopped-meanwhile")
PASTED_INTO = ("webkit-textarea",)
# GTK 3 has no undo.
NO_UNDO = ("3-entry", "3-textview")


def kind(field):
    return field.partition("-")[2]


def applies(field, case):
    if kind(field) in ALWAYS:
        return case == "fixes"
    return not ((case in PASTE_ONLY and field not in PASTED_INTO) or (case == "undone" and field in NO_UNDO))


def run_case(field_name, name, case, keyboard, x_env):
    env = {**os.environ, "WAYLAND_DISPLAY": DISPLAY, "GDK_BACKEND": "wayland"}
    unprepared = 0
    while True:
        apps = []
        result = {"field": field_name, "case": name, "unprepared": unprepared}
        try:
            return attempt(apps, env, result, case, keyboard, x_env)
        except Unprepared:
            unprepared += 1
            if unprepared == 3:
                result["error"] = "the field never held the case's text"
                return result
        except GLib.Error as error:
            result["error"] = error.message
            return result
        finally:
            for app in apps:
                stop_all(app.pid, signal.SIGCONT)
                app.terminate()
                try:
                    app.wait(5)
                except subprocess.TimeoutExpired:
                    app.kill()
            pump(0.3)


def activate(app):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if probe("ActivateWindow", GLib.Variant("(i)", (app.pid,)), "(b)")[0]:
                return
        except GLib.Error as error:
            if os.environ.get("VOCO_FIX_DEBUG"):
                print("activate:", error.message, file=sys.stderr)
        pump(0.2)


def open_field(field_name, apps, env, focusable=True):
    app = launch(field_name, env)
    apps.append(app)
    activate(app)
    field = focused_field(app.pid, editable=focusable)
    if field is None:
        raise Unprepared
    deadline = time.monotonic() + 5
    while not active(field) and time.monotonic() < deadline:
        pump(0.1)
    return app, field


def attempt(apps, env, result, case, keyboard, x_env):
    before, happens, outcome = case[:3]
    pasted, heard, fixed = case[3] if len(case) > 3 else (PASTED, HEARD, FIXED)
    name = result["field"]
    if name in ENTRIES:
        # One line, and at most 65,535 characters.
        before = before[-60000:].replace("\n", " ") if len(before) > 60000 else before
    always = ALWAYS.get(kind(name))
    read_only = always == "readOnly"
    other = other_field = None
    if happens in ("other", "turn", "turn-speaking"):
        other, other_field = open_field("3-entry", apps, env)
        type_text(keyboard, x_env, "another window", other_field, "another window")
    app, field = open_field(name, apps, env, focusable=not read_only)
    # As a person's dictation leaves it: pasted with VOCO's keys, then
    # changed with the keyboard where the case asks.
    if not read_only:
        # An editor that keeps one instance may open the last case's text.
        keyboard.hold(keyboard.CONTROL, [keyboard.A])
        keyboard.tap(keyboard.BACKSPACE)
        pump(0.2)
        # A single line takes the paste's line break as a space or a mark.
        plain = always is None and (name not in ENTRIES or "\n" not in before)
        type_text(keyboard, x_env, before + pasted, field, before + pasted if plain else None)
    if happens == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif happens == "caret":
        keyboard.hold(None, [keyboard.LEFT] * 3)
    elif happens == "type":
        type_text(keyboard, x_env, " ok", field, before + pasted + " ok")
    elif happens == "other":
        activate(other)
    pump(0.3)
    start = text_of(field)
    meanwhile, typed = {}, [0]
    if happens == "turn":
        meanwhile["copied"] = lambda: activate(other)
    elif happens == "turn-speaking":
        meanwhile["speaking"] = lambda: activate(other)
    elif happens == "type-speaking":
        meanwhile["speaking"] = lambda: keyboard.tap(keyboard.X)
    elif happens == "type-meanwhile":
        meanwhile["copied"] = lambda: keyboard.tap(keyboard.X)
    elif happens == "keep-typing":
        begin = time.monotonic() + random.uniform(0, 0.25)
        def press():
            if time.monotonic() > begin and typed[0] < 40:
                keyboard.tap(keyboard.X)
                typed[0] += 1
        meanwhile["always"] = press
    elif happens == "stop":
        stop_all(app.pid)
    elif happens == "stop-meanwhile":
        meanwhile["copied"] = lambda: stop_all(app.pid)
    if happens == "undo":
        first = run_fix(keyboard, x_env, pasted, heard)
        if first.get("outcome", {}).get("outcome") != "changed":
            result["error"] = f"the first fix didn't change it: {first}"
            return result
        keyboard.hold(keyboard.CONTROL, [keyboard.Z])
        pump(0.4)
        start = result["undone"] = text_of(field)
        report = run_fix(keyboard, x_env, fixed, "at the old pier on")
    else:
        report = run_fix(keyboard, x_env, pasted, heard, meanwhile)
    if happens in ("stop", "stop-meanwhile"):
        stop_all(app.pid, signal.SIGCONT)
        pump(0.5)
    pump(0.3)
    end = text_of(field)
    result.update(report=report, before=start[-120:], after=end[-120:])
    said = report.get("outcome", {})
    got, reason = said.get("outcome"), said.get("reason")
    if other_field is not None and text_of(other_field) != "another window":
        result["error"] = "the other window's text changed"
    elif always == "changed":
        result["passed"] = (got == "changed" and end == before + fixed) or (
            (got, reason) == ("refused", "password") and end == start)
    elif always == "uncertain":
        result["passed"] = got == "uncertain"
    elif always:
        # VOCO never changes such a field, whatever the case.
        result["passed"] = (got, reason) == ("refused", always) and end == start
    elif happens == "keep-typing":
        letters = "x" * typed[0]
        whole = {"changed": [before + fixed + letters], "refused": [before + pasted + letters],
                 "uncertain": [before + fixed + letters, before + pasted + letters]}
        result["passed"] = end in whole.get(got, [])
        result["typed"] = typed[0]
        if got == "uncertain" and name in PASTED_INTO:
            # Keys can fall beside the new word before VOCO has seen it land
            # and moved the caret back: a few, and none of them or of the
            # text around lost.
            beside = re.fullmatch(re.escape(before + "meet me at the ") + "(x*)pier(x*) on Friday(x*)", end)
            result["passed"] = result["passed"] or bool(
                beside and len("".join(beside.groups())) == typed[0] and len(beside[1] + beside[2]) <= 5)
    elif happens == "undo":
        # Where Ctrl+Z took something back, the text is no longer what VOCO's
        # record says; where it did nothing, it is, and the next fix works.
        result["passed"] = ((got, reason) == ("refused", "moved") and end == start != before + fixed) or (
            got == "changed" and start == before + fixed and end == before + "meet me at the old pier on Friday")
    elif outcome is None:
        # Either a sure change or no change at all: never damage.
        result["passed"] = (got == "changed" and end == before + fixed) or (got == "refused" and end == start)
    elif outcome == "changed":
        # The text before the paste as the field shows it, whatever it made of it.
        result["passed"] = got == "changed" and end == start[:len(start) - len(pasted)] + fixed
    else:
        after = start + "x" if happens in ("type-meanwhile", "type-speaking") else start
        result["passed"] = (got, reason) == ("refused", outcome) and end == after
    return result


def stop_all(pid, what=signal.SIGSTOP):
    """The app and its children: WebKit's page answers from a process of its own."""
    for entry in os.listdir("/proc"):
        if entry.isdigit() and ours(int(entry), pid):
            try:
                os.kill(int(entry), what)
            except ProcessLookupError:
                pass


def main():
    with private(GnomeWayland) as session:
        Atspi.init()
        results = []
        for _ in range(int(os.environ.get("VOCO_FIX_REPEATS", "1"))):
            for field in FIELDS:
                for name, case in CASES.items():
                    if applies(field, name):
                        results.append(run_case(field, name, case, session.keyboard, session.x_env))
                        result = results[-1]
                        print("PASS" if result.get("passed") else "FAIL", result["field"], result["case"],
                              json.dumps(result.get("error") or result.get("report"), ensure_ascii=False),
                              *([f"undone to {result['undone']!r}"] if "undone" in result else []), flush=True)
    failed = [r for r in results if not r.get("passed")]
    # A case without a wanted outcome passes by a change or by a refusal.
    refused = [r for r in results if r.get("passed") and CASES[r["case"]][2] is None and kind(r["field"]) not in ALWAYS
               and r["report"]["outcome"]["outcome"] != "changed"]
    if not results:
        sys.exit("None of these cases applies to these fields: nothing ran")
    print(f"{len(results) - len(failed) - len(refused)} of {len(results)} passed; "
          f"{len(refused)} changed nothing where a fix was possible, untouched; {len(failed)} failed; "
          f"{sum(r['unprepared'] for r in results)} setups were repeated")
    if failed:
        print(json.dumps(failed, indent=1, ensure_ascii=False))
    sys.exit(1 if failed else 0)


main()
