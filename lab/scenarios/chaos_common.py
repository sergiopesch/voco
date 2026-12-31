"""Shared by the chaos scenarios (not one itself): finding and signalling VOCO's processes, a guest-side probe that
ends a process at the instant VOCO holds Shift, what a dead VOCO left behind, what Review holds, and what the person was told."""
import json, re, time, traceback
import vmlib as L

UUID = "voco-panel@sergiopesch.com"
HOME = "/home/tester"
STATE = L.STATE_DIR.replace("~", HOME)
CONFIG = L.CONFIG_DIR.replace("~", HOME)
WORDS = "shakespeare|sonnets|dowson|costume|dancing"     # only the long clip says these
N = {"start": 0}


def run(P): L.note("chaos_common", "a library for the chaos scenarios, not a scenario")


# ── The probe that runs inside the computer ─────────────────────────────
PROBE = r'''
import ctypes, fcntl, json, os, re, signal, subprocess, sys, time
HOME, STATE, CONFIG = "/home/tester", "@STATE@", "@CONFIG@"
def read(p, mode="r"):
    try:
        with open(p, mode) as f: return f.read()
    except OSError: return "" if mode == "r" else b""
def procs():
    out = []
    for p in filter(str.isdigit, os.listdir("/proc")):
        comm, stat = read(f"/proc/{p}/comm").strip(), read(f"/proc/{p}/stat")
        if not comm or ")" not in stat: continue
        cmd = read(f"/proc/{p}/cmdline", "rb").replace(b"\0", b" ").decode("utf-8", "replace").strip()
        f = stat.rsplit(")", 1)[1].split(); exe = cmd.split(" ")[0] if cmd else ""
        kind = ("voco" if comm == "voco" else "worker" if "stream_worker.py" in cmd else "web" if comm.startswith("WebKitWebProc") else
                "net" if comm.startswith("WebKitNetwork") else "xclip" if comm == "xclip" else "wl-copy" if comm == "wl-copy" else
                "ibus-engine" if "voco_ibus_engine" in cmd else "ibus-daemon" if comm == "ibus-daemon" else
                "portal" if exe.endswith("/xdg-desktop-portal") else "shell" if comm == "gnome-shell" else None)
        if kind: out.append({"pid": int(p), "kind": kind, "ppid": int(f[1]), "state": f[0], "parent": read(f"/proc/{f[1]}/comm").strip(), "args": cmd[:90]})
    for o in out:
        # The VOCO this process belongs to, however many launchers stand between them.
        up, o["owner"] = o["ppid"], None
        for _ in range(6):
            if up <= 1: break
            if read(f"/proc/{up}/comm").strip() == "voco": o["owner"] = up; break
            stat = read(f"/proc/{up}/stat")
            if ")" not in stat: break
            up = int(stat.rsplit(")", 1)[1].split()[1])
    return out
def vkbd():
    nodes = []
    for block in read("/proc/bus/input/devices").split("\n\n"):
        if 'Name="VOCO virtual keyboard"' in block:
            m = re.search(r"Handlers=.*?(event\d+)", block); nodes.append(m.group(1) if m else "?")
    return nodes
def mic():
    try: out = subprocess.run(["pactl", "list", "source-outputs"], capture_output=True, text=True, timeout=10).stdout
    except Exception as e: return ["pactl failed: %r" % (e,)]
    names = re.findall(r'application\.name = "([^"]*)"', out); n = out.count("Source Output #")
    return names if names else ["?"] * n
def tree(root, limit=60):
    files, total = [], 0
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            try: s = os.lstat(p).st_size
            except OSError: continue
            total += s; files.append((p.replace(HOME, "~"), s))
    return {"bytes": total, "files": len(files), "list": sorted(files)[:limit]}
def state():
    run = os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
    r = {"state": tree(STATE), "config": tree(CONFIG), "runtime": tree(run + "/voco")}
    try: r["runtime_names"] = sorted(n for n in os.listdir(run) if "voco" in n.lower() or "tray" in n.lower())
    except OSError: r["runtime_names"] = []
    for name, p in (("webdata", HOME + "/.local/share/com.sergiopesch.voco"), ("webcache", HOME + "/.cache/com.sergiopesch.voco"), ("tray", run + "/tray-icon")):
        t = tree(p); r[name] = {"bytes": t["bytes"], "files": t["files"]}
    return r
def journal():
    d = STATE + "/crash-recovery"; r = {"files": sorted(os.listdir(d)) if os.path.isdir(d) else None}
    for n in ("active.json", "recovered.json"):
        try: r[n] = json.loads(read(d + "/" + n) or "null")
        except ValueError: r[n] = "unreadable"
    return r
def x11_shift():
    X = ctypes.CDLL("libX11.so.6"); X.XOpenDisplay.restype = ctypes.c_void_p; X.XDefaultRootWindow.restype = ctypes.c_ulong
    X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    d = X.XOpenDisplay(None)
    if not d: raise SystemExit(json.dumps({"error": "no X display"}))
    d = ctypes.c_void_p(d); root = ctypes.c_ulong(X.XDefaultRootWindow(d))
    a = [ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint()]
    refs = [ctypes.byref(x) for x in a]
    def mask(): X.XQueryPointer(d, root, *refs); return a[6].value
    return mask
def uinput_shift():
    nodes = vkbd()
    if not nodes: raise SystemExit(json.dumps({"error": "no VOCO virtual keyboard"}))
    fd = os.open("/dev/input/" + nodes[0], os.O_RDONLY | os.O_NONBLOCK); buf = bytearray(96)
    EVIOCGKEY = (2 << 30) | (96 << 16) | (0x45 << 8) | 0x18
    def mask():
        fcntl.ioctl(fd, EVIOCGKEY, buf); return ((buf[42 // 8] >> (42 % 8)) & 1) | (((buf[54 // 8] >> (54 % 8)) & 1) << 1)
    return mask
def strike(mode, pid, action, seconds):
    """Waits for the instant VOCO holds Shift (x11: the X server says so; uinput: VOCO's own keyboard says so) or, in
    mode term, for the first bytes of a paste to reach the lab's terminal; then acts at once."""
    end = time.monotonic() + seconds; probe = None
    if mode == "term":
        path = "/tmp/lab-term.jsonl"; size = lambda: os.path.getsize(path) if os.path.exists(path) else 0
        base = size(); held = lambda: size() > base
    else:
        probe = x11_shift() if mode == "x11" else uinput_shift(); bits = 1 if mode == "x11" else 3
        held = lambda: probe() & bits
    act = None
    if action == "ext-off":
        import gi
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        act = lambda: bus.call_sync("org.gnome.Shell.Extensions", "/org/gnome/Shell/Extensions", "org.gnome.Shell.Extensions", "DisableExtension",
                                    GLib.Variant("(s)", ("@UUID@",)), None, Gio.DBusCallFlags.NONE, 5000, None)
    else:
        number = getattr(signal, "SIG" + action); act = lambda: os.kill(pid, number)
    polls = 0
    def look():
        try: return probe()
        except OSError as e: return "gone:%s" % e.errno
    while time.monotonic() < end:
        polls += 1
        if held():
            t = time.monotonic(); act(); took = time.monotonic() - t; after = []
            if probe:
                for pause in (0, .002, .05, .5, 2):
                    time.sleep(pause); after.append((round(time.monotonic() - t, 3), look()))
            print(json.dumps({"hit": True, "polls": polls, "acted_in_ms": round(took * 1000, 2), "after": after})); return
        time.sleep(.0003)
    print(json.dumps({"hit": False, "polls": polls}))
cmd = sys.argv[1]
if cmd == "strike": strike(sys.argv[2], int(sys.argv[3]), sys.argv[4], float(sys.argv[5]))
elif cmd == "shift": print(json.dumps({"x11": x11_shift()() if sys.argv[2] == "x11" else None, "uinput": uinput_shift()() if sys.argv[2] == "uinput" else None}))
else: print(json.dumps({"procs": procs, "vkbd": vkbd, "mic": mic, "state": state, "journal": journal}[cmd]()))
'''
NOTIFY = """#!/bin/sh
M="type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
command -v dbus-monitor >/dev/null && exec dbus-monitor --session "$M"
exec busctl --user monitor --match "$M"
"""


