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

VOCO_FIX_URLS names real web apps that this machine serves, as NAME=ADDRESS, for
fields `electron-NAME`; {n} in an address is a number of each case's own, and
VOCO_FIX_FOCUS a script that gives the field the focus.

A browser field the session doesn't expose must refuse and stay untouched;
that counts as SAFE, never as PASS. VOCO_FIX_CHROMIUM, VOCO_FIX_FIREFOX,
VOCO_FIX_ELECTRON and VOCO_FIX_VSCODE name the programs; a missing one is UNAVAILABLE.
"""
import contextlib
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fix_text_session import (  # noqa: E402
    DISPLAY, FIXED, PASTED, PYTHON, GnomeWayland, active, chosen, focused_field, gtk_field, private, probe, pump, run_fix, stutters,
    text_of, type_text,
)
from gi.repository import Atspi, Gio, GLib  # noqa: E402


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
# Real web apps this machine serves, NAME=ADDRESS each: Electron opens them, and
# its own process reads the field with the focus and reports it.
URLS = dict(pair.split("=", 1) for pair in os.environ.get("VOCO_FIX_URLS", "").split())
WEB_FIELDS.update(dict.fromkeys(URLS, ""))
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
const read = `(() => {
  let doc = document, field = doc.activeElement;
  while (field?.tagName === 'IFRAME' && field.contentDocument) { doc = field.contentDocument; field = doc.activeElement; }
  if (!field || !(field.isContentEditable || 'selectionEnd' in field)) return {};
  const s = doc.getSelection(), all = doc.createRange();
  const lines = part => { const box = doc.createElement('div'); box.append(part); return [...box.children].some(
    c => /^(DIV|P)$/.test(c.tagName)) ? [...box.children].map(c => c.textContent).join('\\n') : box.textContent; };
  let text, before, collapsed;
  if (field.isContentEditable) {
    if (!s.rangeCount) return {};
    all.setStart(field, 0); all.setEnd(s.focusNode, s.focusOffset);
    before = lines(all.cloneContents()); collapsed = s.isCollapsed;
    all.selectNodeContents(field); text = lines(all.cloneContents());
  } else {
    text = field.value; before = text.slice(0, field.selectionEnd); collapsed = field.selectionStart === field.selectionEnd;
  }
  return { text, before, collapsed, html: '', focused: doc.hasFocus() };
})()`;
app.whenReady().then(() => {
  const window = new BrowserWindow({ width: 900, height: 600 });
  window.loadURL(process.env.VOCO_FIX_URL);
  const to = process.env.VOCO_FIX_REPORT_TO;
  if (to) {
    const web = window.webContents;
    web.on('did-finish-load', () => web.executeJavaScript(process.env.VOCO_FIX_FOCUS || '0', true).catch(() => {}));
    setInterval(() => web.executeJavaScript(read).then(
      state => fetch(to, { method: 'POST', body: JSON.stringify(state) })).catch(() => {}), 60);
  }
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
             "electron": ("electron",), "vscode": ("code",), "webkit": (PYTHON,)}[app]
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
        name = url.rstrip("/").rsplit("/", 1)[1]
        if name in URLS:
            # Each case opens a document of its own, where the address has {n}.
            number = url.split("/")[3]
            env["VOCO_FIX_REPORT_TO"] = url + "state"
            env["VOCO_FIX_URL"] = URLS[name].replace("{n}", number.replace(".", "-"))
        return [program(app), *unsandboxed, f"--user-data-dir={folder}/profile", folder]
    if app == "firefox":
        with open(os.path.join(folder, "user.js"), "w") as file:
            file.writelines(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n" for name, value in FIREFOX_PREFS.items())
        return [program(app), "--no-remote", "--profile", folder, url]
    env["GDK_BACKEND"] = "wayland"
    return [PYTHON, "-c", WEBKIT, url]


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
        return gtk_field(*field.split("-"), env)
    return subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


HEARD_BACK = "at the beach on"
# What a dictation leaves: one paste for each piece, and a space at Stop.
PIECES = ("Meet me", " at the beach", " on Friday.", " ")
DICTATED = "".join(PIECES)
DICTATED_FIXED = DICTATED.replace("beach", "pier")

# name: (text before the paste, what to do after it, expected field text, expected outcome)
CASES_ALL = {
    "fixes": ("Dear Sam, ", None, "Dear Sam, " + FIXED, "changed"),
    "dictated": ("Dear Sam, ", "dictated", "Dear Sam, " + DICTATED_FIXED, "changed"),
    "after-a-line": ("Hello\n", None, "Hello\n" + FIXED, "changed"),
    "accented": ("Café rendez-vous: ", None, "Café rendez-vous: " + FIXED, "changed"),
    "selection": ("Dear Sam, ", "select", "Dear Sam, " + PASTED, "refused"),
    "caret-moved": ("Dear Sam, ", "caret", "Dear Sam, " + PASTED, "refused"),
    "caret-first": ("Dear Sam, ", "caret-first", "Dear Sam, " + PASTED, "refused"),
    "typed-after": ("Dear Sam, ", "type", "Dear Sam, " + PASTED + " ok", "refused"),
    "emoji-before": ("Hi 🙂 ", None, "Hi 🙂 " + FIXED, "changed"),
    "many-emoji": ("🙂 👩‍👩‍👧 😀😀 ok ", None, "🙂 👩‍👩‍👧 😀😀 ok " + FIXED, "changed"),
    # Browsers only: the keys have moved to the address bar, the find bar or
    # another window, while the page's field may still say it is focused.
    "address-bar": ("Dear Sam, ", "address-bar", "Dear Sam, " + PASTED, "refused"),
    "find-bar": ("Dear Sam, ", "find-bar", "Dear Sam, " + PASTED, "refused"),
    "other-window": ("Dear Sam, ", "other-window", "Dear Sam, " + PASTED, "refused"),
    "unreadable-window": ("Dear Sam, ", "unreadable-window", "Dear Sam, " + PASTED, "refused"),
    # They move there while they speak, after VOCO has found the field.
    "address-bar-speaking": ("Dear Sam, ", "address-bar", "Dear Sam, " + PASTED, "refused"),
    "find-bar-speaking": ("Dear Sam, ", "find-bar", "Dear Sam, " + PASTED, "refused"),
    "other-window-speaking": ("Dear Sam, ", "other-window", "Dear Sam, " + PASTED, "refused"),
    "twice": ("Dear Sam, ", "twice", "Dear Sam, " + PASTED, "changed"),
    "text-after": ("Dear Sam, ", "inside", "Dear Sam, " + FIXED + " 🙂 Best, Al", "changed"),
    # A page of cells: the dictation fills the chosen one, whose keys mean cells.
    "cell": ("", None, PASTED, "refused"),
}
AFTER = " 🙂 Best, Al"
AWAY = ("address-bar", "find-bar", "other-window", "unreadable-window")
BROWSER_CASES = (*AWAY, "address-bar-speaking", "find-bar-speaking", "other-window-speaking")
CASES = {name: CASES_ALL[name] for name in chosen("VOCO_FIX_CASES", CASES_ALL)}
GTK = "3-entry 3-textview 4-entry 4-textview 3-password gedit gnome-text-editor".split()
FIELDS = chosen("VOCO_FIX_FIELDS",
                [*(f"{app}-{kind}" for app in WEB_APPS for kind in WEB_FIELDS), *(f"vscode-{kind}" for kind in VSCODE_FIELDS),
                 *GTK],
                [f"{app}-{kind}" for app in ("chromium", "electron", "firefox", "webkit")
                 for kind in ("textarea", "input", "password", "contenteditable", "paragraphs")])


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


def processes(session):
    """An app's processes: each web case starts one in a session of its own."""
    found = []
    for name in filter(str.isdigit, os.listdir("/proc")):
        with contextlib.suppress(OSError):
            if os.getsid(int(name)) == session:
                found.append(int(name))
    return found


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
    for piece in PIECES if after == "dictated" else (PASTED,):
        type_text(keyboard, x_env, piece)
    if after == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif after in ("caret", "caret-first"):
        keyboard.hold(None, [keyboard.LEFT] * (3 if after == "caret" else len(before + PASTED)))
    elif after == "type":
        type_text(keyboard, x_env, " ok")
    others = []

    def turn_away():
        if after in ("address-bar", "find-bar"):
            keyboard.hold(keyboard.CONTROL, [keyboard.L if after == "address-bar" else keyboard.F])
        elif after in AWAY:
            others.append(open_other(after, x_env))
    speaking = result["case"].endswith("-speaking")
    if not speaking:
        turn_away()
    try:
        return web_fix(result, kind, state, before, after, expected, outcome, keyboard, x_env,
                       {"speaking": turn_away} if speaking else None, pids=processes(app.pid))
    finally:
        for other in others:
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
    pasted, fixed = (DICTATED, DICTATED_FIXED) if after == "dictated" else (PASTED, FIXED)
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
        for piece in PIECES if after == "dictated" else (PASTED,):
            type_text(keyboard, x_env, piece)
        if after == "select":
            keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
        elif after in ("caret", "caret-first"):
            keyboard.hold(None, [keyboard.LEFT] * (3 if after == "caret" else len(before + PASTED)))
        elif after == "type":
            type_text(keyboard, x_env, " ok")
        pump(0.8)
        start = text()
        if start != before + pasted + {"inside": AFTER, "type": " ok"}.get(after, ""):
            return {**result, "setup": True, "error": f"the file isn't as set up: {start!r}"}
        report, final = run_fix(keyboard, x_env, pasted), fixed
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
    env = {**os.environ, "WAYLAND_DISPLAY": DISPLAY, "GDK_BACKEND": "wayland", **x_env}
    other = (subprocess.Popen(["xterm"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             if which == "unreadable-window" else gtk_field("4", "entry", env))
    deadline = time.monotonic() + 15
    while not probe("ActivateWindow", GLib.Variant("(i)", (other.pid,)), "(b)")[0]:
        assert time.monotonic() < deadline, "the other window never opened"
        pump(0.2)
    return other


def web_fix(result, kind, state, before, after, expected, outcome, keyboard, x_env, meanwhile=None, pids=()):
    single = kind in ("input", "password")
    pump(0.6 if after in AWAY else 0.3)
    start = state()
    pasted, final = (DICTATED, DICTATED_FIXED) if after == "dictated" else (PASTED, FIXED)
    want_start = before + pasted + {"inside": AFTER, "type": " ok"}.get(after, "")
    if single:
        want_start, expected = (text.replace("\n", "") for text in (want_start, expected))
    # innerText leaves out a last space the page doesn't draw; `before` has it.
    read = (lambda text: flat(text).rstrip(" ")) if after == "dictated" else flat
    # A password input moves by its own steps around an emoji; it only has to
    # hold the dictation.
    wrong = pasted not in start["text"] if kind == "password" else read(start["text"]) != read(want_start)
    whole = read(start["text"])
    if wrong and whole.replace(" ", "") == read(want_start).replace(" ", "") and whole.count(read(pasted)) == 1:
        # An editor that reads a paste as Markdown drops the space at the end of
        # the person's own text; the dictation itself is whole.
        wrong, expected = False, whole.replace(read(pasted), read(final))
    if wrong or start["focused"] == (after in AWAY and not meanwhile):
        return {**result, "setup": True, "error": f"the field isn't as set up: {start}"}
    if SESSION == "enabled-late":
        accessibility(True)
        pump(float(os.environ.get("VOCO_FIX_LATE_WAIT", "0")))
    status = accessibility()
    with stutters(pids):
        report = run_fix(keyboard, x_env, pasted, meanwhile=meanwhile)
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
    # The page lost the focus as they turned away.
    untouched = {**end, "focused": None} == {**start, "focused": None} if meanwhile else end == start
    kept = result.get("statusKept", True)
    if kind == "password" and after not in AWAY:
        result["passed"] = got.get("outcome") == "refused" and untouched and kept
        result["safe"] = result["passed"] and got.get("reason") != "password"
    elif outcome == "changed":
        # The next dictation lands at the caret, so it must stand where the
        # paste ended, with nothing selected.
        # An editor that threw away the dictation's last space may get it back.
        trim = str.rstrip if after == "dictated" and not flat(start["before"]).endswith(" ") else str
        caret = trim(flat(end["before"])).endswith(trim(final)) and end["collapsed"]
        result["passed"] = got.get("outcome") == "changed" and read(end["text"]) == read(expected) and caret and kept
        result["safe"] = got.get("outcome") == "refused" and untouched and kept
    else:
        result["passed"] = got.get("outcome") == "refused" and untouched and kept
        # Without the field's text a refusal shows nothing about this case,
        # except where the keys went elsewhere, which is what it is about.
        result["safe"] = (result["passed"] and after not in AWAY
                          and got.get("reason") in ("noField", "notShared", "unreadable", "hiddenField", "hiddenInVsCode"))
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
    pasted = DICTATED if after == "dictated" else PASTED
    type_text(keyboard, x_env, before)
    for piece in PIECES if after == "dictated" else (PASTED,):
        type_text(keyboard, x_env, piece)
    if after == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif after == "caret":
        keyboard.hold(None, [keyboard.LEFT] * 3)
    elif after == "type":
        type_text(keyboard, x_env, " ok")
    pump(0.3)
    start = text_of(field)
    if not result["field"].endswith("password") and \
            start != before + pasted + {"inside": AFTER, "type": " ok"}.get(after, ""):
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
    report = run_fix(keyboard, x_env, *((FIXED, HEARD_BACK) if after == "twice" else (pasted,)))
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
    with private(GnomeWayland) as session:
        keyboard, x_env = session.keyboard, session.x_env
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
            if kind in URLS and app != "electron":
                sys.exit("VOCO_FIX_URLS are for electron-NAME fields")
            if name in BROWSER_CASES and (app not in ("chromium", "firefox", "electron")
                                          or app == "electron" and "-bar" in name):
                continue
            # A page of cells takes one paste for each cell, and is no text.
            if (name == "cell") != kind.endswith("sheet") and app in WEB_APPS:
                continue
            if name == "cell" and app not in WEB_APPS:
                continue
            # A terminal sends the arrow keys to its program.
            if kind == "xterm" and name in ("caret-moved", "caret-first", "selection", "text-after"):
                continue
            if app == "vscode":
                results.append(vscode_case(field, name, case, keyboard, x_env))
            elif app in WEB_APPS and kind in WEB_FIELDS:
                results.append(web_case(field, name, case, keyboard, x_env, number, pages.server_port))
            else:
                results.append(run_case(field, name, case, session.keyboard, session.x_env))
            show(results[-1])
            save(results)
    if not results:
        sys.exit("None of these cases applies to these fields: nothing ran")
    failed = [r for r in results if mark(r) == "FAIL"]
    counts = {name: sum(mark(r) == name for r in results)
              for name in ("PASS", "SAFE", "MOVED", "SETUP", "FAIL", "UNAVAILABLE")}
    print(f"{SESSION}: {counts['PASS']} of {len(results)} passed; {counts['SAFE']} refused safely, untouched; "
          f"{counts['MOVED']} refused with the caret or selection moved; "
          f"{counts['SETUP']} never set up; {counts['UNAVAILABLE']} unavailable; {counts['FAIL']} failed; "
          f"{sum(r.get('setupRetries', 0) for r in results)} set-ups made again")
    if failed:
        print(json.dumps(failed, indent=1, ensure_ascii=False))
    sys.exit(1 if failed else 0)


def save(results):
    """After each case, so a run that is cut short still leaves its report."""
    if os.environ.get("VOCO_FIX_REPORT"):
        with open(os.environ["VOCO_FIX_REPORT"], "w") as file:
            json.dump({"session": SESSION, "results": results}, file, indent=1, ensure_ascii=False)


def mark(result):
    if "unavailable" in result:
        return "UNAVAILABLE"
    # No fix was tried: the harness's own keys or paste didn't make the case.
    if result.get("setup"):
        return "SETUP"
    if result.get("safe"):
        return "SAFE"
    # The keys route asks before it knows: a refusal then leaves the text as it
    # was, but not always the caret.
    refused = result.get("report", {}).get("outcome", {}).get("outcome") == "refused"
    if not result.get("passed") and refused and "before" in result and result["before"] == result["after"]:
        return "MOVED"
    return "PASS" if result.get("passed") else "FAIL"


def show(result):
    print(mark(result), result["field"], result["case"],
          json.dumps(result.get("report") or result.get("error") or result.get("unavailable")), flush=True)


if __name__ == "__main__":
    main()
