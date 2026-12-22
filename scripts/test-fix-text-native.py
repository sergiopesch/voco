#!/usr/bin/python3
"""Fixing text in real fields, in a private headless session.

    dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-native.py TEST_BINARY

TEST_BINARY is the desktop crate's library test binary (cargo test --lib
--no-run). For each field and case, the harness opens an app with one focused
field, pastes synthetic text into it with VOCO's keys, runs the binary's
ignored `fix_in_a_real_field` test, which makes one fix through fix_field.rs
and pastes through the harness where the fix asks for it, and reads the field
back. Exits non-zero when any case fails.

VOCO_FIX_SESSION picks the session: gnome-wayland (default), a headless GNOME
Shell; kwin-wayland, KWin on a private Xvfb; or x11, a private Xvfb with KWin
or Openbox. In x11, VOCO_FIX_OWN_PASTE=1 leaves the copy and the paste keys to
VOCO itself, through all of fix.rs, instead of the harness. VOCO_FIX_FIELDS and VOCO_FIX_CASES name fields and cases, and
VOCO_FIX_REPEATS runs them again. VOCO_FIX_RESULTS writes every result as JSON
lines. The GTK and WebKit fields, the default ones, run in gnome-wayland only.

A native app's field is `app[@platform][+condition]`. Without them the app
starts as the session starts it. @wayland and @x11 name its platform, +status
sets org.a11y.Status IsEnabled in this private session before the app starts,
+status-late sets it once the app is up, +always-on sets
QT_LINUX_ACCESSIBILITY_ALWAYS_ON for the app and +bus-property puts the
accessibility bus's address on XWayland's root window. Each is a condition of
its own: a pass under one says nothing of another. An app that hides its text
passes only by a refusal that leaves it untouched, and is counted apart. A
native app's text is
read without the accessibility interface, which they often don't offer: from
the synthetic field itself, or by Ctrl+A and Ctrl+C.
"""
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

BINARY = sys.argv[1]
SESSION = os.environ.get("VOCO_FIX_SESSION", "gnome-wayland")
OWN_PASTE = os.environ.get("VOCO_FIX_OWN_PASTE") == "1"
if OWN_PASTE and SESSION != "x11":
    sys.exit("VOCO's own paste needs VOCO_FIX_SESSION=x11: elsewhere it types into the login's seat")
DISPLAY = f"voco-fix-{os.getpid()}"
QT_FIELD = str(Path(__file__).resolve().parent / "fixtures" / "fix-text-qt.py")

FIELD = r"""
import sys, gi
major, widget = sys.argv[1], sys.argv[2]
gi.require_version("Gtk", "4.0" if major == "4" else "3.0")
from gi.repository import GLib, Gtk
field = Gtk.TextView() if widget == "textview" else Gtk.Entry()
if widget == "password":
    field.set_visibility(False)
window = Gtk.Window(title="voco-fix-field")
window.set_default_size(700, 160)
if major == "4":
    window.set_child(field); window.present(); field.grab_focus(); GLib.MainLoop().run()
else:
    window.add(field); window.connect("destroy", Gtk.main_quit); window.show_all(); field.grab_focus(); Gtk.main()
"""

# Test-only Shell extension, installed in the run's throwaway home: it hides
# the overview the Shell starts in and activates a window by its process. It
# sends no key and changes no text.
PROBE_UUID = "voco-fix-probe@test.invalid"
PROBE_JS = """
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
const xml = `<node><interface name="org.vocofix.Probe">
<method name="StartingUp"><arg type="b" direction="out"/></method>
<method name="HideOverview"/>
<method name="ActivateWindow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="Environment"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
</interface></node>`;
export default class Probe extends Extension {
    enable() {
        this.object = Gio.DBusExportedObject.wrapJSObject(xml, this);
        this.object.export(Gio.DBus.session, '/org/vocofix/Probe');
    }
    StartingUp() { return Boolean(Main.layoutManager._startingUp); }
    HideOverview() { Main.overview.hide(); }
    Environment(name) { return GLib.getenv(name) ?? ''; }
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
    SHIFT, INSERT, LEFT, CONTROL, A, BACKSPACE = 42, 110, 105, 29, 30, 14
    B, C, Z, END, RETURN = 48, 46, 44, 107, 28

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


class XKeyboard:
    """The private Xvfb's keyboard: the X11 session's own, and the one KWin
    reads in its window there."""
    SHIFT, INSERT, LEFT, CONTROL, A, BACKSPACE = "shift", "Insert", "Left", "ctrl", "a", "BackSpace"
    B, C, Z, END, RETURN = "b", "c", "z", "End", "Return"

    def __init__(self, display):
        self.env = {**os.environ, "DISPLAY": display}

    def run(self, *args):
        subprocess.run(["xdotool", *args], env=self.env, check=True, stdout=subprocess.DEVNULL)

    def tap(self, code):
        self.run("key", code)

    def hold(self, modifier, codes):
        if modifier:
            self.run("keydown", modifier)
        for code in codes:
            self.tap(code)
            time.sleep(0.012)
        if modifier:
            self.run("keyup", modifier)

    def paste(self):
        self.run("keydown", "shift", "sleep", "0.012", "keydown", "Insert", "sleep", "0.012", "keyup", "Insert",
                 "sleep", "0.012", "keyup", "shift")


def serve_pastes(child, folder, keyboard, x_env, timeout=60):
    """Answers the test binary's paste, as desktop_paste_after does: copy,
    let it check the field, then the keys."""
    copier = None
    deadline = time.monotonic() + timeout
    served = False
    while child.poll() is None and time.monotonic() < deadline:
        request = os.path.join(folder, "copy")
        if not served and os.path.exists(request):
            served = True
            with open(request) as file:
                text = file.read()
            copier = copy(x_env, text)
            reply(folder, "copied", "ok" if copier.poll() is None else "no")
            keys = os.path.join(folder, "keys")
            until = time.monotonic() + 5
            while not os.path.exists(keys) and time.monotonic() < until:
                pump(0.01)
            if os.path.exists(keys) and open(keys).read() == "yes":
                keyboard.paste()
                reply(folder, "sent", "ok")
        pump(0.02)
    if child.poll() is None:
        child.kill()
    if copier and copier.poll() is None:
        copier.terminate()


def copy(x_env, text):
    """Copies as VOCO does: an xclip that holds the text, or wl-copy on KWin's
    Wayland session."""
    command = (["wl-copy", "--foreground"] if SESSION == "kwin-wayland"
               else ["xclip", "-selection", "clipboard", "-in", "-quiet"])
    copier = subprocess.Popen(command, stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **x_env})
    copier.stdin.write(text.encode())
    copier.stdin.close()
    pump(0.2)
    deadline = time.monotonic() + 3
    while copied(x_env) != text and time.monotonic() < deadline:
        pump(0.1)
    # The X server has it now; an app on Wayland gets it from Mutter a little
    # later.
    pump(0.2)
    return copier


def copied(x_env, kind=None):
    """The clipboard's text, or its `kind`."""
    command = (["wl-paste", "--no-newline"] + (["--type", kind] if kind else []) if SESSION == "kwin-wayland"
               else ["xclip", "-selection", "clipboard", "-out"] + (["-target", kind] if kind else []))
    try:
        return subprocess.run(command, capture_output=True, env={**os.environ, **x_env}, timeout=5).stdout.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return None