def setup():
    """Puts the probe in the computer and starts listening for what the desktop is asked to tell the person."""
    L.me("mkdir -p ~/chaos && cat > ~/chaos/probe.py", stdin=PROBE.replace("@STATE@", STATE).replace("@CONFIG@", CONFIG).replace("@UUID@", UUID))
    L.me("cat > ~/chaos/notify.sh && chmod +x ~/chaos/notify.sh", stdin=NOTIFY)
    if L.me("systemctl --user is-active lab-chaos-notify")[0] != 0:
        L.me("systemctl --user reset-failed lab-chaos-notify 2>/dev/null; touch /tmp/chaos-notify.log; systemd-run --user --collect -q --unit=lab-chaos-notify -p StandardOutput=append:/tmp/chaos-notify.log -- /home/tester/chaos/notify.sh", quiet=False)
        time.sleep(1.5)
    L.me("python3 ~/chaos/probe.py vkbd; python3 ~/chaos/probe.py mic; systemctl --user is-active lab-chaos-notify; systemd-cgls --user-unit --no-pager 2>/dev/null | grep -B3 -A6 -m1 'voco$' | cut -c1-150", quiet=False)


def probe(cmd, args="", root=False, timeout=60):
    rc, out = (L.sh if root else L.me)(f"python3 {HOME}/chaos/probe.py {cmd} {args}", timeout=timeout)
    try: return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): L.log("probe", cmd, args, "said", rc, out[-500:]); return None


