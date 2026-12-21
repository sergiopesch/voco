#!/usr/bin/python3
"""Fixing text in real GTK fields, in a headless GNOME Shell on Wayland.

    dbus-run-session -- /usr/bin/python3 scripts/test-fix-text.py TEST_BINARY

TEST_BINARY is the desktop crate's library test binary (cargo test --lib
--no-run). For each field and case, the harness opens a synthetic window with
one focused GTK field, writes the text VOCO would have pasted through AT-SPI,
runs the binary's ignored `fix_in_a_real_field` test, which makes one fix
through fix_field.rs, and reads the field back. Synthetic text only; the
harness sends no keys, so the select-and-paste rung ends as a paste held back.
Writes a JSON report beside a non-zero exit when any case fails.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

BINARY = sys.argv[1]
DISPLAY = "voco-fix-test"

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
    SHIFT, INSERT, LEFT, CONTROL, A, BACKSPACE = 42, 110, 105, 29, 30, 14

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


def x_display():
    """XWayland's display and authority, which the Shell started: VOCO copies
    through xclip on GNOME Wayland too, and Mutter hands the text on."""
    sockets = sorted(os.listdir("/tmp/.X11-unix"), key=lambda name: os.stat(os.path.join("/tmp/.X11-unix", name)).st_mtime)
    runtime = os.environ["XDG_RUNTIME_DIR"]
    authorities = sorted((name for name in os.listdir(runtime) if name.startswith(".mutter-Xwaylandauth.")),
                         key=lambda name: os.stat(os.path.join(runtime, name)).st_mtime)
    env = {"DISPLAY": ":" + sockets[-1].lstrip("X")}
    if authorities:
        env["XAUTHORITY"] = os.path.join(runtime, authorities[-1])
    return env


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
    """Copies as VOCO does on GNOME Wayland, an xclip that holds the text."""
    copier = subprocess.Popen(["xclip", "-selection", "clipboard", "-in", "-quiet"], stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **x_env})
    copier.stdin.write(text.encode())
    copier.stdin.close()
    pump(0.2)
    return copier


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
    if node is None or depth > 30:
        return None
    try:
        states = node.get_state_set()
        if states.contains(Atspi.StateType.FOCUSED) and states.contains(Atspi.StateType.EDITABLE):
            return node
        for index in range(node.get_child_count()):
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
            def dump(node, depth=0):
                states = [state.value_nick for state in node.get_state_set().get_states()]
                print("  " * depth, node.get_role_name(), states, file=sys.stderr)
                for index in range(min(node.get_child_count(), 20)):
                    dump(node.get_child_at_index(index), depth + 1)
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
        x_env = x_display()
        Atspi.init()
        results = [run_case(field, name, case, keyboard, x_env) for field in FIELDS for name, case in CASES.items()]
    finally:
        shell.terminate()
        system_bus.terminate()
        shutil.rmtree(home, ignore_errors=True)
    for result in results:
        mark = "PASS" if result.get("passed") else "FAIL"
        print(mark, result["field"], result["case"], json.dumps(result.get("report") or result.get("error")))
    failed = [r for r in results if not r.get("passed")]
    print(f"{len(results) - len(failed)} of {len(results)} passed")
    if failed:
        print(json.dumps(failed, indent=1, ensure_ascii=False))
    sys.exit(1 if failed else 0)


main()