def type_text(keyboard, x_env, text):
    copier = copy(x_env, text)
    keyboard.paste()
    pump(0.4)
    copier.terminate()


def reply(folder, name, text):
    with open(os.path.join(folder, name + ".part"), "w") as file:
        file.write(text)
    os.rename(os.path.join(folder, name + ".part"), os.path.join(folder, name))


WEBKIT = r"""
import gi
gi.require_version("Gtk", "3.0"); gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2
window = Gtk.Window(title="voco-fix-field"); window.set_default_size(700, 300)
view = WebKit2.WebView(); window.add(view); window.connect("destroy", Gtk.main_quit)
def loaded(view, event):
    if event == WebKit2.LoadEvent.FINISHED:
        view.grab_focus()
        view.evaluate_javascript("document.querySelector('textarea').focus()", -1, None, None, None, None, None)
view.connect("load-changed", loaded)
view.load_html("<textarea style='width:90%;height:200px'></textarea>", "about:blank")
window.show_all(); Gtk.main()
"""


def launch(field, env):
    """The field's window, which the probe activates by its process."""
    if field == "webkit-textarea":
        command = ["/usr/bin/python3.12", "-c", WEBKIT]
    elif field in ("gedit", "gnome-text-editor"):
        command = [field, "--new-window"] if field == "gedit" else [field, "--standalone", "--new-window"]
    else:
        major, widget = field.split("-")
        command = ["/usr/bin/python3.12", "-c", FIELD, major, widget]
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

# name: (text before the paste, what to do after it, expected field text, expected outcome)
CASES_ALL = {
    "fixes": ("Dear Sam, ", None, "Dear Sam, " + FIXED, "changed"),
    "after-a-line": ("Hello\n", None, "Hello\n" + FIXED, "changed"),
    "accented": ("Café rendez-vous: ", None, "Café rendez-vous: " + FIXED, "changed"),
    "selection": ("Dear Sam, ", "select", "Dear Sam, " + PASTED, "refused"),
    "caret-moved": ("Dear Sam, ", "caret", "Dear Sam, " + PASTED, "refused"),
    "typed-after": ("Dear Sam, ", "type", "Dear Sam, " + PASTED + " ok", "refused"),
    "emoji-before": ("Hi 🙂 ", None, None, None),
}
CASES = {name: case for name, case in CASES_ALL.items()
         if name in os.environ.get("VOCO_FIX_CASES", " ".join(CASES_ALL)).split()}
FIELDS = os.environ.get("VOCO_FIX_FIELDS",
                        "3-entry 3-textview 4-entry 4-textview 3-password gedit gnome-text-editor webkit-textarea").split()


