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
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

BINARY = sys.argv[1]
DISPLAY = os.environ.get("VOCO_FIX_DISPLAY", "voco-fix-test")

FIELD = r"""
import sys, gi
major, widget, text = sys.argv[1], sys.argv[2], sys.argv[3]
gi.require_version("Gtk", "4.0" if major == "4" else "3.0")
from gi.repository import GLib, Gtk
if widget == "passwordentry":
    field = Gtk.PasswordEntry()
elif widget in ("textview", "readonly"):
    field = Gtk.TextView()
else:
    field = Gtk.Entry()
if widget in ("password", "hidden"):
    field.set_visibility(False)
if widget in ("readonly", "readonlyentry"):
    (field.get_buffer() if widget == "readonly" else field).set_text(text)
    field.set_editable(False)
if widget == "rewriting":
    # As completion does: it answers a new word with one of its own.
    def rewrite():
        field.set_text(field.get_text().replace("pier", "pierhead"))
        field.set_position(-1)
    def changed(_):
        if field.get_text().endswith("pier on Friday"):
            GLib.timeout_add(40, rewrite)
    field.connect("changed", changed)
window = Gtk.Window(title="voco-fix-field")
window.set_default_size(700, 160)
child = field
if isinstance(field, Gtk.TextView):
    # GTK gives up drawing a long text that isn't scrolled.
    child = Gtk.ScrolledWindow()
    child.set_child(field) if major == "4" else child.add(field)
if major == "4":
    window.set_child(child); window.present(); field.grab_focus(); GLib.MainLoop().run()
else:
    window.add(child); window.connect("destroy", Gtk.main_quit); window.show_all(); field.grab_focus(); Gtk.main()
"""

# Test-only Shell extension, installed in the run's throwaway home: it hides
# the overview the Shell starts in and activates a window by its process. It
# sends no key and changes no text.
PROBE_UUID = "voco-fix-probe@test.invalid"
PROBE_JS = """
import Gio from 'gi://Gio';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
const xml = `<node><interface name="org.vocofix.Probe">
<method name="StartingUp"><arg type="b" direction="out"/></method>
<method name="HideOverview"/>
<method name="ActivateWindow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
</interface></node>`;
export default class Probe extends Extension {
    enable() {
        this.object = Gio.DBusExportedObject.wrapJSObject(xml, this);
        this.object.export(Gio.DBus.session, '/org/vocofix/Probe');
    }
    StartingUp() { return Boolean(Main.layoutManager._startingUp); }
    HideOverview() { Main.overview.hide(); }
    ActivateWindow(pid) {
        const window = global.get_window_actors().map(actor => actor.meta_window)
            .find(w => w.get_pid() === pid);
        if (window)
            Main.activateWindow(window);
        return Boolean(window);
    }
    disable() { this.object?.unexport(); this.object = null; }
}
"""


def probe(method, params=None, reply=None):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    result = bus.call_sync("org.gnome.Shell", "/org/vocofix/Probe", "org.vocofix.Probe", method, params,
                           GLib.VariantType.new(reply) if reply else None, Gio.DBusCallFlags.NONE, 3000, None)
    return result.unpack() if reply else None