# ── What the person is told ─────────────────────────────────────────────
def told():
    """Every notification the desktop was asked to show since setup(): [(application, title, text)]."""
    out = L.me("cat /tmp/chaos-notify.log 2>/dev/null", timeout=30)[1]; found = []
    for block in re.split(r"(?i)member=Notify", out)[1:]:
        s = re.findall(r'(?is)\bstring "((?:[^"\\]|\\.)*)"', block)
        if len(s) >= 4: found.append((s[0], s[2], s[3].replace("\n", " ")))
    return found
def mark(): return len(told())
def since(n): return [f"{title}: {text}" for app, title, text in told()[n:]]
def said(n, *words):
    """Whether a notification since mark n has all these words in its title or text."""
    return any(all(w.lower() in line.lower() for w in words) for line in since(n))


# ── VOCO's processes ────────────────────────────────────────────────────
def ps(): return probe("procs") or []
def main(all_=None):
    """VOCO's own process id, or None."""
    v = [p for p in (all_ if all_ is not None else ps()) if p["kind"] == "voco" and " --" not in p["args"] and p["parent"] != "voco"]
    return v[0]["pid"] if v else None
def kids(kind, all_=None):
    """VOCO's processes of a kind: worker, web (its window), net (its window's network process)."""
    all_ = all_ if all_ is not None else ps(); v = main(all_)
    return [p["pid"] for p in all_ if p["kind"] == kind and p["owner"] == v and v]
def others(kind): return [p["pid"] for p in ps() if p["kind"] == kind]
def sig(pid, s, root=False): return (L.sh if root else L.me)(f"kill -{s} {pid}")[0] == 0
def gone(pid, seconds=10): return bool(L.wait(f"process {pid} to end", lambda: L.me(f"test -e /proc/{pid}")[0] != 0, seconds, .3))


def start(ready=True, env=""):
    """Starts VOCO as at login, in the tray. KillMode=process: when VOCO dies, systemd ends nothing it left behind,
    as nothing would in the scope a desktop starts it in, so whatever outlives it can be seen."""
    N["start"] += 1; unit = f"lab-chaos-voco-{N['start']}"
    exe = "/home/tester/start-voco" if L.DE in ("sway", "hyprland") else "snap run voco" if L.SNAP else "voco"
    L.me(f"systemd-run --user --collect -q --unit={unit} -p KillMode=process -E VOCO_PERFORMANCE_LOG=1 {env} -- {exe}")
    if not ready: return None
    pid = L.ready(90); time.sleep(7); return pid
def stop_all():
    """Ends VOCO and whatever it left, so the next start is from nothing."""
    L.me("pkill -x voco; sleep 1.5; pkill -KILL -x voco; pkill -KILL -f stream_worker.py; true"); time.sleep(.8)
def restore(why=""):
    """Brings VOCO back to running, at rest, with its worker: from whatever a step left."""
    L.me("pkill -CONT -x voco; pkill -CONT -f stream_worker.py; pkill -CONT -f WebKitWebProcess; true")
    if L.recording(): L.toggle(); L.wait("the microphone to close", lambda: not L.recording(), 8, .4)
    if L.recording() or not main() or not kids("worker") or not kids("web"):
        L.log("restoring VOCO", why); stop_all(); start()
    return main()


def left_behind(pause=3.0):
    """What is still there some seconds after VOCO died."""
    time.sleep(pause); all_ = ps()
    return {"voco": [p["pid"] for p in all_ if p["kind"] == "voco"],
            "worker": [(p["pid"], p["state"], p["parent"]) for p in all_ if p["kind"] == "worker"],
            "window": [(p["kind"], p["pid"], p["state"], p["parent"]) for p in all_ if p["kind"] in ("web", "net") and p["parent"] in ("voco", "systemd", "init", "")],
            "clipboard helpers": [(p["kind"], p["pid"], p["parent"]) for p in all_ if p["kind"] in ("xclip", "wl-copy")],
            "keyboard": probe("vkbd"), "microphone": probe("mic"),
            "sockets": L.me("ls /run/user/$(id -u)/ | grep -iE 'voco|voice' | tr '\\n' ' '; ls /run/user/$(id -u)/voco 2>/dev/null | tr '\\n' ' '")[1]}
