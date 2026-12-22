#!/usr/bin/python3
"""Fixing text in real fields, in a headless GNOME Shell on Wayland.

    dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-browsers.py TEST_BINARY

TEST_BINARY is the desktop crate's library test binary (cargo test --lib
--no-run). For each field and case, the harness opens a synthetic window with
one focused field, pastes the text with VOCO's keys as a dictation leaves it,
runs the binary's ignored `fix_in_a_real_field` test, which makes one fix
through fix_field.rs, and reads the field back. Synthetic text only.
VOCO_FIX_FIELDS and VOCO_FIX_CASES narrow a run and VOCO_FIX_REPORT names a
JSON report; the exit is non-zero when any case fails.

Browser fields (`chromium-textarea`, `firefox-input`, `electron-password`...)
show a page this harness serves, and the page itself reports its text, caret
and focus: the harness never reads a browser through AT-SPI, because a reader
can be what switches a browser's accessibility on. VOCO_FIX_SESSION names the
session's accessibility, which decides what a browser shows:

- `ubuntu` (the default): the variables of environment.d, which every Debian
  and Ubuntu login has, QT_ACCESSIBILITY=1 among them; IsEnabled false.
- `bare`: none of those variables, as on other distributions; IsEnabled false.
- `enabled`: `bare` with org.a11y.Status IsEnabled true before the app starts.
- `gsettings`: `bare` after the command docs/everyday-use.md gives people, which
  sets GNOME's toolkit-accessibility key; the bus's launcher turns IsEnabled on.
- `enabled-late`: `bare` with IsEnabled set true just before the fix.

VS Code edits a file of its own, which the harness reads: `vscode-editor` with
its setting `editor.accessibilitySupport` on, which makes it share its text,
`vscode-default` without. What is typed after a fix must land at the caret.

A browser field the session doesn't expose must refuse and stay untouched;
that counts as SAFE, never as PASS. VOCO_FIX_CHROMIUM, VOCO_FIX_FIREFOX,
VOCO_FIX_ELECTRON and VOCO_FIX_VSCODE name the programs; a missing one is UNAVAILABLE.
"""
import http.server
import itertools
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

