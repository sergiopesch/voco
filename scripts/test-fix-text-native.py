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
or Openbox; or login, the desktop this runs in, a whole login on a throwaway
machine with /dev/uinput. In x11, VOCO_FIX_OWN_PASTE=1 leaves the copy and the
paste keys to VOCO itself, through all of fix.rs, instead of the harness; in
login it is always so, and which window has the keys is VOCO's to find out too.
VOCO_FIX_FIELDS and VOCO_FIX_CASES name fields and cases, and VOCO_FIX_REPEATS
runs them again. VOCO_FIX_STUTTER stops the app again and again. VOCO_FIX_PATIENCE is the seconds more a window gets to open. VOCO_FIX_RESULTS writes every result as JSON
lines. GTK's own fields are test-fix-text.py's.

A field is `app[@platform][+condition]`. Without them the app starts as the
session starts it. @wayland and @x11 name its platform, +status sets
org.a11y.Status IsEnabled in this private session before the app starts,
+status-late sets it once the app is up, +always-on sets
QT_LINUX_ACCESSIBILITY_ALWAYS_ON for the app and +bus-property puts the
accessibility bus's address on XWayland's root window. Each is a condition of
its own: a pass under one says nothing of another. An app that hides its text,
or lets nothing change it, is SAFE by a refusal that leaves it untouched, which
is never counted as a pass. An app's text is read without the accessibility interface, which they often don't offer: from
the synthetic field itself, or by Ctrl+A and Ctrl+C.
"""
import contextlib
import itertools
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fix_text_session import (  # noqa: E402
    DISPLAY, FIXED, HEARD, PASTED, PYTHON, GnomeWayland, Login, chosen, copied, copy, focused_field, private, probe, pump,
    run_fix, stutters, text_of, type_text,
)
from gi.repository import Atspi, Gio, GLib  # noqa: E402

SESSION = os.environ.get("VOCO_FIX_SESSION", "gnome-wayland")
if SESSION == "login":
    os.environ["VOCO_FIX_OWN_PASTE"] = "1"
OWN_PASTE = os.environ.get("VOCO_FIX_OWN_PASTE") == "1"
if OWN_PASTE and SESSION not in ("x11", "login"):
    sys.exit("VOCO's own paste needs VOCO_FIX_SESSION=x11: elsewhere it types into the login's seat")
# The Plasma whose KWin this is, which LibreOffice and KDE's apps ask for.
KDE = "6" if shutil.which("kbuildsycoca6") else "5"
NOTHING_COPIED = "voco-fix-nothing-copied"
QT_FIELD = str(Path(__file__).resolve().parent / "fixtures" / "fix-text-qt.py")


class XKeyboard:
    """The private Xvfb's keyboard: the X11 session's own, and the one KWin
    reads in its window there."""
    SHIFT, INSERT, LEFT, CONTROL, A, BACKSPACE = "shift", "Insert", "Left", "ctrl", "a", "BackSpace"
    B, C, Z, END, ENTER, F2 = "b", "c", "z", "End", "Return", "F2"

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

    def press(self, chord):
        self.run("key", chord)

    def chords(self, chords):
        """What a fix by keys sends (chord_keys.rs), in one run."""
        names = {42: "shift", 29: "ctrl", 110: "Insert", 104: "Prior", 109: "Next", 102: "Home", 105: "Left", 106: "Right"}
        words = []
        for modifiers, key, times in chords:
            for code in modifiers:
                words += ["keydown", names[code]]
            words += ["key", "--delay", "0", *[names[key]] * times]
            for code in reversed(modifiers):
                words += ["keyup", names[code]]
        self.run(*words)

    def paste(self):
        self.run("keydown", "shift", "sleep", "0.012", "keydown", "Insert", "sleep", "0.012", "keyup", "Insert",
                 "sleep", "0.012", "keyup", "shift")


def dump(node, depth=0):
    states = [state.value_nick for state in node.get_state_set().get_states()]
    print("  " * depth, node.get_role_name(), node.get_process_id(), states, file=sys.stderr)
    for index in range(min(node.get_child_count(), 20)):
        dump(node.get_child_at_index(index), depth + 1)


def with_caret(node):
    """The first text under `node`, itself included, that holds the caret."""
    if "Text" in node.get_interfaces() and Atspi.Text.get_caret_offset(node) >= 0:
        return node
    return next(filter(None, (with_caret(node.get_child_at_index(i)) for i in range(node.get_child_count()))), None)


def edited_page(pid):
    """The text with the caret in a WebKitGTK page edited as a whole, whose
    parts don't say they can be edited."""
    def page(node):
        if node.get_role() == Atspi.Role.DOCUMENT_WEB and node.get_state_set().contains(Atspi.StateType.FOCUSED):
            return with_caret(node)
        return next(filter(None, (page(node.get_child_at_index(i)) for i in range(node.get_child_count()))), None)
    desktop = Atspi.get_desktop(0)
    for index in range(desktop.get_child_count()):
        if desktop.get_child_at_index(index).get_process_id() == pid:
            return page(desktop.get_child_at_index(index))
    return None


