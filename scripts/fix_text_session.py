"""What the fix harnesses share: a private headless GNOME session with its
keyboard and clipboard, GTK fields, one fix by the test binary, and reading a
field through the accessibility interface.

`test-fix-text.py`, `test-fix-text-native.py` and `test-fix-text-browsers.py`
import it; each holds only its own fields, cases and verdicts.
"""
import contextlib
import fcntl
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

# The system's own Python, which has its GTK and Qt: 3.12 is Ubuntu 24.04's.
PYTHON = next(path for path in ("/usr/bin/python3.12", "/usr/bin/python3") if os.path.exists(path))
DISPLAY = os.environ.get("VOCO_FIX_DISPLAY", f"voco-fix-{os.getpid()}")
PASTED = "meet me at the beach on Friday"
HEARD = "at the pier on"
FIXED = "meet me at the pier on Friday"

# A window with one focused GTK field: MAJOR WIDGET [TEXT of a read-only one].
FIELD = r"""
import sys, gi
major, widget, text = sys.argv[1], sys.argv[2], (sys.argv + [""])[3]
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
<method name="ShowOverview"/>
<method name="ActivateWindow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="ClientType"><arg type="i" direction="in"/><arg type="s" direction="out"/></method>
<method name="FocusedWindow"><arg type="s" direction="out"/></method>
</interface></node>`;
export default class Probe extends Extension {
    enable() {
        this.object = Gio.DBusExportedObject.wrapJSObject(xml, this);
        this.object.export(Gio.DBus.session, '/org/vocofix/Probe');
    }
    StartingUp() { return Boolean(Main.layoutManager._startingUp); }
    HideOverview() { Main.overview.hide(); }
    ShowOverview() { Main.overview.show(); }
    windowOf(pid) {
        return global.get_window_actors().map(actor => actor.meta_window).find(w => w.get_pid() === pid);
    }
    ActivateWindow(pid) {
        const window = this.windowOf(pid);
        if (window)
            Main.activateWindow(window);
        return Boolean(window);
    }
    ClientType(pid) {
        const window = this.windowOf(pid);
        return window ? (window.get_client_type() === 0 ? 'wayland' : 'x11') : '';
    }
    FocusedWindow() {
        const window = global.display.focus_window;
        return JSON.stringify(window ? {id: `${window.get_stable_sequence()}`,
            class: window.get_wm_class() ?? '', pid: window.get_pid()} : null);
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
    B, C, F, L, X, Z, END, ENTER, F2 = 48, 46, 33, 38, 45, 44, 107, 28, 60
    # What press() takes, by xdotool's names.
    NAMES = {"d": 32, "ctrl": 29, "shift": 42, "alt": 56, "u": 22, "Down": 108, "Tab": 15, "Escape": 1, "F2": 60, "a": 30, "c": 46,
             "f": 33, "h": 35, "i": 23, "n": 49, "x": 45}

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

    def chords(self, chords):
        """What a fix by keys sends (chord_keys.rs): each chord's modifiers,
        its key and how often it is pressed."""
        for modifiers, key, times in chords:
            for code in modifiers:
                self.key(code, True)
            for _ in range(times):
                self.key(key, True)
                self.key(key, False)
            for code in reversed(modifiers):
                self.key(code, False)

    def press(self, chord):
        """`ctrl+alt+c`, as xdotool names keys."""
        codes = [self.NAMES[name] for name in chord.split("+")]
        for code in codes:
            self.key(code, True)
        for code in reversed(codes):
            self.key(code, False)

    def paste(self):
        # VOCO's gesture: Shift, Insert and their releases, 12 ms apart.
        for code, pressed in ((self.SHIFT, True), (self.INSERT, True), (self.INSERT, False), (self.SHIFT, False)):
            self.key(code, pressed)
            time.sleep(0.012)


class KernelKeyboard(Keyboard):
    """A keyboard of the kernel's own, through /dev/uinput: only in a login that
    is there to be typed into, on a machine that is thrown away."""

    def __init__(self):
        self.device = os.open("/dev/uinput", os.O_WRONLY)
        set_event, set_key, setup, create = 0x40045564, 0x40045565, 0x405C5503, 0x5501
        fcntl.ioctl(self.device, set_event, 1)
        for code in range(1, 248):
            fcntl.ioctl(self.device, set_key, code)
        fcntl.ioctl(self.device, setup, struct.pack("HHHH80sI", 3, 0x1209, 0x7601, 1, b"Fix harness keyboard", 0))
        fcntl.ioctl(self.device, create)
        time.sleep(2)

    def key(self, code, pressed):
        for kind, number, value in ((1, code, int(pressed)), (0, 0, 0)):
            os.write(self.device, struct.pack("llHHi", 0, 0, kind, number, value))


class Login:
    """The desktop this runs in: a whole login on a throwaway machine, where VOCO
    copies, types and learns of windows by itself. Its settings must let it fix
    text with the clipboard, and it may open /dev/uinput."""

    def __init__(self):
        self.keyboard = KernelKeyboard()
        # GNOME gets VOCO's text through XWayland, the others through Wayland.
        names = ("DISPLAY", "XAUTHORITY") if "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "") else ("WAYLAND_DISPLAY",)
        self.x_env = {name: os.environ[name] for name in names if name in os.environ}
        self.app_env = {}

    def activate(self, pids):
        """Whether one of these processes has the active window, which a
        compositor makes a new one: a slow machine shows it seconds later."""
        for command in (["hyprctl", "-j", "activewindow"], ["swaymsg", "-t", "get_tree"]):
            if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE" if command[0] == "hyprctl" else "SWAYSOCK"):
                try:
                    open_nodes = [json.loads(subprocess.run(command, capture_output=True, timeout=10).stdout or "{}")]
                except ValueError:
                    # A compositor too busy to answer: hyprctl then prints words.
                    return False
                while open_nodes:
                    node = open_nodes.pop()
                    if node.get("pid") in pids and node.get("focused", True):
                        return True
                    open_nodes += node.get("nodes", []) + node.get("floating_nodes", [])
                return False
        # KWin and Mutter tell no program of a login which window that is.
        pump(float(os.environ.get("VOCO_FIX_PATIENCE", "0")))
        return bool(pids)

    def focused(self):
        return None


class GnomeWayland:
    """A headless GNOME Shell. Its keys come from Mutter's RemoteDesktop."""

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
        self.x_env = x_display(self.shell)
        self.app_env = {**self.x_env, "WAYLAND_DISPLAY": DISPLAY, "XDG_SESSION_TYPE": "wayland",
                        "XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "QT_ACCESSIBILITY": "1"}

    def activate(self, pids):
        """Gives the first window of these processes the keyboard."""
        try:
            return any(probe("ActivateWindow", GLib.Variant("(i)", (pid,)), "(b)")[0] for pid in pids)
        except GLib.Error as error:
            if os.environ.get("VOCO_FIX_DEBUG"):
                print("activate:", error.message, file=sys.stderr)
            return False

    def focused(self):
        return json.loads(probe("FocusedWindow", reply="(s)")[0])

    def stop(self):
        self.shell.terminate()


@contextlib.contextmanager
def busy(loops):
    """A busy machine for all that starts meanwhile: one processor, shared with so
    many programs that never rest."""
    if not loops:
        yield
        return
    processors = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {max(processors)})
    spinning = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(loops)]
    try:
        yield
    finally:
        for spinner in spinning:
            spinner.kill()
            spinner.wait()
        os.sched_setaffinity(0, processors)