BINARY = sys.argv[1]
DISPLAY = os.environ.get("VOCO_FIX_DISPLAY", f"voco-fix-{os.getpid()}")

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
<method name="ClientType"><arg type="i" direction="in"/><arg type="s" direction="out"/></method>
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
    ClientType(pid) {
        const window = global.get_window_actors().map(actor => actor.meta_window)
            .find(w => w.get_pid() === pid);
        return window ? (window.get_client_type() === 0 ? 'wayland' : 'x11') : '';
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
    SHIFT, INSERT, LEFT, CONTROL, A, BACKSPACE, ENTER, L, F = \
        42, 110, 105, 29, 30, 14, 28, 38, 33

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


# The page a browser field runs in. It reports itself; nothing else reads it.
WEB_FIELDS = {
    "textarea": "<textarea id=f style='width:90%;height:200px'></textarea>",
    "input": "<input id=f type=text style='width:90%'>",
    "password": "<input id=f type=password style='width:90%'>",
    "contenteditable": "<div id=f contenteditable=true style='width:90%;height:200px'></div>",
    # As rich editors keep it: each paragraph a block of its own.
    "paragraphs": "<div id=f contenteditable=true style='width:90%;height:200px'><p><br></p></div>",
}
# More fields, such as real editors' bundles: each NAME.html of this folder is
# a field NAME, holding an element with the id f or defining vocoState().
PAGES = os.environ.get("VOCO_FIX_PAGES", "")
if PAGES:
    for page in sorted(name for name in os.listdir(PAGES) if name.endswith(".html")):
        with open(os.path.join(PAGES, page)) as source:
            WEB_FIELDS[page[:-5]] = source.read()
WEB_FIELDS["written"] = WEB_FIELDS["textarea"] + r"""<script>
// VOCO's extension writes a dictation like this (integrations/chromium/content.js).
document.getElementById('f').addEventListener('paste', event => {
  const f = event.target, text = event.clipboardData.getData('text/plain');
  if (!text.startsWith('meet me')) return;
  event.preventDefault();
  f.dispatchEvent(new InputEvent('beforeinput', {bubbles: true, cancelable: true, inputType: 'insertText', data: text}));
  f.setRangeText(text, f.selectionStart, f.selectionStart, 'end');
  f.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText', data: text}));
});
</script>"""
WEB_APPS = ("chromium", "firefox", "electron", "webkit")
VSCODE_SETTINGS = {"files.autoSave": "afterDelay", "files.autoSaveDelay": 50, "workbench.startupEditor": "none",
                   "telemetry.telemetryLevel": "off", "update.mode": "none", "security.workspace.trust.enabled": False,
                   "extensions.autoCheckUpdates": False, "chat.disableAIFeatures": True}
KEY_Q = 16
VSCODE_FIELDS = {"default": {}, "editor": {"editor.accessibilitySupport": "on"}}
WEB_PAGE = r"""<!doctype html><meta charset=utf-8><title>voco-fix-field</title>
<p>Synthetic page</p>FIELD<p>End</p>
<script>
const f = document.getElementById('f');
function state() {
  if (window.vocoState) return window.vocoState();
  if (!f) return {};
  const rich = f.isContentEditable, s = getSelection();
  let before = '', collapsed = true;
  if (!rich) {
    before = f.value.slice(0, f.selectionEnd); collapsed = f.selectionStart === f.selectionEnd;
  } else if (s.rangeCount && f.contains(s.focusNode)) {
    const all = document.createRange(); all.setStart(f, 0); all.setEnd(s.focusNode, s.focusOffset);
    before = all.toString(); collapsed = s.isCollapsed;
  }
  return {text: rich ? f.innerText : f.value, before, collapsed, html: rich ? f.innerHTML : '',
    focused: document.hasFocus() && document.activeElement === f};
}
let last = '';
function tell() {
  const now = JSON.stringify(state());
  if (now !== last) { last = now; fetch('state', {method: 'POST', body: now}).catch(() => { last = ''; }); }
}
f?.focus(); setInterval(tell, 40); tell();
</script>"""


class Pages(http.server.BaseHTTPRequestHandler):
    """Serves each case's page at /N/KIND/ and keeps what it last reported."""
    states = {}

    def do_GET(self):
        parts = self.path.split("/")
        found = len(parts) > 2 and parts[2] in WEB_FIELDS
        body = WEB_PAGE.replace("FIELD", WEB_FIELDS[parts[2]]).encode() if found else b""
        kind = "text/html"
        if found and len(parts) > 3 and parts[3]:
            name = os.path.basename(parts[3])
            found = PAGES and name in os.listdir(PAGES)
            body = open(os.path.join(PAGES, name), "rb").read() if found else b""
            kind = "text/css" if name.endswith(".css") else "text/javascript"
        self.send_response(200 if found else 404)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Pages.states[self.path.split("/")[1]] = json.loads(body)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_):
        pass


ELECTRON_MAIN = r"""
const { app, BrowserWindow } = require('electron');
app.whenReady().then(() => {
  const window = new BrowserWindow({ width: 900, height: 600 });
  window.loadURL(process.env.VOCO_FIX_URL);
});
app.on('window-all-closed', () => app.quit());
"""
FIREFOX_PREFS = {"browser.aboutwelcome.enabled": False, "browser.shell.checkDefaultBrowser": False,
                 "browser.startup.homepage_override.mstone": "ignore", "datareporting.policy.dataSubmissionEnabled": False,
                 "datareporting.policy.dataSubmissionPolicyBypassNotification": True, "app.update.enabled": False,
                 "termsofuse.bypassNotification": True, "network.proxy.type": 0,
                 "toolkit.telemetry.reportingpolicy.firstRun": False}


def program(app):
    """The browser under test, or None."""
    named = os.environ.get("VOCO_FIX_" + app.upper())
    names = {"chromium": ("google-chrome", "chromium", "chromium-browser"), "firefox": ("firefox",),
             "electron": ("electron",), "vscode": ("code",), "webkit": ("/usr/bin/python3.12",)}[app]
    return next((found for found in (shutil.which(name) for name in ([named] if named else names)) if found), None)