def clean(left):
    """True when nothing of a dead VOCO is left that matters: no process of it, no keyboard, no open microphone."""
    return not (left["voco"] or left["worker"] or left["window"] or left["keyboard"] or left["microphone"])


def journal(): return probe("journal") or {}
def review():
    """The texts Review holds, newest first."""
    r = journal().get("recovered.json")
    return [e.get("text", "") for e in r] if isinstance(r, list) else []


# ── Dictating ───────────────────────────────────────────────────────────
def begin(seconds=8.0):
    """Presses the shortcut and waits for the microphone. Returns the seconds it took, or None if it never opened."""
    t = time.monotonic(); L.toggle()
    return round(time.monotonic() - t, 1) if L.wait("the microphone to open", L.recording, seconds, .2) else None
def closed(seconds=10.0): return bool(L.wait("the microphone to close", lambda: not L.recording(), seconds, .3))
def arrived(before, seconds=20):
    after = L.settle(L.terminal_text, before, seconds); return after[len(before):] if after.startswith(before) else after
def dictate(ids, open_wait=8.0):
    """One dictation into the lab's terminal. Returns (what arrived, seconds until the microphone opened or None, whether it closed)."""
    before = L.terminal_text(); opened = begin(open_wait)
    if opened is None: return "", None, not L.recording()
    time.sleep(.5); L.say(ids); time.sleep(.7); L.toggle(); got = arrived(before)
    return got, opened, closed()
def head(ref, got):
    """Word error rate of what arrived against as many words of the start of the reference: 0 means a clean beginning."""
    n = len(L.words(got)); return L.wer(" ".join(L.words(ref)[:n]), got) if n else 1.0
def typed_letter():
    """Types one letter on the real keyboard into the terminal and says what arrived: 'a', or 'A' if Shift is stuck."""
    before = L.terminal_text(); L.q.chord("a", .04); time.sleep(.6); now = L.terminal_text()
    return now[len(before):] if now.startswith(before) else now[-3:]
def shift_mode():
    """How to see the instant VOCO holds Shift here: the X server, VOCO's own uinput keyboard, or neither (term)."""
    if L.SESSION == "x11": return "x11"
    if L.SNAP or L.DE in ("sway", "hyprland") or companion_types(): return "term"
    return "uinput" if probe("vkbd") else "term"
def companion_types():
    """Whether GNOME has VOCO's panel companion loaded, which then types the paste keys itself."""
    return L.DE == "gnome" and L.SESSION == "wayland" and L.me(f"gnome-extensions info {UUID} 2>/dev/null | grep -ciE 'state: *(active|enabled)'")[1].strip() == "1"
def strike(mode, pid, action, seconds=30):
    """Runs the probe's strike (see PROBE) and returns what it reports."""
    return probe("strike", f"{mode} {pid} {action} {seconds}", root=(mode == "uinput"), timeout=seconds + 20) or {"hit": None}


def private_logs(since):
    """How many lines of what VOCO and the system logged since a time hold the long clip's words: must be none."""
    j = L.sh(f"journalctl --since=@{since} --no-pager -o cat 2>/dev/null | grep -icE '{WORDS}'", timeout=90)[1].strip()
    p = L.me(f"grep -rilE '{WORDS}' {L.STATE_DIR} --include='*.jsonl' --include='*.log' 2>/dev/null | tr '\\n' ' '; grep -rihE '{WORDS}' {L.STATE_DIR} --include='*.jsonl' --include='*.log' 2>/dev/null | wc -l", timeout=90)[1].strip()
    v = L.me(f"grep -icE '{WORDS}' ~/voco.log 2>/dev/null")[1].strip()
    return {"system and session journal lines": j, "state folder logs (files, lines)": p, "voco.log lines": v or "0"}


def step(name, f, *a):
    """One experiment. Whatever it raises is recorded, and VOCO is brought back for the next one."""
    L.log("──", name)
    try: f(*a)
    except Exception as e:
        traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e))
        try: L.q.shot(re.sub(r"[^a-z0-9]+", "-", name.lower())[:40])
        except Exception: pass
    try: restore(name)
    except Exception as e: traceback.print_exc(); L.check(f"{name}: VOCO could be brought back", False, repr(e))
def finish(name, since):
    """What must hold after a chaos scenario: VOCO runs, the microphone is closed, a dictation arrives, the logs hold no words."""
    L.close_targets(); restore(name); time.sleep(1.5)
    L.check(f"{name}: the microphone is closed at rest", not L.recording(), str(probe("mic")))
    logs = private_logs(since)
    L.check(f"{name}: no dictated word in any log", all(str(v).split()[-1] == "0" for v in logs.values()), logs)
    L.canary(name)