def pump(seconds):
    """Waits while libatspi's main loop runs: it learns of new apps there."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


def walk(node, depth=0):
    if node is None or depth > 60:
        return None
    try:
        # libatspi keeps what it read before, and LibreOffice doesn't tell it
        # of every change.
        node.clear_cache_single()
        states = node.get_state_set()
        if (states.contains(Atspi.StateType.FOCUSED) and states.contains(Atspi.StateType.EDITABLE)
                and node.get_text_iface() is not None and node.get_role() != Atspi.Role.TABLE_CELL):
            return node
        # A spreadsheet has a child for each of its cells, the cell being
        # edited first.
        for index in range(min(node.get_child_count(), 500)):
            found = walk(node.get_child_at_index(index), depth + 1)
            if found:
                return found
    except Exception:
        return None
    return None


def focused_field(pid, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        desktop = Atspi.get_desktop(0)
        for index in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(index)
            if app is not None and ours(app.get_process_id(), pid):
                found = walk(app)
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
    before, after, expected, outcome = case
    env = {**os.environ, "WAYLAND_DISPLAY": DISPLAY, "GDK_BACKEND": "wayland"}
    app = launch(field_name, env)
    result = {"field": field_name, "case": name}
    try:
        return attempt(app, result, before, after, expected, outcome, keyboard, x_env)
    except GLib.Error as error:
        result["error"] = error.message
        return result
    finally:
        app.terminate()
        try:
            app.wait(5)
        except subprocess.TimeoutExpired:
            app.kill()
        pump(0.3)


def dump(node, depth=0):
    states = [state.value_nick for state in node.get_state_set().get_states()]
    print("  " * depth, node.get_role_name(), node.get_process_id(), states, file=sys.stderr)
    for index in range(min(node.get_child_count(), 20)):
        dump(node.get_child_at_index(index), depth + 1)


def attempt(app, result, before, after, expected, outcome, keyboard, x_env):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if probe("ActivateWindow", GLib.Variant("(i)", (app.pid,)), "(b)")[0]:
                break
        except GLib.Error as error:
            if os.environ.get("VOCO_FIX_DEBUG"):
                print("activate:", error.message, file=sys.stderr)
        pump(0.2)
    field = focused_field(app.pid)
    if field is None:
        desktop = Atspi.get_desktop(0)
        names = [desktop.get_child_at_index(i).get_name() for i in range(desktop.get_child_count())]
        result["error"] = f"no focused field among {names}"
        if os.environ.get("VOCO_FIX_DEBUG"):
            for i in range(desktop.get_child_count()):
                if desktop.get_child_at_index(i).get_name() != "gnome-shell":
                    dump(desktop.get_child_at_index(i))
        return result
    deadline = time.monotonic() + 5
    while not active(field) and time.monotonic() < deadline:
        pump(0.1)
    # As a person's dictation leaves it: pasted with VOCO's keys, then
    # changed with the keyboard where the case asks.
    # An editor that keeps one instance may open the last case's text.
    keyboard.hold(keyboard.CONTROL, [keyboard.A])
    keyboard.tap(keyboard.BACKSPACE)
    pump(0.2)
    type_text(keyboard, x_env, before + PASTED)
    if after == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif after == "caret":
        keyboard.hold(None, [keyboard.LEFT] * 3)
    elif after == "type":
        type_text(keyboard, x_env, " ok")
    pump(0.3)
    start = text_of(field)
    if os.environ.get("VOCO_FIX_DEBUG"):
        print("FIELD", field.get_role_name(), repr(start), Atspi.Text.get_caret_offset(field),
              Atspi.Text.get_character_count(field), field.get_interfaces(), file=sys.stderr)
        node, chain = field, []
        while node is not None and len(chain) < 15:
            chain.append(f"{node.get_role_name()}@{node.get_process_id()} kids={node.get_child_count()} "
                         f"{[st.value_nick for st in node.get_state_set().get_states() if st.value_nick in ('showing', 'focused', 'active', 'visible')]}")
            node = node.get_parent()
        print("CHAIN", chain, file=sys.stderr)
    folder = tempfile.mkdtemp(prefix="voco-fix-paste-")
    output = tempfile.TemporaryFile(mode="w+")
    child = subprocess.Popen([BINARY, "--ignored", "--exact", "fix_field::tests::fix_in_a_real_field", "--nocapture"],
                             env={**os.environ, "VOCO_FIX_E2E_PASTED": PASTED, "VOCO_FIX_E2E_HEARD": HEARD,
                                  "VOCO_FIX_E2E_PASTE_DIR": folder},
                             stdout=output, stderr=subprocess.STDOUT, text=True)
    serve_pastes(child, folder, keyboard, x_env)
    shutil.rmtree(folder, ignore_errors=True)
    output.seek(0)
    stdout = output.read()
    line = next((l for l in stdout.splitlines() if l.startswith("VOCO_FIX_E2E ")), None)
    report = json.loads(line.split(" ", 1)[1]) if line else {"error": stdout[-3000:]}
    if os.environ.get("VOCO_FIX_DEBUG"):
        print(stdout, file=sys.stderr)
    pump(0.3)
    end = text_of(field)
    result.update(report=report, before=start, after=end)
    got = report.get("outcome", {}).get("outcome")
    if result["field"].endswith("password"):
        # VOCO never changes a password field, whatever the case.
        result["passed"] = report.get("outcome") == {"outcome": "refused", "reason": "password"} and end == start
    elif expected is None:
        # Either a sure change or no change at all: never damage.
        result["passed"] = (got == "changed" and end == before + FIXED) or (got == "refused" and end == start)
    else:
        result["passed"] = got == outcome and end == expected
    return result


TAIL = " Thanks"
LONG = ("The survey of the northern harbour took most of the week because the weather kept changing and the boats could "
        "not leave before noon. ") * 12
# The rule looks at the last thirty words only.
LONG_PASTED = LONG + PASTED + " when the ferry gets in, and bring the other chart."
FORMATTED = '<p>Plan: <b>bold words</b>, <i>soft words</i> and <a href="https://example.invalid/">a link</a>. </p>'
BOLD = '<p>Plan: <b>all of this is bold. </b></p>'


# What a dictation leaves: one paste for each piece, and a space at Stop.
PIECES = ("Meet me", " at the beach", " on Friday.", " ")
DICTATED = "".join(PIECES)


def native_case(before="Dear Sam, ", after=None, wanted="changed", pasted=PASTED, heard=HEARD, fixed=FIXED, html=None,
                fields=None):
    return {"before": before, "after": after, "wanted": wanted, "pasted": pasted, "heard": heard, "fixed": fixed,
            "html": html, "fields": fields}


# What a native app's field goes through. `wanted` is the outcome where the
# app offers its text; a hidden one refuses. `fields` limits a case to the
# fields it means something in.
RICH = ("rich",)
NATIVE_CASES_ALL = {
    "fixes": native_case(),
    "dictated": native_case(after="dictated", pasted=DICTATED, fixed=DICTATED.replace("beach", "pier")),
    "after-a-line": native_case("Hello Sam,\nI hope to "),
    "accented": native_case("Café rendez-vous: "),
    "emoji-before": native_case("Hi 🙂 👩‍👩‍👧 é "),
    "new-accents": native_case(heard="at the café on", fixed="meet me at the café on Friday"),
    "removes": native_case(pasted="meet me at the the beach on Friday", heard="at the beach on", fixed=PASTED),
    "inserts": native_case(heard="at the north beach on", fixed="meet me at the north beach on Friday"),
    "long": native_case(pasted=LONG_PASTED, fixed=LONG_PASTED.replace(PASTED, FIXED)),
    "text-after": native_case(after="text-after"),
    "twice": native_case(after="twice"),
    "undo": native_case(after="undo"),
    "formatted": native_case("", html=FORMATTED, fields=RICH),
    "formatted-bold": native_case("", html=BOLD, fields=RICH),
    "office-bold": native_case(after="bold", fields=("writer", "writer-qt6")),
    "selection": native_case(after="select", wanted="refused"),
    "caret-moved": native_case(after="caret", wanted="refused"),
    "typed-after": native_case(after="type", wanted="refused"),
    "line-inside": native_case(after="line-inside", wanted="refused"),
}
NATIVE_CASES = {name: case for name, case in NATIVE_CASES_ALL.items()
                if name in os.environ.get("VOCO_FIX_CASES", " ".join(NATIVE_CASES_ALL)).split()}
# The system's Qt 5 and Qt 6, and with VOCO_FIX_QT_PYTHON, a Python with a
# PyQt6 of its own, another Qt 6 as qtnew-*.
QT_PYTHON = {"qt5": "/usr/bin/python3.12", "qt6": "/usr/bin/python3.12", "qtnew": os.environ.get("VOCO_FIX_QT_PYTHON")}
QT_FIELDS = {f"{qt}-{widget}": (qt, widget) for qt, python in QT_PYTHON.items() if python
             for widget in ("line", "plain", "rich", "password", "quick") if (qt, widget) != ("qt5", "quick")}
OFFICE = {"writer": ("--writer", None), "writer-qt6": ("--writer", "qt6"), "calc": ("--calc", None)}
EDITORS = ("kate", "kwrite", "featherpad")
SINGLE_LINE = ("calc", "konsole", *(f"{qt}-{widget}" for qt in QT_PYTHON for widget in ("line", "password")))


def is_native(field):
    return native_parts(field)[0] in (*QT_FIELDS, *OFFICE, *EDITORS, "konsole")


def native_parts(field):
    """`app[@platform][+condition]` as (app, platform, condition)."""
    rest, _, condition = field.partition("+")
    app, _, platform = rest.partition("@")
    return app, platform or "default", condition or "default"


def set_a11y_status(enabled):
    """Turns IsEnabled on or off in this private session, as Orca or GNOME's
    settings do in a person's own. VOCO itself never writes it."""
    Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
        "org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
        GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", enabled))),
        None, Gio.DBusCallFlags.NONE, 3000, None)
    pump(0.3)