def prepare_home():
    """A throwaway home with the probe enabled, so nothing of this machine's
    own settings changes."""
    home = tempfile.mkdtemp(prefix="voco-fix-home-")
    for name, folder in (("HOME", ""), ("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"),
                         ("XDG_CACHE_HOME", ".cache")):
        os.environ[name] = os.path.join(home, folder)
        os.makedirs(os.environ[name], exist_ok=True)
    # dconf's service, which the session bus starts for gsettings, takes the
    # bus's activation environment, not this process's.
    Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
        "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "UpdateActivationEnvironment",
        GLib.Variant("(a{ss})", ({name: os.environ[name] for name in
                                  ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")},)),
        None, Gio.DBusCallFlags.NONE, 3000, None)
    extension = os.path.join(os.environ["XDG_DATA_HOME"], "gnome-shell", "extensions", PROBE_UUID)
    os.makedirs(extension)
    with open(os.path.join(extension, "extension.js"), "w") as file:
        file.write(PROBE_JS)
    with open(os.path.join(extension, "metadata.json"), "w") as file:
        major = subprocess.check_output(["gnome-shell", "--version"], text=True).split()[-1].split(".")[0]
        json.dump({"uuid": PROBE_UUID, "name": "VOCO fix probe", "description": "Test only",
                   "shell-version": [major], "session-modes": ["user"]}, file)
    for schema, key, value in (("org.gnome.shell", "enabled-extensions", f"['{PROBE_UUID}']"),
                               ("org.gnome.shell", "disable-user-extensions", "false"),
                               ("org.gnome.shell", "welcome-dialog-last-shown-version", "'999'"),
                               ("org.gnome.desktop.interface", "enable-animations", "false")):
        subprocess.run(["gsettings", "set", schema, key, value], check=False)
    return home


class Keyboard:
    """Mutter's RemoteDesktop keyboard, the path GNOME Remote Desktop uses. A
    headless Shell has no keyboard until a session adds one, and a window
    without one is never active."""
    SHIFT, INSERT, LEFT, CONTROL, A, BACKSPACE, X, Z = 42, 110, 105, 29, 30, 14, 45, 44

    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.path = self.bus.call_sync(
            "org.gnome.Mutter.RemoteDesktop", "/org/gnome/Mutter/RemoteDesktop", "org.gnome.Mutter.RemoteDesktop",
            "CreateSession", None, GLib.VariantType.new("(o)"), Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        self.session("Start")
        # Mutter adds the keyboard at its first key: a lone Shift, which nothing binds.
        self.tap(self.SHIFT)

    def session(self, method, params=None):
        self.bus.call_sync("org.gnome.Mutter.RemoteDesktop", self.path, "org.gnome.Mutter.RemoteDesktop.Session",
                           method, params, None, Gio.DBusCallFlags.NONE, 1500, None)

    def key(self, code, pressed):
        self.session("NotifyKeyboardKeycode", GLib.Variant("(ub)", (code, pressed)))

    def tap(self, code):
        self.key(code, True)
        self.key(code, False)

    def hold(self, modifier, codes):
        if modifier:
            self.key(modifier, True)
        for code in codes:
            self.tap(code)
            time.sleep(0.012)
        if modifier:
            self.key(modifier, False)

    def paste(self):
        # VOCO's gesture: Shift, Insert and their releases, 12 ms apart.
        for code, pressed in ((self.SHIFT, True), (self.INSERT, True), (self.INSERT, False), (self.SHIFT, False)):
            self.key(code, pressed)
            time.sleep(0.012)


def x_display(shell):
    """XWayland's display and authority, from the command line of the one this
    Shell started: VOCO copies through xclip on GNOME Wayland too, and Mutter
    hands the text on. Other runs' Shells share /tmp/.X11-unix."""
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or not ours(int(entry), shell.pid):
            continue
        try:
            with open(f"/proc/{entry}/cmdline") as file:
                words = file.read().split("\0")
        except OSError:
            continue
        if os.path.basename(words[0]) == "Xwayland":
            env = {"DISPLAY": next(word for word in words[1:] if word.startswith(":"))}
            if "-auth" in words:
                env["XAUTHORITY"] = words[words.index("-auth") + 1]
            return env
    raise SystemExit("The Shell started no XWayland")


def serve_pastes(child, folder, keyboard, x_env, meanwhile, timeout=60):
    """Answers the test binary's paste, as desktop_paste_after does: copy,
    let it check the field, then the keys. `meanwhile` is what the person or
    the app does: `copied` once, between the two, `always` over and over."""
    copier = None
    deadline = time.monotonic() + timeout
    served = False
    always = meanwhile.get("always")
    while child.poll() is None and time.monotonic() < deadline:
        request = os.path.join(folder, "copy")
        if not served and os.path.exists(request):
            served = True
            with open(request) as file:
                text = file.read()
            copier = copy(x_env, text)
            if "copied" in meanwhile:
                meanwhile["copied"]()
                pump(0.3)
            reply(folder, "copied", "ok" if copier.poll() is None else "no")
            keys = os.path.join(folder, "keys")
            until = time.monotonic() + 5
            while not os.path.exists(keys) and time.monotonic() < until:
                time.sleep(0.002)
            if os.path.exists(keys) and open(keys).read() == "yes":
                keyboard.paste()
                reply(folder, "sent", "ok")
        if always:
            always()
        pump(0.02)
    if child.poll() is None:
        child.kill()
    if copier and copier.poll() is None:
        copier.terminate()


def copy(x_env, text):
    """Copies as VOCO does on GNOME Wayland, an xclip that holds the text."""
    copier = subprocess.Popen(["xclip", "-selection", "clipboard", "-in", "-quiet"], stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **x_env})
    copier.stdin.write(text.encode())
    copier.stdin.close()
    pump(0.2)
    return copier


class Unprepared(Exception):
    """The field never held the text the case starts from, such as when the
    paste came before Mutter had the new clipboard: no case was run."""


def type_text(keyboard, x_env, text, field=None, expected=None):
    copier = copy(x_env, text)
    keyboard.paste()
    pump(0.4)
    deadline = time.monotonic() + 5
    while expected is not None and text_of(field) != expected:
        if time.monotonic() > deadline:
            copier.terminate()
            raise Unprepared
        pump(0.1)
    copier.terminate()


def reply(folder, name, text):
    with open(os.path.join(folder, name + ".part"), "w") as file:
        file.write(text)
    os.rename(os.path.join(folder, name + ".part"), os.path.join(folder, name))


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
        major, widget = field.split("-")
        command = ["/usr/bin/python3.12", "-c", FIELD, major, widget, PASTED]
    return subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ours(pid, root):
    """Whether pid is root or one of its descendants: WebKit's page runs in
    a web process of its own."""
    for _ in range(20):
        if pid == root:
            return True
        try:
            with open(f"/proc/{pid}/stat") as file:
                pid = int(file.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return False
        if pid <= 1:
            return False
    return False


PASTED = "meet me at the beach on Friday"
HEARD = "at the pier on"
FIXED = "meet me at the pier on Friday"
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
CASES = {name: case for name, case in CASES_ALL.items()
         if name in os.environ.get("VOCO_FIX_CASES", " ".join(CASES_ALL)).split()}
FIELDS = os.environ.get("VOCO_FIX_FIELDS",
                        "3-entry 3-textview 4-entry 4-textview gedit gnome-text-editor webkit-textarea "
                        "3-password 4-hidden 4-passwordentry webkit-password "
                        "3-readonly 3-readonlyentry 4-readonly 4-readonlyentry 3-rewriting").split()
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


def pump(seconds):
    """Waits while libatspi's main loop runs: it learns of new apps there."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


def walk(node, editable, depth=0):
    if node is None or depth > 30:
        return None
    try:
        states = node.get_state_set()
        if states.contains(Atspi.StateType.FOCUSED) and (
                states.contains(Atspi.StateType.EDITABLE) if editable else "Text" in node.get_interfaces()):
            return node
        for index in range(node.get_child_count()):
            found = walk(node.get_child_at_index(index), editable, depth + 1)
            if found:
                return found
    except Exception:
        return None
    return None


def focused_field(pid, timeout=15, editable=True):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        desktop = Atspi.get_desktop(0)
        for index in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(index)
            if app is not None and ours(app.get_process_id(), pid):
                found = walk(app, editable)
                if found:
                    return found
        pump(0.2)
    return None


def text_of(field):
    return Atspi.Text.get_text(field, 0, Atspi.Text.get_character_count(field))


def active(field):
    node = field
    while node is not None:
        try:
            if node.get_role() == Atspi.Role.FRAME or node.get_role() == Atspi.Role.WINDOW:
                return node.get_state_set().contains(Atspi.StateType.ACTIVE)
            node = node.get_parent()
        except Exception:
            return False
    return False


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


def fix(pasted, heard, keyboard, x_env, meanwhile):
    """One fix by the test binary, and what it reported."""
    folder = tempfile.mkdtemp(prefix="voco-fix-paste-")
    output = tempfile.TemporaryFile(mode="w+")
    child = subprocess.Popen([BINARY, "--ignored", "--exact", "fix_field::tests::fix_in_a_real_field", "--nocapture"],
                             env={**os.environ, "VOCO_FIX_E2E_PASTED": pasted, "VOCO_FIX_E2E_HEARD": heard,
                                  "VOCO_FIX_E2E_PASTE_DIR": folder},
                             stdout=output, stderr=subprocess.STDOUT, text=True)
    serve_pastes(child, folder, keyboard, x_env, meanwhile)
    shutil.rmtree(folder, ignore_errors=True)
    output.seek(0)
    stdout = output.read()
    if os.environ.get("VOCO_FIX_DEBUG"):
        print(stdout, file=sys.stderr)
    line = next((l for l in stdout.splitlines() if l.startswith("VOCO_FIX_E2E ")), None)
    return json.loads(line.split(" ", 1)[1]) if line else {"error": stdout[-3000:]}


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
    if happens in ("other", "turn"):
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
        first = fix(pasted, heard, keyboard, x_env, {})
        if first.get("outcome", {}).get("outcome") != "changed":
            result["error"] = f"the first fix didn't change it: {first}"
            return result
        keyboard.hold(keyboard.CONTROL, [keyboard.Z])
        pump(0.4)
        start = result["undone"] = text_of(field)
        report = fix(fixed, "at the old pier on", keyboard, x_env, {})
    else:
        report = fix(pasted, heard, keyboard, x_env, meanwhile)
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
        after = start + "x" if happens == "type-meanwhile" else start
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
    home = prepare_home()
    # A private system bus: the Shell needs one, and this keeps it the run's own.
    system = os.path.join(os.environ["XDG_RUNTIME_DIR"], "system-test-bus")
    system_bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--address=unix:path={system}"])
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = f"unix:path={system}"
    # XWayland, which the Shell starts, needs the shared socket folder.
    os.makedirs("/tmp/.X11-unix", exist_ok=True)
    os.chmod("/tmp/.X11-unix", 0o1777)
    log = tempfile.NamedTemporaryFile(prefix="voco-fix-shell-", suffix=".log", delete=False)
    shell = subprocess.Popen(["gnome-shell", "--headless", "--virtual-monitor", "1024x768", "--wayland",
                              f"--wayland-display={DISPLAY}"], stdout=log, stderr=subprocess.STDOUT,
                             env={**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1", "XDG_SESSION_TYPE": "wayland"})
    try:
        deadline = time.monotonic() + 120
        while True:
            assert shell.poll() is None, f"The Shell exited; see {log.name}"
            assert time.monotonic() < deadline, "The Shell did not start"
            try:
                if not probe("StartingUp", reply="(b)")[0]:
                    break
            except GLib.Error:
                pass
            pump(0.2)
        probe("HideOverview")
        keyboard = Keyboard()
        pump(1)
        x_env = x_display(shell)
        Atspi.init()
        results = []
        for _ in range(int(os.environ.get("VOCO_FIX_REPEATS", "1"))):
            for field in FIELDS:
                for name, case in CASES.items():
                    if applies(field, name):
                        results.append(run_case(field, name, case, keyboard, x_env))
                        result = results[-1]
                        print("PASS" if result.get("passed") else "FAIL", result["field"], result["case"],
                              json.dumps(result.get("error") or result.get("report"), ensure_ascii=False),
                              *([f"undone to {result['undone']!r}"] if "undone" in result else []), flush=True)
    finally:
        shell.terminate()
        system_bus.terminate()
        shutil.rmtree(home, ignore_errors=True)
    failed = [r for r in results if not r.get("passed")]
    print(f"{len(results) - len(failed)} of {len(results)} passed; "
          f"{sum(r['unprepared'] for r in results)} setups were repeated")
    if failed:
        print(json.dumps(failed, indent=1, ensure_ascii=False))
    sys.exit(1 if failed else 0)


main()