TAIL = " Thanks"
LONG = ("The survey of the northern harbour took most of the week because the weather kept changing and the boats could "
        "not leave before noon. ") * 12
# The rule looks at the last thirty words only.
LONG_PASTED = LONG + PASTED + " when the ferry gets in, and bring the other chart."
FORMATTED = '<p>Plan: <b>bold words</b>, <i>soft words</i> and <a href="https://example.invalid/">a link</a>. </p>'
BOLD = '<p>Plan: <b>all of this is bold. </b></p>'


# What a dictation leaves: one paste for each piece, and a space at Stop.
# The text after the caret, where the person moved it.
CARET = {"caret": lambda text: text[-3:], "caret-first": lambda text: text, "caret-third": lambda text: text[3:]}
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
CASES_ALL = {
    "fixes": native_case(),
    "dictated": native_case(after="dictated", pasted=DICTATED, fixed=DICTATED.replace("beach", "pier")),
    "after-a-line": native_case("Hello Sam,\nI hope to "),
    "accented": native_case("Café rendez-vous: "),
    "emoji-before": native_case("Hi 🙂 👩‍👩‍👧 é "),
    "new-accents": native_case(heard="at the café on", fixed="meet me at the café on Friday"),
    "removes": native_case(pasted="meet me at the the beach on Friday", heard="at the beach on", fixed=PASTED),
    "inserts": native_case(heard="at the north beach on", fixed="meet me at the north beach on Friday"),
    "long": native_case(pasted=LONG_PASTED, fixed=LONG_PASTED.replace(PASTED, FIXED)),
    "longer": native_case(pasted=LONG[:560] + PASTED, fixed=LONG[:560] + FIXED),
    "text-after": native_case(after="text-after"),
    "twice": native_case(after="twice"),
    "undo": native_case(after="undo"),
    "formatted": native_case("", html=FORMATTED, fields=RICH),
    "formatted-bold": native_case("", html=BOLD, fields=RICH),
    "office-bold": native_case(after="bold", fields=("writer", "writer-qt6")),
    "selection": native_case(after="select", wanted="refused"),
    "caret-moved": native_case(after="caret", wanted="refused"),
    # Before all of the text, and so near its start that no question fits before it.
    "caret-first": native_case(after="caret-first", wanted="refused"),
    "caret-third": native_case(after="caret-third", wanted="refused"),
    "typed-after": native_case(after="type", wanted="refused"),
    "line-inside": native_case(after="line-inside", wanted="refused"),
    # No fix: a dictation in many pieces, one right after another, by VOCO's own copy and keys.
    "pieces": native_case(after="pieces"),
}
CASES = {name: CASES_ALL[name] for name in chosen("VOCO_FIX_CASES", CASES_ALL)}
# The system's Qt 5 and Qt 6, and with VOCO_FIX_QT_PYTHON, a Python with a
# PyQt6 of its own, another Qt 6 as qtnew-*.
QT_PYTHON = {"qt5": PYTHON, "qt6": PYTHON, "qtnew": os.environ.get("VOCO_FIX_QT_PYTHON")}
QT_FIELDS = {f"{qt}-{widget}": (qt, widget) for qt, python in QT_PYTHON.items() if python
             for widget in ("line", "plain", "rich", "password", "quick") if (qt, widget) != ("qt5", "quick")}
