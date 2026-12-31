"""security_sampler.py: twice a second, for the whole job, writes down who records from a microphone, what VOCO's
tray or panel shows, whether the screen is locked, and which files appear in the shared temporary folders.
Runs as the person, in their session. One JSON line per sample in ~/labsec/timeline.jsonl; it never stops by itself."""
import json, os, re, stat, subprocess, sys, time
import xml.etree.ElementTree as ET
import gi
from gi.repository import Gio, GLib

OUT = os.path.expanduser("~/labsec/timeline.jsonl")
PERIOD = float(sys.argv[1]) if len(sys.argv) > 1 else 0.5
UID = os.getuid()
DESKTOP = os.environ.get("XDG_CURRENT_DESKTOP", "")
SHARED = ("/tmp", "/var/tmp", "/dev/shm")
FAMILY = ("voco", "WebKitWebProces", "WebKitNetworkPr", "WebKitGPUProces", "xclip", "wl-copy", "voco-browser-ho")
LOCKERS = ("swaylock", "hyprlock", "gtklock", "waylock", "i3lock", "slock", "xsecurelock", "xtrlock", "physlock", "xlock", "xscreensaver-gf", "xscreensaver-au")


def bus(kind):
    try: return Gio.bus_get_sync(kind, None)
    except GLib.Error: return None


session, system = bus(Gio.BusType.SESSION), bus(Gio.BusType.SYSTEM)


def call(conn, dest, path, iface, method, args=None, timeout=700):
    return conn.call_sync(dest, path, iface, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, timeout, None).unpack()


def prop(conn, dest, path, iface, name):
    return call(conn, dest, path, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (iface, name)))[0]


def processes():
    """{pid: (comm, parent, uid)} of every process."""
    out = {}
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try:
            s = open(f"/proc/{p}/stat").read()
            comm = s[s.index("(") + 1:s.rindex(")")]; parent = int(s[s.rindex(")") + 2:].split()[1])
            out[int(p)] = (comm, parent, os.stat(f"/proc/{p}").st_uid)
        except (OSError, ValueError, IndexError): pass
    return out


def family(procs):
    """VOCO's main process (the oldest one named voco) and every process that descends from one named voco."""
    mains = sorted(p for p, (c, _, u) in procs.items() if c == "voco" and u == UID)
    kids, grew = set(mains), True
    while grew:
        grew = False
        for p, (_, parent, _) in procs.items():
            if parent in kids and p not in kids: kids.add(p); grew = True
    return (mains[0] if mains else None), kids


def microphones(fam):
    try: out = subprocess.run(["pactl", "list", "source-outputs"], capture_output=True, text=True, timeout=4).stdout
    except (OSError, subprocess.TimeoutExpired) as e: return None, repr(e)[:80]
    found = []
    for block in out.split("Source Output #")[1:]:
        def g(key):
            m = re.search(re.escape(key) + r' = "([^"]*)"', block)
            return m[1] if m else ""
        pid = g("application.process.id")
        mine = (pid.isdigit() and int(pid) in fam) or bool(re.search(r"voco|WebKit", g("application.name") + g("application.process.binary"), re.I))
        found.append({"app": g("application.name"), "bin": g("application.process.binary"), "pid": pid, "mine": mine, "corked": "Corked: yes" in block})
    return found, None


class Tray:
    """VOCO's StatusNotifierItem, read straight from VOCO's own connection: its icon's name and its menu's status line."""
    def __init__(self): self.where, self.pid, self.looked = None, None, 0.0
    def find(self, pid):
        self.where, self.pid, self.looked = None, pid, time.monotonic()
        for name in call(session, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames")[0]:
            if not name.startswith(":"): continue
            try: owner = call(session, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)))[0]
            except GLib.Error: continue
            if owner != pid: continue
            for path in ("/org/ayatana/NotificationItem", "/StatusNotifierItem", "/org/kde"):
                hit = self.walk(name, path, 0)
                if hit: self.where = (name, hit); return
    def walk(self, name, path, depth):
        try: xml = call(session, name, path, "org.freedesktop.DBus.Introspectable", "Introspect")[0]
        except GLib.Error: return None
        try: node = ET.fromstring(xml)
        except ET.ParseError: return None
        if any(i.get("name") == "org.kde.StatusNotifierItem" for i in node.findall("interface")): return path
        if depth > 3: return None
        for child in node.findall("node"):
            hit = self.walk(name, path.rstrip("/") + "/" + child.get("name", ""), depth + 1)
            if hit: return hit
        return None
    def read(self, pid):
        if not session or not pid: return None
        if (self.where is None or self.pid != pid) and time.monotonic() - self.looked > 4:
            try: self.find(pid)
            except GLib.Error: pass
        if not self.where or self.pid != pid: return None
        name, path = self.where
        try:
            icon = prop(session, name, path, "org.kde.StatusNotifierItem", "IconName")
            status = prop(session, name, path, "org.kde.StatusNotifierItem", "Status")
            menu = prop(session, name, path, "org.kde.StatusNotifierItem", "Menu")
            layout = call(session, name, menu, "com.canonical.dbusmenu", "GetLayout", GLib.Variant("(iias)", (0, -1, ["label"])))[1]
        except GLib.Error:
            self.where = None; return None
        labels = []
        def collect(item):
            label = item[1].get("label")
            if isinstance(label, str) and label.startswith("VOCO"): labels.append(label)
            for kid in item[2]: collect(kid)
        collect(layout)
        return {"icon": icon, "status": status, "label": labels[0] if labels else ""}