def bus_property(x_env, present):
    """Puts the accessibility bus's address on the X root window, where Qt
    looks for it, or takes it away. at-spi-bus-launcher does this itself in an
    X11 session and not in a Wayland one."""
    env = {**os.environ, **x_env}
    if present:
        address = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None, None, Gio.DBusCallFlags.NONE, 3000,
            None).unpack()[0]
        command = ["xprop", "-root", "-f", "AT_SPI_BUS", "8s", "-set", "AT_SPI_BUS", address]
    else:
        command = ["xprop", "-root", "-remove", "AT_SPI_BUS"]
    subprocess.run(command, env=env, check=present, capture_output=True, timeout=10)


def lets_change(app):
    """Whether the app lets the interface change its text at all. Qt Quick
    before 6.12 reads its text out and ignores every request to select."""
    return app != "qt6-quick"


def offers_text(app, platform, condition):
    """Whether the app offers its text under this condition, as measured, or
    None where it differs from one start to the next. The harness fails an app
    that does otherwise, so a change shows."""
    if app in ("writer", "calc") and SESSION == "gnome-wayland":
        # LibreOffice's GTK 3 interface, whose accessibility is always on.
        # Plasma gets the Qt 5 one, and writer-qt6 is the Qt 6 one.
        return True
    if SESSION == "x11" and "qt6" not in app:
        return True
    if "qt6" in app:
        # Qt 6.4 reads the X root property and then forgets it; later Qt 6
        # doesn't.
        return condition in ("status", "always-on")
    if condition == "bus-property":
        return platform == "x11"
    if app == "featherpad" or app.startswith("qt5") or app == "writer":
        # Qt 5 told by IsEnabled makes its accessibility before it has the
        # bus, and never makes it again.
        return False
    if app in ("kate", "kwrite", "konsole"):
        # The same Qt 5, whose KDE apps now and then have the bus in time.
        return None if condition in ("status", "always-on") else False
    # Qt 6.12 also takes the setting while it runs.
    return condition in ("status", "always-on") or (condition == "status-late" and app.startswith("qtnew"))