OFFICE = {"writer": ("--writer", None), "writer-qt6": ("--writer", "qt6"), "calc": ("--calc", None),
          "writer-comment": ("--writer", None), "writer-replace": ("--writer", None), "impress": ("--impress", None)}
# Fields of other GTK apps, each app with a command and the seconds it needs:
# {files} is a folder with a file in it. GNOME's own search has no command.
SCREENS = {"files-rename": (["nautilus", "--new-window", "{files}"], 3),
           "files-newfolder": (["nautilus", "--new-window", "{files}"], 3),
           "shell-search": (None, 1),
           "evolution": (["evolution", "mailto:ana@example.invalid?subject=Trip"], 9),
           "evolution-subject": (["evolution", "mailto:ana@example.invalid?body=x"], 9),
           "mousepad": (["mousepad"], 3), "pluma": (["pluma"], 3),
           # Fields of KDE's dialogs and bars.
           "kate-find": (["kate", "--new", "--block", "{files}/notes.txt"], 3),
           "okular-find": (["okular", "{files}/notes.txt"], 3),
           "dolphin-rename": (["dolphin", "--new-window", "{files}"], 3),
           "dolphin-filter": (["dolphin", "--new-window", "{files}"], 3),
           # Firefox's code, which shows its text only with IsEnabled on.
           "thunderbird": ([os.environ.get("VOCO_FIX_THUNDERBIRD", "thunderbird"), "--no-remote", "--profile", "{files}"], 12)}
# An account that reaches nothing: it takes one to write a mail.
THUNDERBIRD_PREFS = "".join(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n" for name, value in {
    "mailnews.start_page.enabled": False, "datareporting.policy.dataSubmissionEnabled": False,
    "mail.accountmanager.accounts": "account1", "mail.accountmanager.defaultaccount": "account1",
    "mail.account.account1.identities": "id1", "mail.account.account1.server": "server1",
    "mail.identity.id1.useremail": "me@example.invalid", "mail.identity.id1.fullName": "Me",
    "mail.server.server1.type": "none", "mail.server.server1.hostname": "Local Folders",
    "mail.server.server1.userName": "nobody"}.items())
# The keys that lead from the app's window to an empty field, or one whose text
# is selected; a number waits. GNOME's search takes the focus with its first
# letter, and loses it with its last.
KEYS = {"calc": "F2", "files-rename": "Down F2 1 ctrl+a", "files-newfolder": "ctrl+shift+n 1",
        "shell-search": "x 1", "evolution-subject": "alt+u", "writer-comment": "ctrl+alt+c 1",
        "writer-replace": "ctrl+h 2", "impress": "Escape 1 Tab 0.5 F2 0.5",
        "thunderbird": "ctrl+n 6 Tab Tab 0.5", "kate-find": "ctrl+f 1", "okular-find": "ctrl+f 1",
        "dolphin-rename": "Down F2 1 ctrl+a", "dolphin-filter": "ctrl+i 1"}
EDITORS = ("kate", "kwrite", "featherpad")
KDE_FIELDS = ("kate-find", "okular-find", "dolphin-rename", "dolphin-filter")
# In gnome-wayland, the ones that offer their text to every session.
APPS = [*QT_FIELDS, *OFFICE, *SCREENS, *EDITORS, "konsole"]
FIELDS = chosen("VOCO_FIX_FIELDS", [app + platform + condition for app in APPS for platform in ("", "@wayland", "@x11")
                                    for condition in ("", "+status", "+status-late", "+always-on", "+bus-property")],
                "writer calc impress writer-comment files-rename shell-search evolution evolution-subject".split())