@contextlib.contextmanager
def private(make_session):
    """The session `make_session` makes, started in a throwaway home with a
    system bus of its own, and all of it gone afterwards. It reads nothing
    through the accessibility interface: a reader can be what wakes a browser."""
    # A timeout's signal still ends the session and removes its home.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    home = prepare_home()
    # The Shell needs a system bus, and this keeps it the run's own.
    system = os.path.join(os.environ["XDG_RUNTIME_DIR"], "system-test-bus")
    system_bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--address=unix:path={system}"])
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = f"unix:path={system}"
    session = None
    try:
        with busy(int(os.environ.get("VOCO_FIX_BUSY", "0"))):
            session = make_session()
            session.start()
            yield session
    finally:
        if session:
            session.stop()
        system_bus.terminate()
        shutil.rmtree(home, ignore_errors=True)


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


def pump(seconds):
    """Waits while libatspi's main loop runs: it learns of new apps there."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        time.sleep(min(seconds, 0.01))


def chosen(variable, names, default=None):
    """The names a run is narrowed to by an environment variable, else the
    default ones or all. A name nobody knows ends the run: left out silently, a
    run of nothing would pass."""
    wanted = os.environ.get(variable)
    if wanted is None:
        return list(default if default is not None else names)
    unknown = [name for name in wanted.split() if name not in names]
    if unknown or not wanted.split():
        sys.exit(f"{variable}: {f'no {unknown}' if unknown else 'names nothing'}. It takes: {' '.join(names)}")
    return wanted.split()


GTK_FIELDS = [f"{major}-{widget}" for major in "34" for widget in
              ("entry", "textview", "password", "hidden", "readonly", "readonlyentry", "rewriting")] + ["4-passwordentry"]


def gtk_field(major, widget, env, text=""):
    assert f"{major}-{widget}" in GTK_FIELDS, f"no GTK field {major}-{widget}"
    return subprocess.Popen([PYTHON, "-c", FIELD, major, widget, text], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def copy(x_env, text):
    """Copies as VOCO does: an xclip that holds the text, or wl-copy where
    `x_env` names the Wayland display, on KWin's Wayland session."""
    command = (["wl-copy", "--foreground"] if "WAYLAND_DISPLAY" in x_env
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
    command = (["wl-paste", "--no-newline"] + (["--type", kind] if kind else []) if "WAYLAND_DISPLAY" in x_env
               else ["xclip", "-selection", "clipboard", "-out"] + (["-target", kind] if kind else []))
    try:
        got = subprocess.run(command, capture_output=True, env={**os.environ, **x_env}, timeout=5)
        return got.stdout.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return None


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


# How long the person speaks, in which the app gets the field ready; longer
# where they do something meanwhile.
SPEAK_MS, SPEAKING_MS = os.environ.get("VOCO_FIX_SPEAK_MS", "800"), 4000


def focused_window():
    """The window with the keys, as the GNOME companion tells VOCO."""
    return json.loads(probe("FocusedWindow", reply="(s)")[0])


def serve_keys(folder, number, keyboard, window, meanwhile):
    """Answers one request of a fix by keys, if there is one: which window has
    the keyboard, chords, or VOCO's paste. `meanwhile` names, by the number of
    the request, what the person does just before it is answered."""
    path = os.path.join(folder, f"ask-{number}")
    if not os.path.exists(path):
        return False
    with open(path) as file:
        request = json.load(file)
    act = meanwhile.get("before")
    if act:
        act(request)
    if "keys" in request:
        keyboard.chords(request["keys"])
    elif "paste" in request:
        keyboard.paste()
    reply(folder, f"answer-{number}", json.dumps(window() if "window" in request else "ok"))
    act = meanwhile.get("after")
    if act:
        act(request)
    return True


def serve_pastes(child, folder, keyboard, x_env, meanwhile=None, timeout=60, window=focused_window):
    """Answers the test binary's paste, as desktop_paste_after does: copy,
    let it check the field, then the keys. `meanwhile` is what the person or
    the app does: `speaking` once, after VOCO got the field ready and before it
    looks for it again, `copied` once, between the copy and the keys, and
    `always` over and over."""
    if "speaking" in (meanwhile or {}):
        pump(SPEAKING_MS / 2000)
        meanwhile["speaking"]()
    copier = None
    deadline = time.monotonic() + timeout
    served = False
    meanwhile = meanwhile or {}
    always = meanwhile.get("always")
    asked = 0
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
        if serve_keys(folder, asked, keyboard, window, meanwhile):
            asked += 1
        # While keys ask, each answer counts in the fix's own time.
        pump(0.02 if not asked else 0.001)
    if child.poll() is None:
        child.kill()
    if copier and copier.poll() is None:
        copier.terminate()


@contextlib.contextmanager
def stutters(pids):
    """While a fix runs, stops these processes for so long after each so long:
    VOCO_FIX_STUTTER=100,1800 lets them run 0.1 s and stops them 1.8 s, as an app
    on a machine far too busy answers."""
    if not os.environ.get("VOCO_FIX_STUTTER"):
        yield
        return
    runs, stops = (float(part) / 1000 for part in os.environ["VOCO_FIX_STUTTER"].split(","))
    done = threading.Event()

    def tell(number):
        for pid in pids:
            with contextlib.suppress(OSError):
                os.kill(pid, number)

    def go():
        while not done.is_set():
            tell(signal.SIGSTOP)
            done.wait(stops)
            tell(signal.SIGCONT)
            done.wait(runs)
    thread = threading.Thread(target=go)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()
        # What VOCO asked for last is still to come.
        pump(3)


def run_fix(keyboard, x_env, pasted=PASTED, heard=HEARD, meanwhile=None, window=focused_window):
    """One fix by the test binary, the harness's argument, in whatever has the
    keyboard, and what it reported."""
    folder = tempfile.mkdtemp(prefix="voco-fix-paste-")
    output = tempfile.TemporaryFile(mode="w+")
    # VOCO's own copy and paste keys, which test-fix-text-native.py allows on X11 and in a login.
    login = os.environ.get("VOCO_FIX_SESSION") == "login"
    own = ({**x_env, **({} if login else {"XDG_SESSION_TYPE": "x11"}), "VOCO_FIX_E2E_OWN_PASTE": "1"}
           if os.environ.get("VOCO_FIX_OWN_PASTE") == "1" else {})
    speak = str(SPEAKING_MS) if "speaking" in (meanwhile or {}) else SPEAK_MS
    # Where the accessibility bus shows no field, the fix by keys, off unless asked for.
    if os.environ.get("VOCO_FIX_KEYS") == "1" and not own:
        own = {**x_env, "XDG_SESSION_TYPE": "wayland", "VOCO_FIX_E2E_KEYS": "1",
               "XDG_CURRENT_DESKTOP": "KDE" if "WAYLAND_DISPLAY" in x_env else "GNOME"}
    child = subprocess.Popen([sys.argv[1], "--ignored", "--exact", "fix_field::tests::fix_in_a_real_field", "--nocapture"],
                             env={**os.environ, **own, "VOCO_FIX_E2E_PASTED": pasted, "VOCO_FIX_E2E_HEARD": heard,
                                  "VOCO_FIX_E2E_PASTE_DIR": folder, "VOCO_FIX_E2E_SPEAK_MS": speak},
                             stdout=output, stderr=subprocess.STDOUT, text=True)
    serve_pastes(child, folder, keyboard, x_env, meanwhile, window=window)
    shutil.rmtree(folder, ignore_errors=True)
    output.seek(0)
    stdout = output.read()
    if os.environ.get("VOCO_FIX_DEBUG"):
        print(stdout, file=sys.stderr)
    line = next((line for line in stdout.splitlines() if line.startswith("VOCO_FIX_E2E ")), None)
    return json.loads(line.split(" ", 1)[1]) if line else {"error": stdout[-3000:]}


def walk(node, editable=True, depth=0):
    if node is None or depth > 60:
        return None
    try:
        # libatspi keeps what it read before, and LibreOffice doesn't tell it
        # of every change.
        node.clear_cache_single()
        states = node.get_state_set()
        if (states.contains(Atspi.StateType.FOCUSED) and (states.contains(Atspi.StateType.EDITABLE) or not editable)
                and node.get_text_iface() is not None and node.get_role() != Atspi.Role.TABLE_CELL):
            return node
        # A spreadsheet has a child for each of its cells, the cell being
        # edited first.
        for index in range(min(node.get_child_count(), 500)):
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