def web_command(app, url, folder, env):
    """A browser as a person starts it: a fresh profile, and nothing said
    about accessibility. As root, Chromium needs its sandbox off."""
    unsandboxed = ["--no-sandbox"] if os.geteuid() == 0 else []
    if app == "chromium":
        return [program(app), *unsandboxed, "--no-first-run", "--no-default-browser-check", "--password-store=basic",
                f"--user-data-dir={folder}", url]
    if app == "electron":
        with open(os.path.join(folder, "main.js"), "w") as file:
            file.write(ELECTRON_MAIN)
        with open(os.path.join(folder, "package.json"), "w") as file:
            json.dump({"name": "voco-fix-electron", "main": "main.js"}, file)
        env["VOCO_FIX_URL"] = url
        return [program(app), *unsandboxed, f"--user-data-dir={folder}/profile", folder]
    if app == "firefox":
        with open(os.path.join(folder, "user.js"), "w") as file:
            file.writelines(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n" for name, value in FIREFOX_PREFS.items())
        return [program(app), "--no-remote", "--profile", folder, url]
    env["GDK_BACKEND"] = "wayland"
    return ["/usr/bin/python3.12", "-c", WEBKIT, url]


ACCESSIBILITY_VARIABLES = ("QT_ACCESSIBILITY", "GNOME_ACCESSIBILITY", "ACCESSIBILITY_ENABLED", "NO_AT_BRIDGE",
                           "QT_LINUX_ACCESSIBILITY_ALWAYS_ON", "GTK_MODULES")
SESSION = os.environ.get("VOCO_FIX_SESSION", "ubuntu")


def session_environment():
    """The accessibility variables a login session gives its apps."""
    assert SESSION in ("ubuntu", "bare", "enabled", "enabled-late", "gsettings"), SESSION
    if SESSION != "ubuntu":
        return {}
    generator = "/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator"
    lines = subprocess.check_output([generator], text=True).splitlines()
    return dict(line.split("=", 1) for line in lines if line.split("=", 1)[0] in ACCESSIBILITY_VARIABLES)


def accessibility(value=None):
    """org.a11y.Status, set by the harness where the session asks for it."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def call(method, params):
        return bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", method, params, None,
                             Gio.DBusCallFlags.NONE, 5000, None)
    if value is not None:
        call("Set", GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", value))))
    return {name: call("Get", GLib.Variant("(ss)", ("org.a11y.Status", name))).unpack()[0]
            for name in ("IsEnabled", "ScreenReaderEnabled")}


WEBKIT = r"""
import gi, sys
gi.require_version("Gtk", "3.0"); gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2
window = Gtk.Window(title="voco-fix-field"); window.set_default_size(700, 300)
view = WebKit2.WebView(); window.add(view); window.connect("destroy", Gtk.main_quit)
def loaded(view, event):
    if event == WebKit2.LoadEvent.FINISHED:
        view.grab_focus()
        view.evaluate_javascript("document.getElementById('f').focus()", -1, None, None, None, None, None)
view.connect("load-changed", loaded)
view.load_uri(sys.argv[1])
window.show_all(); Gtk.main()
"""


def launch(field, env):
    """The field's window, which the probe activates by its process."""
    if field in ("gedit", "gnome-text-editor"):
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
HEARD_BACK = "at the beach on"

# name: (text before the paste, what to do after it, expected field text, expected outcome)
CASES_ALL = {
    "fixes": ("Dear Sam, ", None, "Dear Sam, " + FIXED, "changed"),
    "after-a-line": ("Hello\n", None, "Hello\n" + FIXED, "changed"),
    "accented": ("Café rendez-vous: ", None, "Café rendez-vous: " + FIXED, "changed"),
    "selection": ("Dear Sam, ", "select", "Dear Sam, " + PASTED, "refused"),
    "caret-moved": ("Dear Sam, ", "caret", "Dear Sam, " + PASTED, "refused"),
    "typed-after": ("Dear Sam, ", "type", "Dear Sam, " + PASTED + " ok", "refused"),
    "emoji-before": ("Hi 🙂 ", None, "Hi 🙂 " + FIXED, "changed"),
    "many-emoji": ("🙂 👩‍👩‍👧 😀😀 ok ", None, "🙂 👩‍👩‍👧 😀😀 ok " + FIXED, "changed"),
    # Browsers only: the keys have moved to the address bar, the find bar or
    # another window, while the page's field may still say it is focused.
    "address-bar": ("Dear Sam, ", "address-bar", "Dear Sam, " + PASTED, "refused"),
    "find-bar": ("Dear Sam, ", "find-bar", "Dear Sam, " + PASTED, "refused"),
    "other-window": ("Dear Sam, ", "other-window", "Dear Sam, " + PASTED, "refused"),
    "unreadable-window": ("Dear Sam, ", "unreadable-window", "Dear Sam, " + PASTED, "refused"),
    "twice": ("Dear Sam, ", "twice", "Dear Sam, " + PASTED, "changed"),
    "text-after": ("Dear Sam, ", "inside", "Dear Sam, " + FIXED + " 🙂 Best, Al", "changed"),
}
AFTER = " 🙂 Best, Al"
BROWSER_CASES = ("address-bar", "find-bar", "other-window", "unreadable-window")
CASES = {name: case for name, case in CASES_ALL.items()
         if name in os.environ.get("VOCO_FIX_CASES", " ".join(CASES_ALL)).split()}
FIELDS = os.environ.get("VOCO_FIX_FIELDS",
                        " ".join(f"{app}-{kind}" for app in ("chromium", "electron", "firefox", "webkit")
                                 for kind in ("textarea", "input", "password", "contenteditable", "paragraphs"))).split()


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


def run_fix(keyboard, x_env, pasted=PASTED, heard=HEARD):
    """One fix by the test binary, in whatever field has focus."""
    folder = tempfile.mkdtemp(prefix="voco-fix-paste-")
    output = tempfile.TemporaryFile(mode="w+")
    child = subprocess.Popen([BINARY, "--ignored", "--exact", "fix_field::tests::fix_in_a_real_field", "--nocapture"],
                             env={**os.environ, "VOCO_FIX_E2E_PASTED": pasted, "VOCO_FIX_E2E_HEARD": heard,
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
    return report


def flat(text):
    """Text as a person reads it: a rich field's blocks end in one newline,
    or two, and it keeps spaces at an edge as no-break spaces."""
    lines = text.replace("\u00a0", " ").rstrip("\n").split("\n")
    return "\n".join(line for line in lines if line)


def web_case(field_name, name, case, keyboard, x_env, number, port):
    """One case, set up again when a set-up paste went wrong: the harness's
    own clipboard now and then arrives late. The fix itself runs once."""
    for again in range(4):
        result = web_once(field_name, name, case, keyboard, x_env, f"{number}.{again}", port)
        if "setup" not in result:
            break
    return {**result, "setupRetries": again}


def web_once(field_name, name, case, keyboard, x_env, number, port):
    app, kind = field_name.split("-", 1)
    result = {"field": field_name, "case": name}
    if program(app) is None:
        return {**result, "unavailable": f"no {app}"}
    folder = tempfile.mkdtemp(prefix="voco-fix-profile-")
    env = {name: value for name, value in os.environ.items()
           if name not in ACCESSIBILITY_VARIABLES and not name.lower().endswith("_proxy")}
    env.update(session_environment(), WAYLAND_DISPLAY=DISPLAY, XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="GNOME",
               **x_env)
    log = open(os.path.join(folder, "app.log"), "w")
    child = subprocess.Popen(web_command(app, f"http://127.0.0.1:{port}/{number}/{kind}/", folder, env), env=env,
                             stdout=log, stderr=log, start_new_session=True)
    try:
        return web_attempt(child, result, kind, case, keyboard, x_env, number)
    except GLib.Error as error:
        return {**result, "error": error.message}
    finally:
        # Its own session, so this ends only what this case started.
        for sign in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(child.pid, sign)
                child.wait(4)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass
        log.close()
        shutil.rmtree(folder, ignore_errors=True)
        pump(0.2)


def web_attempt(app, result, kind, case, keyboard, x_env, number):
    before, after, expected, outcome = case
    single = kind in ("input", "password")

    def state():
        return Pages.states.get(number, {})
    deadline = time.monotonic() + 40
    while not state().get("focused"):
        if time.monotonic() > deadline or app.poll() is not None:
            return {**result, "error": f"the page never had focus: {state()}, exit {app.poll()}"}
        try:
            probe("ActivateWindow", GLib.Variant("(i)", (app.pid,)), "(b)")
        except GLib.Error:
            pass
        pump(0.3)
    result["client"] = probe("ClientType", GLib.Variant("(i)", (app.pid,)), "(s)")[0]
    pump(0.5)
    # A person's own text, then VOCO's paste.
    if after == "inside":
        type_text(keyboard, x_env, AFTER)
        keyboard.hold(None, [keyboard.LEFT] * len(AFTER))
    lines = before.split("\n")
    for index, line in enumerate(lines):
        if index and not single:
            keyboard.tap(keyboard.ENTER)
            pump(0.1)
        if line:
            type_text(keyboard, x_env, line)
    type_text(keyboard, x_env, PASTED)
    if after == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif after == "caret":
        keyboard.hold(None, [keyboard.LEFT] * 3)
    elif after == "type":
        type_text(keyboard, x_env, " ok")
    elif after in ("address-bar", "find-bar"):
        keyboard.hold(keyboard.CONTROL, [keyboard.L if after == "address-bar" else keyboard.F])
    other = open_other(after, x_env) if after in ("other-window", "unreadable-window") else None
    try:
        return web_fix(result, kind, state, before, after, expected, outcome, keyboard, x_env)
    finally:
        if other:
            other.terminate()
            other.wait()


def vscode_case(field_name, name, case, keyboard, x_env):
    """One case in VS Code's editor, set up again as web_case does."""
    for again in range(4):
        result = vscode_once(field_name, name, case, keyboard, x_env)
        if "setup" not in result:
            break
    return {**result, "setupRetries": again}


def vscode_once(field_name, name, case, keyboard, x_env):
    before, after, expected, outcome = case
    result = {"field": field_name, "case": name}
    if program("vscode") is None:
        return {**result, "unavailable": "no vscode"}
    folder = tempfile.mkdtemp(prefix="voco-fix-vscode-")
    os.makedirs(os.path.join(folder, "user", "User"))
    with open(os.path.join(folder, "user", "User", "settings.json"), "w") as file:
        json.dump({**VSCODE_SETTINGS, **VSCODE_FIELDS[field_name.split("-", 1)[1]]}, file)
    path = os.path.join(folder, "note.txt")
    open(path, "w").close()

    def text():
        with open(path) as file:
            return file.read()
    env = {name: value for name, value in os.environ.items()
           if name not in ACCESSIBILITY_VARIABLES and not name.lower().endswith("_proxy")}
    env.update(session_environment(), WAYLAND_DISPLAY=DISPLAY, XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="GNOME",
               **x_env)
    log = open(os.path.join(folder, "app.log"), "w")
    unsandboxed = ["--no-sandbox"] if os.geteuid() == 0 else []
    child = subprocess.Popen([program("vscode"), *unsandboxed, "--disable-gpu", "--password-store=basic",
                              f"--user-data-dir={folder}/user",
                              f"--extensions-dir={folder}/extensions", "--skip-welcome", "--skip-release-notes", path],
                             env=env, stdout=log, stderr=log, start_new_session=True)
    try:
        # Its editor takes no key yet when its window opens.
        started, deadline = time.monotonic(), time.monotonic() + 60
        while time.monotonic() < deadline:
            if (probe("ActivateWindow", GLib.Variant("(i)", (child.pid,)), "(b)")[0]
                    and time.monotonic() > started + 8):
                break
            pump(0.3)
        else:
            return {**result, "error": "VS Code opened no window"}
        result["client"] = probe("ClientType", GLib.Variant("(i)", (child.pid,)), "(s)")[0]
        if after == "inside":
            type_text(keyboard, x_env, AFTER)
            keyboard.hold(None, [keyboard.LEFT] * len(AFTER))
        for index, line in enumerate(before.split("\n")):
            if index:
                keyboard.tap(keyboard.ENTER)
                pump(0.1)
            if line:
                type_text(keyboard, x_env, line)
        type_text(keyboard, x_env, PASTED)
        if after == "select":
            keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
        elif after == "caret":
            keyboard.hold(None, [keyboard.LEFT] * 3)
        elif after == "type":
            type_text(keyboard, x_env, " ok")
        pump(0.8)
        start = text()
        if start != before + PASTED + {"inside": AFTER, "type": " ok"}.get(after, ""):
            return {**result, "setup": True, "error": f"the file isn't as set up: {start!r}"}
        report, final = run_fix(keyboard, x_env), FIXED
        if after == "twice" and report.get("outcome", {}).get("outcome") == "changed":
            report, final = run_fix(keyboard, x_env, FIXED, HEARD_BACK), PASTED
        pump(0.6)
        end = text()
        type_text(keyboard, x_env, " on")
        pump(0.6)
        typed_on = text()
        result.update(report=report, before=start, after=end, typedOn=typed_on)
        got = report.get("outcome", {}).get("outcome")
        result["safe"] = outcome == "changed" and got == "refused" and end == start
        result["passed"] = got == outcome and end == expected and (
            got != "changed" or typed_on == before + final + " on" + (AFTER if after == "inside" else ""))
        return result
    except GLib.Error as error:
        return {**result, "error": error.message}
    finally:
        # Asked to quit first: GNOME Shell 46 crashed when it was killed.
        keyboard.hold(keyboard.CONTROL, [KEY_Q])
        try:
            child.wait(6)
        except subprocess.TimeoutExpired:
            pass
        pump(0.5)
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait()
        log.close()
        shutil.rmtree(folder, ignore_errors=True)
        pump(0.3)


def open_other(which, x_env):
    """Another app's window, active: one the interface shows, or an X11 one
    it doesn't."""
    command = ["xterm"] if which == "unreadable-window" else ["/usr/bin/python3.12", "-c", FIELD, "4", "entry"]
    env = {**os.environ, "WAYLAND_DISPLAY": DISPLAY, "GDK_BACKEND": "wayland", **x_env}
    other = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 15
    while not probe("ActivateWindow", GLib.Variant("(i)", (other.pid,)), "(b)")[0]:
        assert time.monotonic() < deadline, "the other window never opened"
        pump(0.2)
    return other


def web_fix(result, kind, state, before, after, expected, outcome, keyboard, x_env):
    single = kind in ("input", "password")
    pump(0.6 if after in BROWSER_CASES else 0.3)
    start = state()
    want_start = before + PASTED + {"inside": AFTER, "type": " ok"}.get(after, "")
    if single:
        want_start, expected = (text.replace("\n", "") for text in (want_start, expected))
    # A password input moves by its own steps around an emoji; it only has to
    # hold the dictation.
    wrong = PASTED not in start["text"] if kind == "password" else flat(start["text"]) != want_start
    if wrong or start["focused"] == (after in BROWSER_CASES):
        return {**result, "setup": True, "error": f"the field isn't as set up: {start}"}
    if SESSION == "enabled-late":
        accessibility(True)
        pump(float(os.environ.get("VOCO_FIX_LATE_WAIT", "0")))
    status = accessibility()
    report = run_fix(keyboard, x_env)
    final = FIXED
    if after == "twice" and report.get("outcome", {}).get("outcome") == "changed":
        # The second fix starts from the first one's text and caret.
        report, final = run_fix(keyboard, x_env, FIXED, HEARD_BACK), PASTED
    pump(0.4)
    end = state()
    if SESSION == "enabled-late":
        accessibility(False)
    else:
        result["statusKept"] = accessibility() == status
    result.update(report=report, before=start["text"], after=end["text"])
    if os.environ.get("VOCO_FIX_DEBUG"):
        print("START", start, "\nEND", end, file=sys.stderr)
    got = report.get("outcome", {})
    untouched = end == start
    kept = result.get("statusKept", True)
    if kind == "password" and after not in BROWSER_CASES:
        result["passed"] = got.get("outcome") == "refused" and untouched and kept
        result["safe"] = result["passed"] and got.get("reason") != "password"
    elif outcome == "changed":
        # The next dictation lands at the caret, so it must stand where the
        # paste ended, with nothing selected.
        caret = flat(end["before"]).endswith(final) and end["collapsed"]
        result["passed"] = got.get("outcome") == "changed" and flat(end["text"]) == expected and caret and kept
        result["safe"] = got.get("outcome") == "refused" and untouched and kept
    else:
        result["passed"] = got.get("outcome") == "refused" and untouched and kept
        # Without the field's text a refusal shows nothing about this case,
        # except where the keys went elsewhere, which is what it is about.
        result["safe"] = (result["passed"] and after not in BROWSER_CASES
                          and got.get("reason") in ("noField", "notShared", "unreadable"))
    if not (result["passed"] or result["safe"]):
        result["html"] = [start["html"], end["html"]]
    return result


def run_case(field_name, name, case, keyboard, x_env):
    """As web_case: a set-up paste that went wrong is made again."""
    for again in range(4):
        result = run_once(field_name, name, case, keyboard, x_env)
        if "setup" not in result:
            break
    return {**result, "setupRetries": again}


def run_once(field_name, name, case, keyboard, x_env):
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
    if after == "inside":
        type_text(keyboard, x_env, AFTER)
        keyboard.hold(None, [keyboard.LEFT] * len(AFTER))
    type_text(keyboard, x_env, before + PASTED)
    if after == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif after == "caret":
        keyboard.hold(None, [keyboard.LEFT] * 3)
    elif after == "type":
        type_text(keyboard, x_env, " ok")
    pump(0.3)
    start = text_of(field)
    if not result["field"].endswith("password") and \
            start != before + PASTED + {"inside": AFTER, "type": " ok"}.get(after, ""):
        return {**result, "setup": True, "error": f"the field isn't as set up: {start!r}"}
    if after == "twice":
        result["first"] = run_fix(keyboard, x_env)
    if os.environ.get("VOCO_FIX_DEBUG"):
        print("FIELD", field.get_role_name(), repr(start), Atspi.Text.get_caret_offset(field),
              Atspi.Text.get_character_count(field), field.get_interfaces(), file=sys.stderr)
        node, chain = field, []
        while node is not None and len(chain) < 15:
            chain.append(f"{node.get_role_name()}@{node.get_process_id()} kids={node.get_child_count()} "
                         f"{[st.value_nick for st in node.get_state_set().get_states() if st.value_nick in ('showing', 'focused', 'active', 'visible')]}")
            node = node.get_parent()
        print("CHAIN", chain, file=sys.stderr)
    report = run_fix(keyboard, x_env, *((FIXED, HEARD_BACK) if after == "twice" else ()))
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
    native = "3-entry 3-textview 4-entry 4-textview 3-password gedit gnome-text-editor".split()
    for field in FIELDS:
        app, _, kind = field.partition("-")
        assert (field in native or app in WEB_APPS and kind in WEB_FIELDS
                or app == "vscode" and kind in VSCODE_FIELDS), f"No field is named {field}"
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
        pages = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=pages.serve_forever, daemon=True).start()
        if SESSION == "enabled":
            accessibility(True)
        if SESSION == "gsettings":
            subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "toolkit-accessibility", "true"], check=True)
            pump(1)
        print("SESSION", SESSION, json.dumps({"environment": session_environment(), "status": accessibility()}), flush=True)
        results = []
        for number, (field, (name, case)) in enumerate(itertools.product(FIELDS, CASES.items())):
            app, _, kind = field.partition("-")
            if name in BROWSER_CASES and (app not in ("chromium", "firefox", "electron")
                                          or app == "electron" and name.endswith("-bar")):
                continue
            # A terminal sends the arrow keys to its program.
            if kind == "xterm" and name == "caret-moved":
                continue
            if app == "vscode":
                results.append(vscode_case(field, name, case, keyboard, x_env))
            elif app in WEB_APPS and kind in WEB_FIELDS:
                results.append(web_case(field, name, case, keyboard, x_env, number, pages.server_port))
            else:
                results.append(run_case(field, name, case, keyboard, x_env))
            show(results[-1])
    finally:
        shell.terminate()
        system_bus.terminate()
        shutil.rmtree(home, ignore_errors=True)
    failed = [r for r in results if mark(r) == "FAIL"]
    counts = {name: sum(mark(r) == name for r in results) for name in ("PASS", "SAFE", "FAIL", "UNAVAILABLE")}
    print(f"{SESSION}: {counts['PASS']} of {len(results)} passed; {counts['SAFE']} refused safely, untouched; "
          f"{counts['UNAVAILABLE']} unavailable; {counts['FAIL']} failed; "
          f"{sum(r.get('setupRetries', 0) for r in results)} set-ups made again")
    if os.environ.get("VOCO_FIX_REPORT"):
        with open(os.environ["VOCO_FIX_REPORT"], "w") as file:
            json.dump({"session": SESSION, "results": results}, file, indent=1, ensure_ascii=False)
    if failed:
        print(json.dumps(failed, indent=1, ensure_ascii=False))
    sys.exit(1 if failed else 0)


def mark(result):
    if "unavailable" in result:
        return "UNAVAILABLE"
    if result.get("safe"):
        return "SAFE"
    return "PASS" if result.get("passed") else "FAIL"


def show(result):
    print(mark(result), result["field"], result["case"],
          json.dumps(result.get("report") or result.get("error") or result.get("unavailable")), flush=True)


if __name__ == "__main__":
    main()