SINGLE_LINE = (*KDE_FIELDS, "calc", "konsole", "files-rename", "files-newfolder", "shell-search", "evolution-subject", "writer-replace",
               *(f"{qt}-{widget}" for qt in QT_PYTHON for widget in ("line", "password")))


# GNOME's search has no undo, and GNOME Files' box for a new name stops undoing
# once an accessibility client has changed its text.
NO_UNDO = ("shell-search", "files-rename", "files-newfolder")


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
    if app == "thunderbird":
        return condition == "status"
    if app == "dolphin-rename":
        # Dolphin's file list leaves out the field it renames in.
        return False
    if app in SCREENS and app not in KDE_FIELDS:
        return True
    plasma = SESSION not in ("gnome-wayland", "login") or "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "")
    if app in OFFICE and app != "writer-qt6" and not plasma:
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
    if app == "featherpad" or app.startswith("qt5") or app in OFFICE:
        # Qt 5 told by IsEnabled makes its accessibility before it has the
        # bus, and never makes it again.
        return False
    if app in ("kate", "kwrite", "konsole", *KDE_FIELDS):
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
        elif self.app in SCREENS:
            files = os.path.join(self.folder, "files")
            os.mkdir(files)
            Path(files, "notes.txt").write_text("A note.\n")
            if self.app == "thunderbird":
                Path(files, "user.js").write_text(THUNDERBIRD_PREFS)
            if self.app == "mousepad":
                # Stopped as here, it would ask about its last session.
                subprocess.run(["gsettings", "set", "org.xfce.mousepad.preferences.file", "session-restore", "never"],
                               check=True)
            command = SCREENS[self.app][0] and [word.format(files=files) for word in SCREENS[self.app][0]]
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
        # GNOME's search is a field of the Shell, which runs already.
        self.process = command and subprocess.Popen(command, env=env, stdout=self.log, stderr=self.log,
                                                    start_new_session=True)

    def pids(self):
        """The app's processes: a launcher script starts the real one."""
        if not self.process:
            return [self.session.shell.pid]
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
        if not self.process:
            probe("ShowOverview")
        while time.monotonic() < deadline:
            if not self.process or self.session.activate(self.pids()):
                if self.app not in QT_FIELDS or self.state().get("active"):
                    break
            pump(0.2)
        else:
            raise RuntimeError("the app's window never became active")
        pump(4 if self.app in OFFICE else SCREENS[self.app][1] if self.app in SCREENS
             else 1.5 if self.app not in QT_FIELDS else 0.5)
        # For a machine that a window takes seconds on, as an emulated one.
        pump(float(os.environ.get("VOCO_FIX_PATIENCE", "0")))
        if self.app in SCREENS and self.process:
            # The one of its windows that opened last.
            self.session.activate(self.pids())
        for key in KEYS.get(self.app, "").split():
            if key.replace(".", "").isdigit():
                pump(float(key))
            else:
                self.keyboard.press(key)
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
                field = self.field(pid)
                if field:
                    return field
            if time.monotonic() > deadline:
                return None

    def paste(self, text):
        type_text(self.keyboard, self.x_env, text)

    def field(self, pid):
        field = focused_field(pid, timeout=0.3) or (edited_page(pid) if self.app == "evolution" else None)
        if field and self.app == "thunderbird":
            # An editor whose paragraphs have the text.
            return with_caret(field.get_child_at_index(field.get_child_count() - 1)) or field
        return field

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
        for _ in range(3):
            marker = copy(self.x_env, NOTHING_COPIED)
            self.keyboard.hold(self.keyboard.CONTROL, [self.keyboard.A])
            pump(0.15)
            self.keyboard.hold(self.keyboard.CONTROL, [self.keyboard.C])
            pump(0.5)
            text = copied(self.x_env)
            marker.terminate()
            # On Plasma 6.4 and later wl-copy opens a window that may still
            # have had these keys. An empty field copies nothing each time.
            if text != NOTHING_COPIED:
                break
            pump(0.5)
        return text and text.replace("\r\n", "\n").rstrip("\n")

    def close(self):
        if not self.process:
            probe("HideOverview")
            pump(0.5)
            return
        if self.app.startswith("files"):
            # GNOME Shell 46 crashes when an app dies with its popover open.
            self.keyboard.press("Escape")
            pump(0.5)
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