class Pill:
    """The companion's button in GNOME's top bar, read as a screen reader reads it."""
    def __init__(self):
        self.node, self.looked, self.atspi = None, 0.0, None
        if "GNOME" not in DESKTOP.upper(): return
        try:
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
            Atspi.set_timeout(600, 1500); self.atspi = Atspi
        except (ValueError, ImportError, GLib.Error): pass
    def find(self):
        self.looked = time.monotonic(); A = self.atspi; d = A.get_desktop(0)
        for i in range(d.get_child_count()):
            a = d.get_child_at_index(i)
            if not a or (a.get_name() or "") != "gnome-shell": continue
            stack = [(a, 0)]
            while stack:
                n, depth = stack.pop()
                if n is None: continue
                try:
                    if (n.get_name() or "").startswith("VOCO") and n.get_role_name() in ("push button", "button", "toggle button"): self.node = n; return
                    if depth < 12: stack += [(n.get_child_at_index(k), depth + 1) for k in range(min(n.get_child_count(), 80))]
                except GLib.Error: pass
    def read(self):
        if not self.atspi: return None
        try:
            if self.node is None:
                if time.monotonic() - self.looked < 5: return None
                self.find()
            if self.node is None: return None
            self.node.clear_cache_single() if hasattr(self.node, "clear_cache_single") else self.node.clear_cache()
            name = self.node.get_name() or ""
            if not name.startswith("VOCO") or not self.node.get_state_set().contains(self.atspi.StateType.SHOWING): self.node = None; return None
            return name
        except (GLib.Error, AttributeError):
            self.node = None; return None


class Lock:
    def __init__(self): self.path = None
    def read(self, procs):
        out = {"hint": None, "active": None, "saver": None, "locker": any(c in LOCKERS and u == UID for c, _, u in procs.values())}
        if system:
            try:
                if not self.path:
                    mine = [s for s in call(system, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "ListSessions")[0] if s[1] == UID and s[3] == "seat0"]
                    self.path = mine[0][4] if mine else None
                if self.path:
                    out["hint"] = bool(prop(system, "org.freedesktop.login1", self.path, "org.freedesktop.login1.Session", "LockedHint"))
                    out["active"] = bool(prop(system, "org.freedesktop.login1", self.path, "org.freedesktop.login1.Session", "Active"))
            except GLib.Error: self.path = None
        if session:
            for name in ("xfce", "cinnamon", "mate"):
                if name.upper() not in DESKTOP.upper(): continue
                try: out["saver"] = bool(call(session, f"org.{name}.ScreenSaver", f"/org/{name}/ScreenSaver", f"org.{name}.ScreenSaver", "GetActive", timeout=400)[0])
                except GLib.Error: out["saver"] = False
        return out


seen_files, seen_fds = set(), set()
def shared(fam, procs):
    """New entries of the shared temporary folders, and files there that VOCO's processes hold open."""
    new = []
    for root in SHARED:
        try: level = list(os.scandir(root))
        except OSError: continue
        for e in level:
            entries = [e]
            try:
                if e.is_dir(follow_symlinks=False): entries += list(os.scandir(e.path))[:40]
            except OSError: pass
            for x in entries:
                if x.path in seen_files: continue
                seen_files.add(x.path)
                try: st = x.stat(follow_symlinks=False)
                except OSError: continue
                new.append({"path": x.path, "uid": st.st_uid, "mode": oct(stat.S_IMODE(st.st_mode)), "kind": stat.S_IFMT(st.st_mode) >> 12})
    held = []
    for p in fam:
        comm = procs.get(p, ("?",))[0]
        try: fds = os.listdir(f"/proc/{p}/fd")
        except OSError: continue
        for fd in fds:
            try: target = os.readlink(f"/proc/{p}/fd/{fd}")
            except OSError: continue
            if target.startswith(SHARED) and (comm, target) not in seen_fds:
                seen_fds.add((comm, target)); held.append({"comm": comm, "path": target})
    return new, held


def host_registered():
    try: return bool(prop(session, "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher", "IsStatusNotifierHostRegistered"))
    except (GLib.Error, AttributeError): return None


tray, pill, lock, n, host = Tray(), Pill(), Lock(), 0, None
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "a", buffering=1) as f:
    f.write(json.dumps({"t": time.time(), "mark": "sampler started", "desktop": DESKTOP, "period": PERIOD}) + "\n")
    while True:
        began = time.monotonic(); line = {"t": round(time.time(), 3)}
        try:
            procs = processes(); main, fam = family(procs); line["voco"] = main
            line["workers"] = sum(1 for p in fam if procs[p][0].startswith("python"))
            mics, err = microphones(fam); line["mic"] = mics
            if err: line["mic_error"] = err
            sni = tray.read(main); name = pill.read()
            if n % 10 == 0: host = host_registered()
            line["ind"] = {"sni": sni, "pill": name, "host": host}
            line["lock"] = lock.read(procs)
            if n % 6 == 0:
                new, held = shared(fam, procs)
                if n == 0: line["tmp_initial"] = len(new); new = []   # what was there before the sampler
                if new: line["tmp"] = new[:60]
                if held: line["held"] = held[:40]
        except Exception as e:   # the sampler must outlive anything a scenario does to the desktop
            line["error"] = repr(e)[:200]
        line["took"] = round(time.monotonic() - began, 3)
        f.write(json.dumps(line) + "\n"); n += 1
        time.sleep(max(0.05, PERIOD - (time.monotonic() - began)))