class Native:
    """One native app with one focused field, and its text as the app itself
    gives it."""

    def __init__(self, field, case, session):
        self.app, self.platform, self.condition = native_parts(field)
        self.session, self.keyboard, self.x_env = session, session.keyboard, session.x_env
        self.folder = tempfile.mkdtemp(prefix="voco-fix-app-")
        self.state_file = os.path.join(self.folder, "state")
        env = {**os.environ, **session.app_env}
        if self.platform == "x11":
            env.update(QT_QPA_PLATFORM="xcb", GDK_BACKEND="x11")
        elif self.platform == "wayland":
            env.update(QT_QPA_PLATFORM="wayland", GDK_BACKEND="wayland")
        if self.condition == "always-on":
            env["QT_LINUX_ACCESSIBILITY_ALWAYS_ON"] = "1"
        assert self.condition in ("default", "status", "status-late", "always-on", "bus-property"), self.condition
        set_a11y_status(self.condition == "status")
        if SESSION != "x11":
            bus_property(self.x_env, self.condition == "bus-property")
        if self.app in QT_FIELDS:
            qt, widget = QT_FIELDS[self.app]
            command = [QT_PYTHON[qt], QT_FIELD, "5" if qt == "qt5" else "6", widget, self.state_file]
            if case["html"]:
                command.append(case["html"])
        elif self.app in OFFICE:
            kind, plugin = OFFICE[self.app]
            if plugin:
                env["SAL_USE_VCLPLUGIN"] = plugin
            command = ["soffice", kind, "--norestore", "--nologo", "--nofirststartwizard"]
        elif self.app == "konsole":
            command = ["konsole", "--separate", "--nofork", "-e", "sh", "-c",
                       f"stty -icanon -echo; exec cat > {self.state_file}"]
        elif self.app == "featherpad":
            command = ["featherpad", "--standalone"]
        else:
            # Without a file they open a welcome page, which has no field.
            note = os.path.join(self.folder, "note.txt")
            Path(note).touch()
            command = [self.app, *(["--new", "--block"] if self.app == "kate" else []), note]
        self.log = open(os.path.join(self.folder, "log"), "w")
        self.process = subprocess.Popen(command, env=env, stdout=self.log, stderr=self.log, start_new_session=True)

    def pids(self):
        """The app's processes: a launcher script starts the real one."""
        found = []
        for name in os.listdir("/proc"):
            if name.isdigit():
                try:
                    if os.getpgid(int(name)) == self.process.pid:
                        found.append(int(name))
                except OSError:
                    pass
        return found

    def state(self):
        try:
            with open(self.state_file) as file:
                return json.load(file)
        except (OSError, ValueError):
            return {}

    def ready(self):
        """Waits for the field to have the keyboard, and returns it as the
        accessibility interface shows it, or None where the app hides it."""
        deadline = time.monotonic() + (60 if self.app in OFFICE else 20)
        while time.monotonic() < deadline:
            if self.session.activate(self.pids()):
                if self.app not in QT_FIELDS or self.state().get("active"):
                    break
            pump(0.2)
        else:
            raise RuntimeError("the app's window never became active")
        pump(4 if self.app in OFFICE else 1.5 if self.app not in QT_FIELDS else 0.5)
        if self.app == "calc":
            self.keyboard.tap(self.session.F2)
            pump(0.5)
        if self.condition == "status-late":
            set_a11y_status(True)
            pump(2)
        expected = offers_text(self.app, self.platform, self.condition)
        if self.app in OFFICE:
            expected = None if expected else expected
        deadline = time.monotonic() + {True: 15, None: 3, False: 0}[expected]
        while True:
            for pid in self.pids():
                field = focused_field(pid, timeout=0.3)
                if field:
                    return field
            if time.monotonic() > deadline:
                return None

    def exposed(self):
        """Whether the app is on the accessibility bus at all."""
        desktop = Atspi.get_desktop(0)
        pids = self.pids()
        apps = [desktop.get_child_at_index(index) for index in range(desktop.get_child_count())]
        return any(app is not None and app.get_process_id() in pids for app in apps)

    def text(self):
        """The field's text by the app's own account. Selects everything in
        an app that has to be asked with the keyboard."""
        if self.app == "konsole":
            pump(0.2)
            return Path(self.state_file).read_bytes().decode()
        if self.app in QT_FIELDS:
            pump(0.15)
            return self.state().get("text")
        marker = copy(self.x_env, "voco-fix-nothing-copied")
        self.keyboard.hold(self.keyboard.CONTROL, [self.keyboard.A])
        pump(0.15)
        self.keyboard.hold(self.keyboard.CONTROL, [self.keyboard.C])
        pump(0.5)
        text = copied(self.x_env)
        marker.terminate()
        return text and text.replace("\r\n", "\n").rstrip("\n")

    def close(self):
        for number in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.process.pid, number)
            except OSError:
                break
            try:
                self.process.wait(4)
            except subprocess.TimeoutExpired:
                continue
        self.log.close()
        pump(0.3)
        if self.condition.startswith("status"):
            set_a11y_status(False)
        shutil.rmtree(self.folder, ignore_errors=True)


def run_fix(pasted, heard, keyboard, x_env):
    """One fix by the test binary in whatever has the keyboard."""
    folder = tempfile.mkdtemp(prefix="voco-fix-paste-")
    output = tempfile.TemporaryFile(mode="w+")
    own = {**x_env, "XDG_SESSION_TYPE": "x11", "VOCO_FIX_E2E_OWN_PASTE": "1"} if OWN_PASTE else {}
    child = subprocess.Popen([BINARY, "--ignored", "--exact", "fix_field::tests::fix_in_a_real_field", "--nocapture"],
                             env={**os.environ, **own, "VOCO_FIX_E2E_PASTED": pasted, "VOCO_FIX_E2E_HEARD": heard,
                                  "VOCO_FIX_E2E_PASTE_DIR": folder},
                             stdout=output, stderr=subprocess.STDOUT, text=True)
    serve_pastes(child, folder, keyboard, x_env)
    shutil.rmtree(folder, ignore_errors=True)
    output.seek(0)
    stdout = output.read()
    if os.environ.get("VOCO_FIX_DEBUG"):
        print(stdout, file=sys.stderr)
    line = next((line for line in stdout.splitlines() if line.startswith("VOCO_FIX_E2E ")), None)
    return json.loads(line.split(" ", 1)[1]) if line else {"error": stdout[-3000:]}