class SetupFailed(Exception):
    """The field didn't hold the case's text before any fix was asked for, as
    when the app read the clipboard before the new text got there."""


def run_case(field_name, name, case, session):
    for attempt_number in range(3):
        result = case_once(field_name, name, case, session)
        if attempt_number:
            result["setupsRetried"] = attempt_number
        if not result.pop("setupFailed", False):
            break
    return result


def case_once(field_name, name, case, session):
    result = {"session": SESSION, "field": field_name, "case": name}
    app = Native(field_name, case, session)
    try:
        attempt(app, result, case)
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        result["setupFailed"] = isinstance(error, SetupFailed)
        result["log"] = Path(app.folder, "log").read_text()[-1500:]
    finally:
        app.close()
    return result


MANY = [f"word{number} and " for number in range(12)]


def pieces(app, result, case):
    """Whether every piece of a dictation arrives once and in order, whether other
    apps get the last one while VOCO runs, and what is left when it has quit."""
    app.ready()
    keyboard, x_env = app.keyboard, app.x_env
    if app.app in EDITORS:
        keyboard.hold(keyboard.CONTROL, [keyboard.A])
        keyboard.tap(keyboard.BACKSPACE)
    app.paste(case["before"])
    stay = 6000
    env = {**os.environ, **x_env, **app.session.app_env, "VOCO_FIXTURE_PASTE_PIECES": "|".join(MANY), "VOCO_FIXTURE_STAY_MS": str(stay)}
    if os.environ.get("VOCO_UINPUT_SHIM"):
        # Beside the nested KWin there is no kernel keyboard: this one types on the Xvfb KWin reads.
        env.update(LD_PRELOAD=os.environ["VOCO_UINPUT_SHIM"], VOCO_UINPUT_DISPLAY=keyboard.env["DISPLAY"], XAUTHORITY=app.session.authority)
    with stutters(app.pids()):
        child = subprocess.Popen([sys.argv[1], "--ignored", "--exact", "insertion::tests::paste_pieces_into_the_focused_application",
                                  "--nocapture"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        told = ""
        for line in child.stdout:
            told += line
            if line.startswith("VOCO_PASTED "):
                break
        result["report"] = {"pasted": json.loads(line.split(" ", 1)[1])} if line.startswith("VOCO_PASTED ") else {"error": told[-1500:]}
        pump(1)
    result["served"] = copied(x_env)
    child.wait(20)
    pump(1)
    result["left"] = copied(x_env)
    result.update(expected=(case["before"] + "".join(MANY)).rstrip(), after=(app.text() or "").rstrip())
    result["wanted"] = "changed"
    result["passed"] = result["after"] == result["expected"] and result["served"] == MANY[-1]
    result["damaged"] = result["after"] != result["expected"]


def attempt(app, result, case):
    if case["after"] == "pieces":
        return pieces(app, result, case)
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
    if app.app == "konsole" and case["after"] in ("line-inside", "text-after", *CARET):
        result["skipped"] = "cat is sent Return and the arrow keys as text"
        return
    if app.app in NO_UNDO and case["after"] == "undo":
        result["skipped"] = "Ctrl+Z does nothing here after a fix"
        return
    if app.app == "impress" and "\n" in before:
        result["skipped"] = "Impress leaves the caret before lines it pastes"
        return
    if before:
        app.paste(before)
    markup = app.state().get("html") if app.app in QT_FIELDS else None
    pasted, after, kept = case["pasted"], case["after"], ""
    start_text = app.state().get("text", "") if case["html"] else before
    if app.app == "shell-search":
        start_text = "x" + start_text
    if after == "text-after":
        # The dictation went in front of text that was there.
        app.paste("Yours, Ana")
        keyboard.hold(None, [keyboard.LEFT] * len("Yours, Ana"))
        kept = "Yours, Ana"
    if after == "bold":
        keyboard.hold(keyboard.CONTROL, [keyboard.B])
    if after == "line-inside":
        # A line the person broke while dictating.
        half = pasted.index("beach")
        app.paste(pasted[:half])
        keyboard.tap(keyboard.ENTER)
        app.paste(pasted[half:])
        start = start_text + pasted[:half] + ("" if app.app in SINGLE_LINE else "\n") + pasted[half:]
    else:
        for piece in PIECES if after == "dictated" else (pasted,):
            app.paste(piece)
        start = start_text + pasted + kept
    wanted, fixed = case["wanted"], start_text + case["fixed"] + kept
    if app.app == "calc" and after == "line-inside":
        result["skipped"] = "Return leaves the cell"
        return
    if app.app in SINGLE_LINE and after == "line-inside":
        wanted = "changed"
    shown = wanted
    if after == "select":
        keyboard.hold(keyboard.SHIFT, [keyboard.LEFT] * 6)
    elif after in CARET:
        kept = CARET[after](start)
        keyboard.hold(None, [keyboard.LEFT] * len(kept))
    elif after == "type":
        app.paste(" ok")
        start += " ok"
    pump(0.3)
    state = app.state() if app.app in QT_FIELDS else {}
    if app.app in QT_FIELDS and state.get("text") != start:
        raise SetupFailed(f"the field held {state.get('text')!r:.200}")
    if app.app in (*OFFICE, *SCREENS):
        # LibreOffice's field, like a mail's, is one paragraph, the last one
        # now, and its Qt interface calls none focused before the first key.
        for pid in app.pids():
            field = app.field(pid) or field
        result["exposed"] = field is not None
    if app.app not in QT_FIELDS and field is not None:
        # Thunderbird writes an emoji with a mark after it, and a line's last
        # space as one that doesn't break.
        held = text_of(field).replace("\ufeff", "").replace("\xa0", " ")
        if held.rstrip("\n") not in (start, start.rsplit("\n", 1)[-1]):
            raise SetupFailed(f"the field held {held!r:.200}")
    if SESSION == "login" and field is None and app.app in OFFICE and after in (None, "twice") and "\n" not in start:
        # On a slow machine it may not have taken all of that yet.
        held = app.text()
        keyboard.tap(keyboard.END)
        if held != start:
            raise SetupFailed(f"the document held {held!r:.200}")
    if app.app.endswith("password") or app.app == "konsole" or field is None:
        wanted = "refused"
        if os.environ.get("VOCO_FIX_KEYS") == "1" and app.app != "konsole" and not app.app.endswith("password"):
            # A fix by keys may reach it. Refusing it untouched is safe.
            wanted = shown
            result["byKeys"] = True
    if not lets_change(app.app) and "byKeys" not in result:
        wanted = "refused"
    result["wanted"] = wanted
    markup = state.get("html")
    with stutters(app.pids()):
        report = run_fix(keyboard, x_env, pasted, case["heard"], window=app.session.focused)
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
            second = run_fix(keyboard, x_env, case["fixed"], "at the harbour on", window=app.session.focused)
            result["second"] = second
            pump(0.3)
            if second.get("outcome", {}).get("outcome") == "changed":
                expected = start_text + "meet me at the harbour on Friday" + kept
            else:
                got = "second " + str(second.get("outcome"))
        if after != "select":
            # The next dictation lands where the last one ended.
            app.paste(TAIL)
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
    if result.get("byKeys") and got == "refused" and wanted == "changed":
        result["passed"] = result["safe"] = end in (start, expected) and result.get("untouched", True)
    # Text changed without being fixed, whatever the report says.
    result["damaged"] = end not in (expected, start, start + TAIL)


class PrivateX:
    """A private Xvfb with a window manager: the X11 session, and the seat
    KWin's Wayland session runs on."""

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
            self.app_env.update(KDE_FULL_SESSION="true", KDE_SESSION_VERSION=KDE)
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

    def focused(self):
        """KWin tells VOCO itself, through VOCO's own code."""
        return None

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
                   "KDE_SESSION_VERSION": KDE,
                   # KWin names its windows to VOCO by VOCO's desktop entry.
                   "KWIN_WAYLAND_NO_PERMISSION_CHECKS": "1"}
        # A copy has none of the file capabilities the package gives it, which
        # a container refuses to start.
        binary = os.path.join(os.environ["XDG_RUNTIME_DIR"], "kwin_wayland")
        shutil.copyfile(shutil.which("kwin_wayland"), binary)
        os.chmod(binary, 0o755)
        self.spawn([binary, "--x11-display", self.display, "--width", "1280",
                    "--height", "900", "--socket", DISPLAY, "--xwayland", "--no-lockscreen", "--no-kactivities",
                    "--no-global-shortcuts",
                    f"sh -c 'HELD=$$ env > {told}.part; mv {told}.part {told}; exec sleep infinity'"],
                   desktop)
        deadline = time.monotonic() + 40
        while not (os.path.exists(socket) and os.path.exists(told)):
            assert self.children[-1].poll() is None, f"KWin exited; see {self.log.name}"
            assert time.monotonic() < deadline, f"KWin did not start; see {self.log.name}"
            pump(0.2)
        given = dict(line.split("=", 1) for line in open(told).read().splitlines() if "=" in line)
        self.held = int(given["HELD"])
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

    def stop(self):
        # KWin leaves what it started running.
        os.kill(self.held, signal.SIGTERM)
        super().stop()


def safe(result):
    """A refusal, untouched, because the app hides its text or lets nothing
    change it: no harm, and no fix either."""
    if result.get("byKeys"):
        return bool(result.get("safe"))
    return bool(result.get("passed") and (result.get("exposed") is False or not lets_change(native_parts(result["field"])[0])))


def main():
    results = []
    record = open(os.environ["VOCO_FIX_RESULTS"], "a") if os.environ.get("VOCO_FIX_RESULTS") else None
    with (contextlib.nullcontext(Login()) if SESSION == "login" else private({"gnome-wayland": GnomeWayland, "x11": PrivateX, "kwin-wayland": KwinWayland}[SESSION])) as session:
        Atspi.init()
        for repeat, field in itertools.product(range(int(os.environ.get("VOCO_FIX_REPEATS", "1"))), FIELDS):
            for name, case in CASES.items():
                app = native_parts(field)[0]
                if case["fields"] and not {app, app.partition("-")[2]} & set(case["fields"]):
                    continue
                result = {**run_case(field, name, case, session), "repeat": repeat + 1}
                results.append(result)
                mark = ("SKIP" if "skipped" in result else "FAIL" if not result.get("passed")
                        else "SAFE" if safe(result) else "PASS")
                extra = {key: result[key] for key in ("exposed", "platform", "setupsRetried", "undoSteps", "markupKept",
                                                      "editedSignals", "untouched", "onBus", "left") if result.get(key) is not None}
                print(mark, "DAMAGED" if result.get("damaged") else "", result["field"], result["case"],
                      json.dumps(result.get("report") or result.get("error") or result.get("skipped")),
                      json.dumps(extra), flush=True)
                if record:
                    record.write(json.dumps(result, ensure_ascii=False) + "\n")
                    record.flush()
    ran = [r for r in results if "skipped" not in r]
    failed = [r for r in ran if not r.get("passed")]
    if not ran:
        sys.exit("None of these cases applies to these fields: nothing ran")
    refused = sum(map(safe, ran))
    print(f"{SESSION}: {len(ran) - len(failed) - refused} of {len(ran)} passed; {refused} refused safely, untouched; "
          f"{len(failed)} failed; {len(results) - len(ran)} left out")
    if failed:
        print(json.dumps(failed, indent=1, ensure_ascii=False))
    sys.exit(1 if failed else 0)


main()