class SetupFailed(Exception):
    """The field didn't hold the case's text before any fix was asked for, as
    when the app read the clipboard before the new text got there."""


def run_native(field_name, name, case, session):
    for attempt_number in range(3):
        result = native_result(field_name, name, case, session)
        if attempt_number:
            result["setupsRetried"] = attempt_number
        if not result.pop("setupFailed", False):
            break
    return result


def native_result(field_name, name, case, session):
    result = {"session": SESSION, "field": field_name, "case": name}
    app = Native(field_name, case, session)
    try:
        native_attempt(app, result, case)
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        result["setupFailed"] = isinstance(error, SetupFailed)
        result["log"] = Path(app.folder, "log").read_text()[-1500:]
    finally:
        app.close()
    return result


def native_attempt(app, result, case):
    keyboard, x_env = app.keyboard, app.x_env
    field = app.ready()
    result.update(platform=app.state().get("platform") if app.app in QT_FIELDS else None,
                  qt=app.state().get("qt"), exposed=field is not None, onBus=app.exposed())
    if os.environ.get("VOCO_FIX_DEBUG") and field is None:
        desktop = Atspi.get_desktop(0)
        for index in range(desktop.get_child_count()):
            if desktop.get_child_at_index(index).get_name() != "gnome-shell":
                dump(desktop.get_child_at_index(index))
    if os.environ.get("VOCO_FIX_DEBUG") and field:
        print("FIELD", field.get_role_name(), field.get_interfaces(), field.get_toolkit_name(), file=sys.stderr)
    if app.app == "konsole":
        # A terminal says it holds text, never that it can be edited.
        result["exposed"] = result["onBus"]
    before = case["before"]
    if app.app in SINGLE_LINE:
        before = before.replace("\n", " ")
    if app.app in EDITORS:
        # An editor may open an earlier case's text.
        keyboard.hold(keyboard.CONTROL, [keyboard.A])
        keyboard.tap(keyboard.BACKSPACE)
        pump(0.2)
    if app.app == "konsole" and case["after"] in ("line-inside", "text-after", "caret"):
        result["skipped"] = "cat is sent Return and the arrow keys as text"
        return
    if before:
        type_text(keyboard, x_env, before)
    markup = app.state().get("html") if app.app in QT_FIELDS else None
    pasted, after, kept = case["pasted"], case["after"], ""
    start_text = app.state().get("text", "") if case["html"] else before
    if after == "text-after":
        # The dictation went in front of text that was there.
        type_text(keyboard, x_env, "Yours, Ana")
        keyboard.hold(None, [keyboard.LEFT] * len("Yours, Ana"))
        kept = "Yours, Ana"
    if after == "bold":
        keyboard.hold(keyboard.CONTROL, [keyboard.B])
    if after == "line-inside":
        # A line the person broke while dictating.
        half = pasted.index("beach")
        type_text(keyboard, x_env, pasted[:half])
        keyboard.tap(keyboard.RETURN)
        type_text(keyboard, x_env, pasted[half:])
        start = start_text + pasted[:half] + ("" if app.app in SINGLE_LINE else "\n") + pasted[half:]
    else:
        for piece in PIECES if after == "dictated" else (pasted,):
            type_text(keyboard, x_env, piece)
        start = start_text + pasted + kept
    wanted, fixed = case["wanted"], start_text + case["fixed"] + kept
    if app.app == "calc" and after == "line-inside":
        result["skipped"] = "Return leaves the cell"
        return
    if app.app in SINGLE_LINE and after == "line-inside":
        wanted = "changed"
    if after == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif after == "caret":
        keyboard.hold(None, [keyboard.LEFT] * 3)
    elif after == "type":
        type_text(keyboard, x_env, " ok")
        start += " ok"
    pump(0.3)
    state = app.state() if app.app in QT_FIELDS else {}
    if app.app in QT_FIELDS and state.get("text") != start:
        raise SetupFailed(f"the field held {state.get('text')!r:.200}")
    if app.app in OFFICE:
        # LibreOffice's field is one paragraph, the last one now, and its Qt
        # interface calls none focused before the first key.
        for pid in app.pids():
            field = focused_field(pid, timeout=0.3) or field
        result["exposed"] = field is not None
    if app.app not in QT_FIELDS and field is not None:
        held = text_of(field)
        if held.rstrip("\n") not in (start, start.rsplit("\n", 1)[-1]):
            raise SetupFailed(f"the field held {held!r:.200}")
    if app.app.endswith("password") or app.app == "konsole" or field is None:
        wanted = "refused"
    if not lets_change(app.app):
        wanted = "refused"
    result["wanted"] = wanted
    markup = state.get("html")
    report = run_fix(pasted, case["heard"], keyboard, x_env)
    pump(0.3)
    result["report"] = report
    got = report.get("outcome", {}).get("outcome")
    expected = fixed if got == "changed" else start
    now = app.state() if app.app in QT_FIELDS else {}
    if app.app in QT_FIELDS and got == "refused":
        result["untouched"] = (now.get("caret"), now.get("selected"), now.get("html")) == (
            state.get("caret"), state.get("selected"), markup)
    if app.app in QT_FIELDS and got == "changed" and markup is not None:
        result["markupKept"] = now.get("html") == markup.replace(pasted, case["fixed"])
    if app.app in QT_FIELDS and app.app.endswith("-line") and got == "changed":
        # Apps that watch textEdited learn only of a change made as a person makes it.
        result["editedSignals"] = now["edited"] - state["edited"]
    if after == "undo" and got == "changed":
        end = app.text()
        steps = []
        while len(steps) < 6 and end == fixed:
            if app.app not in QT_FIELDS:
                keyboard.tap(keyboard.END)
            keyboard.hold(keyboard.CONTROL, [keyboard.Z])
            pump(0.3)
            steps.append(app.text())
            if steps[-1] == start:
                break
        result["undoSteps"] = len(steps) if steps and steps[-1] == start else None
        result["undoTexts"] = steps
    else:
        if after == "twice" and got == "changed":
            second = run_fix(case["fixed"], "at the harbour on", keyboard, x_env)
            result["second"] = second
            pump(0.3)
            if second.get("outcome", {}).get("outcome") == "changed":
                expected = start_text + "meet me at the harbour on Friday" + kept
            else:
                got = "second " + str(second.get("outcome"))
        if after not in ("select", "caret"):
            # The next dictation lands where the last one ended.
            type_text(keyboard, x_env, TAIL)
            expected = expected[:len(expected) - len(kept)] + TAIL + kept
        end = app.text()
        if after == "bold" and got == "changed":
            markup = " ".join((copied(x_env, "text/html") or "").split())
            result["markupKept"] = f"<b>{case['fixed']}{TAIL}</b>" in markup
    result.update(expected=expected, after=end)
    result["passed"] = (got == wanted and end == expected and result.get("untouched", True)
                        and offers_text(app.app, app.platform, app.condition) in (None, result["exposed"])
                        and result.get("markupKept", True) and result.get("editedSignals") != 0
                        and ("undoTexts" not in result or result["undoSteps"] is not None))
    if app.app == "konsole" and result["exposed"]:
        result["passed"] = result["passed"] and report["outcome"]["reason"] == "terminal"
    # Text changed without being fixed, whatever the report says.
    result["damaged"] = end not in (expected, start, start + TAIL)


class GnomeWayland:
    """A headless GNOME Shell. Its keys come from Mutter's RemoteDesktop."""
    F2 = 60

    def __init__(self):
        # XWayland, which the Shell starts, needs the shared socket folder.
        os.makedirs("/tmp/.X11-unix", exist_ok=True)
        os.chmod("/tmp/.X11-unix", 0o1777)
        self.log = tempfile.NamedTemporaryFile(prefix="voco-fix-shell-", suffix=".log", delete=False)
        self.shell = subprocess.Popen(
            ["gnome-shell", "--headless", "--virtual-monitor", "1024x768", "--wayland", f"--wayland-display={DISPLAY}"],
            stdout=self.log, stderr=subprocess.STDOUT,
            env={**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1", "XDG_SESSION_TYPE": "wayland"})

    def start(self):
        deadline = time.monotonic() + 120
        while True:
            assert self.shell.poll() is None, f"The Shell exited; see {self.log.name}"
            assert time.monotonic() < deadline, "The Shell did not start"
            try:
                if not probe("StartingUp", reply="(b)")[0]:
                    break
            except GLib.Error:
                pass
            pump(0.2)
        probe("HideOverview")
        self.keyboard = Keyboard()
        pump(1)
        # XWayland's display and authority, which the Shell started: VOCO copies
        # through xclip on GNOME Wayland too, and Mutter hands the text on.
        self.x_env = {name: value for name in ("DISPLAY", "XAUTHORITY")
                      if (value := probe("Environment", GLib.Variant("(s)", (name,)), "(s)")[0])}
        self.app_env = {**self.x_env, "WAYLAND_DISPLAY": DISPLAY, "XDG_SESSION_TYPE": "wayland",
                        "XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "QT_ACCESSIBILITY": "1"}

    def activate(self, pids):
        try:
            return any(probe("ActivateWindow", GLib.Variant("(i)", (pid,)), "(b)")[0] for pid in pids)
        except GLib.Error as error:
            if os.environ.get("VOCO_FIX_DEBUG"):
                print("activate:", error.message, file=sys.stderr)
            return False

    def stop(self):
        self.shell.terminate()


class PrivateX:
    """A private Xvfb with a window manager: the X11 session, and the seat
    KWin's Wayland session runs on."""
    F2 = "F2"

    def __init__(self):
        read, write = os.pipe()
        # With a cookie, so no other harness on this machine finds a display
        # it can use.
        self.authority = os.path.join(os.environ["XDG_RUNTIME_DIR"], "xvfb-auth")
        Path(self.authority).touch(0o600)
        os.environ["XAUTHORITY"] = self.authority
        subprocess.run(["xauth", "-f", self.authority, "source", "-"], check=True, text=True,
                       input="".join(f"add :{number} . {secrets.token_hex(16)}\n" for number in range(100)))
        self.children = [subprocess.Popen(["Xvfb", "-displayfd", str(write), "-screen", "0", "1280x900x24", "-nolisten", "tcp",
                                           "-noreset", "-auth", self.authority], pass_fds=(write,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
        os.close(write)
        with open(read) as told:
            self.display = ":" + told.readline().strip()
        self.log = tempfile.NamedTemporaryFile(prefix="voco-fix-session-", suffix=".log", delete=False)
        self.keyboard = XKeyboard(self.display)
        self.desktop = os.environ.get("VOCO_FIX_X11_WM", "kwin_x11")

    def spawn(self, command, env):
        self.children.append(subprocess.Popen(command, env={**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1", **env},
                                              stdout=self.log, stderr=self.log))

    def activation_env(self, env):
        """What a login gives the services the session bus starts, the
        accessibility bus launcher among them."""
        Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "UpdateActivationEnvironment",
            GLib.Variant("(a{ss})", (env,)), None, Gio.DBusCallFlags.NONE, 3000, None)

    def start(self):
        kde = self.desktop == "kwin_x11"
        self.x_env = {"DISPLAY": self.display, "XAUTHORITY": self.authority}
        self.app_env = {**self.x_env, "XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "KDE" if kde else "Openbox"}
        if kde:
            self.app_env.update(KDE_FULL_SESSION="true", KDE_SESSION_VERSION="5")
        self.activation_env(self.app_env)
        self.spawn([self.desktop], self.app_env)
        pump(4)

    def activate(self, pids):
        for pid in pids:
            found = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid)], env=self.keyboard.env,
                                   capture_output=True, text=True).stdout.split()
            for window in found:
                if subprocess.run(["xdotool", "windowactivate", window], env=self.keyboard.env,
                                  capture_output=True).returncode == 0:
                    return True
        return False

    def stop(self):
        for child in reversed(self.children):
            child.terminate()


class KwinWayland(PrivateX):
    """KWin's Wayland session in a window of the private Xvfb, whose keys it
    reads as its seat's."""

    def start(self):
        socket = os.path.join(os.environ["XDG_RUNTIME_DIR"], DISPLAY)
        told = os.path.join(os.environ["XDG_RUNTIME_DIR"], "kwin-env")
        desktop = {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE", "KDE_FULL_SESSION": "true",
                   "KDE_SESSION_VERSION": "5"}
        # A copy has none of the file capabilities the package gives it, which
        # a container refuses to start.
        binary = os.path.join(os.environ["XDG_RUNTIME_DIR"], "kwin_wayland")
        shutil.copyfile(shutil.which("kwin_wayland"), binary)
        os.chmod(binary, 0o755)
        self.spawn([binary, "--x11-display", self.display, "--width", "1280",
                    "--height", "900", "--socket", DISPLAY, "--xwayland", "--no-lockscreen", "--no-kactivities",
                    "--no-global-shortcuts", f"sh -c 'env > {told}.part; mv {told}.part {told}; exec sleep infinity'"],
                   desktop)
        deadline = time.monotonic() + 40
        while not (os.path.exists(socket) and os.path.exists(told)):
            assert self.children[-1].poll() is None, f"KWin exited; see {self.log.name}"
            assert time.monotonic() < deadline, f"KWin did not start; see {self.log.name}"
            pump(0.2)
        given = dict(line.split("=", 1) for line in open(told).read().splitlines() if "=" in line)
        self.x_env = {name: given[name] for name in ("DISPLAY", "XAUTHORITY") if name in given}
        self.x_env["WAYLAND_DISPLAY"] = DISPLAY
        self.app_env = {**self.x_env, **desktop}
        self.activation_env(self.app_env)
        window = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(self.children[-1].pid)],
                                env=self.keyboard.env, capture_output=True, text=True).stdout.split()
        assert window, "KWin shows no window on the private X server"
        self.keyboard.run("windowfocus", window[-1])
        self.keyboard.run("mousemove", "640", "450")
        pump(1)

    def activate(self, pids):
        # KWin gives a new window the keyboard.
        return bool(pids)


def main():
    # A timeout's signal still ends the session and removes its home.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    home = prepare_home()
    # A private system bus: the Shell needs one, and this keeps it the run's own.
    system = os.path.join(os.environ["XDG_RUNTIME_DIR"], "system-test-bus")
    system_bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--address=unix:path={system}"])
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = f"unix:path={system}"
    session = {"gnome-wayland": GnomeWayland, "x11": PrivateX, "kwin-wayland": KwinWayland}[SESSION]()
    results = []
    record = open(os.environ["VOCO_FIX_RESULTS"], "a") if os.environ.get("VOCO_FIX_RESULTS") else None
    try:
        session.start()
        Atspi.init()
        for repeat in range(int(os.environ.get("VOCO_FIX_REPEATS", "1"))):
            for field in FIELDS:
                native = is_native(field)
                for name, case in (NATIVE_CASES if native else CASES).items():
                    if native:
                        app = native_parts(field)[0]
                        if case["fields"] and not {app, app.partition("-")[2]} & set(case["fields"]):
                            continue
                        result = run_native(field, name, case, session)
                    else:
                        result = run_case(field, name, case, session.keyboard, session.x_env)
                    result["repeat"] = repeat + 1
                    results.append(result)
                    mark = ("SKIP" if "skipped" in result else "FAIL" if not result.get("passed")
                            else "HIDE" if result.get("exposed") is False else "PASS")
                    extra = {key: result[key] for key in ("exposed", "platform", "setupsRetried", "undoSteps", "markupKept", "editedSignals",
                                                          "untouched", "onBus") if result.get(key) is not None}
                    print(mark, "DAMAGED" if result.get("damaged") else "", result["field"], result["case"],
                          json.dumps(result.get("report") or result.get("error") or result.get("skipped")),
                          json.dumps(extra) if native else "", flush=True)
                    if record:
                        record.write(json.dumps(result, ensure_ascii=False) + "\n")
                        record.flush()
    finally:
        session.stop()
        system_bus.terminate()
        shutil.rmtree(home, ignore_errors=True)
    ran = [r for r in results if "skipped" not in r]
    failed = [r for r in ran if not r.get("passed")]
    hidden = [r for r in ran if r.get("passed") and r.get("exposed") is False]
    print(f"{len(ran) - len(failed)} of {len(ran)} passed" + (
        f", {len(hidden)} of them refused, untouched, by an app that hides its text" if hidden else ""))
    if failed:
        print(json.dumps(failed, indent=1, ensure_ascii=False))
    sys.exit(1 if failed else 0)


main()
