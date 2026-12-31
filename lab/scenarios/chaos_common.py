"""Shared by the chaos scenarios (not one itself): finding and signalling VOCO's processes, a guest-side probe that
ends a process at the instant VOCO holds Shift, what a dead VOCO left behind, what Review holds, and what the person was told."""
import itertools, json, re, threading, time, traceback
import vmlib as L

UUID = "voco-panel@sergiopesch.com"
HOME = "/home/tester"
STATE = L.STATE_DIR.replace("~", HOME)
CONFIG = L.CONFIG_DIR.replace("~", HOME)
WORDS = "shakespeare|sonnets|dowson|costume|dancing"     # only the long clip says these
N, SECONDS = {"start": 0, "hold": 0}, itertools.count(1)
SAVED = "saved in Review"                               # what VOCO says at the start after a dictation it ended in the middle of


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
                "portal" if exe.endswith("/xdg-desktop-portal") else "shell" if comm == "gnome-shell" else "kwin" if comm == "kwin_wayland" else
                "plasmashell" if comm == "plasmashell" else None)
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
def x11_down():
    """The keycodes the X server counts as down, whoever pressed them, and those VOCO noted for a paste on the root window."""
    X = ctypes.CDLL("libX11.so.6"); X.XOpenDisplay.restype = ctypes.c_void_p; X.XDefaultRootWindow.restype = ctypes.c_ulong; X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    d = X.XOpenDisplay(None)
    if not d: return {"error": "no X display"}
    keys = (ctypes.c_char * 32)(); X.XQueryKeymap(ctypes.c_void_p(d), keys); raw = bytes(keys)
    note = subprocess.run(["xprop", "-root", "_VOCO_PASTE_KEYS_DOWN"], capture_output=True, text=True).stdout.strip() if os.path.exists("/usr/bin/xprop") else "no xprop"
    return {"down": [i for i in range(256) if raw[i // 8] >> (i % 8) & 1], "note": note}
def limits():
    """The core size limit (soft, hard) of VOCO and of every process that is its own, its clipboard helpers' too."""
    out = {}
    for p in procs():
        m = re.search(r"Max core file size\s+(\S+)\s+(\S+)", read(f"/proc/{p['pid']}/limits"))
        if p["kind"] in ("voco", "worker", "web", "net", "xclip", "wl-copy") and m: out[f"{p['kind']} {p['pid']}"] = [m[1], m[2]]
    return out
def actions():
    """What the panel companion asked VOCO over the bus and what VOCO answered: [(time, call, answer)] from the bus log,
    without the state it asks for every second."""
    calls, out, ret = {}, [], None
    for line in read(HOME + "/chaos/bus.log").splitlines():
        m = re.match(r"method call time=([\d.]+) sender=(\S+) -> destination=\S+ serial=(\d+).*interface=com\.sergiopesch\.voco\.Panel1; member=(\w+)", line)
        if m: calls[(m[2], m[3])] = (float(m[1]), m[4]); ret = None; continue
        m = re.match(r"(?:method return|error) time=([\d.]+) sender=\S+ -> destination=(\S+) .*reply_serial=(\d+)", line)
        if m: ret = calls.pop((m[2], m[3]), None); continue
        m = re.match(r"\s+(boolean|string) (.+)", line)
        if m and ret: out.append((round(ret[0], 2), ret[1], m[2][:60])); ret = None
    return [a for a in out if a[1] != "GetState"][-400:]
def strike(mode, pid, action, seconds, delay=0.0):
    """Waits for the instant VOCO holds Shift (x11: the X server says so; uinput: VOCO's own keyboard says so) or, in
    mode term, for the first bytes of a paste to reach the lab's terminal; then acts at once, or delay milliseconds later:
    VOCO presses Insert 12 ms after Shift and lets go of it 12 ms after that."""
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
            time.sleep(delay / 1000); t = time.monotonic(); act(); took = time.monotonic() - t; after = []
            if probe:
                for pause in (0, .002, .05, .5, 2):
                    time.sleep(pause); after.append((round(time.monotonic() - t, 3), look()))
            print(json.dumps({"hit": True, "polls": polls, "acted_in_ms": round(took * 1000, 2), "after": after})); return
        time.sleep(.0003)
    print(json.dumps({"hit": False, "polls": polls}))
def info(pid):
    """A process's state letter, with +dump while the kernel writes its core; None once it has ended (a zombie has)."""
    s = read(f"/proc/{pid}/status"); state = re.search(r"State:\s+(\S)", s); dump = re.search(r"CoreDumping:\s+(\d)", s)
    if not state or state[1] in "ZX": return None
    return state[1] + ("+dump" if dump and dump[1] == "1" else "")
def micpids():
    """The programs that hold a microphone stream, by process id; None when the sound server doesn't answer."""
    try: r = subprocess.run(["pactl", "list", "source-outputs"], capture_output=True, text=True, timeout=10)
    except Exception: return None
    return re.findall(r'application\.process\.id = "(\d+)"', r.stdout) if r.returncode == 0 else None
def crash(pid, name, seconds):
    """Ends a process with a signal and says when it, its microphone and its children were gone. Rust's runtime and
    WebKit take a first SIGSEGV or SIGBUS themselves and put the default back, for a real fault comes again: so it is
    sent twice."""
    kids = {f"{p['kind']} {p['pid']}": p["pid"] for p in procs() if p["owner"] == pid and p["kind"] in ("worker", "web", "net")}
    was = str(pid) in (micpids() or []); number = getattr(signal, "SIG" + name); t0 = time.monotonic(); os.kill(pid, number)
    if name in ("SEGV", "BUS"):
        time.sleep(.05)
        try: os.kill(pid, number)
        except ProcessLookupError: pass
    seen, last, gone, mic, left = [], "", None, None, {}
    while True:
        at, state = round(time.monotonic() - t0, 2), info(pid)
        if state is None and gone is None: gone = at
        if was and mic is None:
            now = micpids()
            if now is not None and str(pid) not in now: mic = round(time.monotonic() - t0, 2)
        for k, p in kids.items():
            if k not in left and info(p) is None: left[k] = at
        if state != last: seen.append((at, state)); last = state
        if gone is not None and (mic is not None or not was) and len(left) == len(kids) or at > seconds: break
        time.sleep(.1)
    print(json.dumps({"gone": gone, "microphone was open": was, "microphone": mic, "children": left, "children left": [k for k in kids if k not in left], "states": seen[:12]}))
def masks(pid):
    """The threads of a process that would take a SIGTERM themselves, with the default action: its end, there and then."""
    out = []
    for t in os.listdir(f"/proc/{pid}/task"):
        m = re.search(r"SigBlk:\s+(\w+)", read(f"/proc/{pid}/task/{t}/status"))
        if m and not int(m[1], 16) >> 14 & 1: out.append(read(f"/proc/{pid}/task/{t}/comm").strip())
    print(json.dumps(sorted(out)))
def xtest_up():
    """Lets go of Shift on the X server's own test keyboard, which is the one VOCO types with."""
    X, T = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6"); X.XOpenDisplay.restype = ctypes.c_void_p; d = ctypes.c_void_p(X.XOpenDisplay(None))
    code = X.XKeysymToKeycode(d, ctypes.c_ulong(0xffe1)); T.XTestFakeKeyEvent(d, code, 0, ctypes.c_ulong(0)); X.XSync(d, 0); print(json.dumps({"released": code}))
cmd = sys.argv[1]
if cmd == "crash": crash(int(sys.argv[2]), sys.argv[3], float(sys.argv[4]))
elif cmd == "masks": masks(int(sys.argv[2]))
elif cmd == "xtest-up": xtest_up()
elif cmd == "strike": strike(sys.argv[2], int(sys.argv[3]), sys.argv[4], float(sys.argv[5]), float(sys.argv[6]) if len(sys.argv) > 6 else 0)
elif cmd == "shift": print(json.dumps({"x11": x11_shift()() if sys.argv[2] == "x11" else None, "uinput": uinput_shift()() if sys.argv[2] == "uinput" else None}))
else: print(json.dumps({"procs": procs, "vkbd": vkbd, "mic": mic, "state": state, "journal": journal, "limits": limits, "actions": actions, "down": x11_down}[cmd]()))
'''
SECOND = """#!/bin/bash
# Opens VOCO once more and writes what that start said, its exit status and how long it took.
S=$(date +%s%N); @EXE@ > "$1" 2>&1; R=$?; echo "rc=$R ms=$(( ($(date +%s%N) - S) / 1000000 ))" >> "$1"
"""
HOLD = """#!/bin/bash
# Ends VOCO's speech worker, freezes the next one as it appears, and lets it go on after $1 seconds.
[ "$2" = kill ] && pkill -KILL -f '^[^ ]*python3[^ ]* .*[s]tream_worker.py' && sleep 0.3
for i in $(seq 1 1200); do p=$(pgrep -f '^[^ ]*python3[^ ]* .*[s]tream_worker.py' | head -1); [ -n "$p" ] && break; sleep 0.05; done
kill -STOP $p; echo "frozen $p"; sleep $1; kill -CONT $p; echo "let go $p"
"""
UNIT = """[Unit]
Description=lab: what the desktop is asked to tell the person
After=dbus.socket
[Service]
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
ExecStart=/home/tester/chaos/notify.sh
StandardOutput=append:/home/tester/chaos/notify.log
Restart=always
RestartSec=1
[Install]
WantedBy=default.target
"""
NOTIFY = """#!/bin/sh
M="type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
command -v dbus-monitor >/dev/null && exec dbus-monitor --session "$M"
exec busctl --user monitor --match "$M"
"""


def dialogs(on):
    """Ubuntu asks about a crash in a window that takes the keyboard from the app: turned off, except where that is the question."""
    if L.FAMILY != "ubuntu": return
    L.me(f"gsettings set com.ubuntu.update-notifier show-apport-crashes {'true' if on else 'false'} 2>/dev/null; systemctl --user {'unmask' if on else 'mask --now'} update-notifier-crash.path update-notifier-crash.service 2>/dev/null; {'systemctl --user start update-notifier-crash.path 2>/dev/null;' if on else ''} true")
def dismiss():
    """Closes a crash window and forgets the reports, so that the next crash is a first one again."""
    L.me("pkill -f '[a]pport-gtk'; true"); L.sh("rm -f /var/crash/*")
def target():
    """Makes sure the lab's terminal is open and has the keyboard before a step."""
    dismiss()
    if L.me("pgrep -f '[g]uest/term.py'")[0] != 0: L.log("the terminal had gone"); L.open_terminal(); return
    L.focused(L.terminal_text, "the lab's terminal")
def setup():
    """Puts the probe in the computer and starts listening for what the desktop is asked to tell the person."""
    dialogs(False); dismiss()
    L.me("mkdir -p ~/chaos && cat > ~/chaos/probe.py", stdin=PROBE.replace("@STATE@", STATE).replace("@CONFIG@", CONFIG).replace("@UUID@", UUID))
    L.me("cat > ~/chaos/notify.sh && chmod +x ~/chaos/notify.sh", stdin=NOTIFY)
    exe = "/home/tester/start-voco" if L.DE in ("sway", "hyprland") else "snap run voco" if L.SNAP else "voco"
    for name, text in (("second.sh", SECOND.replace("@EXE@", exe)), ("hold.sh", HOLD)): L.me(f"cat > ~/chaos/{name} && chmod +x ~/chaos/{name}", stdin=text)
    if L.me("systemctl --user is-active lab-chaos-notify")[0] != 0:
        # Enabled, so that after a restart it listens before the desktop starts VOCO; its log stays in the home folder.
        L.me("mkdir -p ~/.config/systemd/user; touch ~/chaos/notify.log; cat > ~/.config/systemd/user/lab-chaos-notify.service", stdin=UNIT)
        L.me("systemctl --user daemon-reload; systemctl --user enable --now lab-chaos-notify", quiet=False); time.sleep(1.5)
    L.me("python3 ~/chaos/probe.py vkbd; python3 ~/chaos/probe.py mic; systemctl --user is-active lab-chaos-notify; systemd-cgls --user-unit --no-pager 2>/dev/null | grep -B3 -A6 -m1 'voco$' | cut -c1-150", quiet=False)


def probe(cmd, args="", root=False, timeout=60):
    rc, out = (L.sh if root else L.me)(f"python3 {HOME}/chaos/probe.py {cmd} {args}", timeout=timeout)
    try: return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): L.log("probe", cmd, args, "said", rc, out[-500:]); return None


# ── What the person is told ─────────────────────────────────────────────
def told():
    """Every notification the desktop was asked to show since setup(): [(application, title, text)]. GNOME's daemon hands
    each one on to the Shell with the same call, so there two in a row from different senders are one."""
    parts = re.split(r"(?i)member=Notify\b", L.me("cat ~/chaos/notify.log 2>/dev/null", timeout=30)[1]); found = []
    for head_, block in zip(parts, parts[1:]):
        s = re.findall(r'(?is)\bstring "((?:[^"\\]|\\.)*)"', block); by = re.findall(r"(?i)sender=(\S+)", head_)
        if len(s) >= 4: found.append((by[-1] if by else "", (s[0], s[2], s[3].replace("\n", " "))))
    out, i = [], 0
    while i < len(found):
        out.append(found[i][1]); i += 2 if L.DE == "gnome" and i + 1 < len(found) and found[i + 1][1] == found[i][1] and found[i + 1][0] != found[i][0] else 1
    return out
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
def one(kind):
    """VOCO's process of a kind, waited for: its window's come back some seconds after a crash."""
    w = L.wait(f"VOCO's {kind} process", lambda: kids(kind), 15, .5)
    if not w: raise RuntimeError(f"VOCO has no {kind} process: {ps()}")
    return w[0]
def others(kind): return [p["pid"] for p in ps() if p["kind"] == kind]
def sig(pid, s, root=False): return (L.sh if root else L.me)(f"kill -{s} {pid}")[0] == 0
class Later(threading.Thread):
    """Runs a function beside the scenario; get() waits for what it returns."""
    def __init__(s, f, *a): super().__init__(daemon=True); s.f, s.a, s.value = f, a, None; s.start()
    def run(s):
        try: s.value = s.f(*s.a)
        except Exception: traceback.print_exc()
    def get(s, seconds=160): s.join(seconds); return s.value
def crash(pid, s, seconds=100):
    """Ends a process with a signal as a fault of its own would, and says when it, its microphone and its children were
    gone, in seconds after the signal (see PROBE)."""
    return probe("crash", f"{pid} {s} {seconds}", timeout=int(seconds) + 40) or {}
def newer(old):
    """A running VOCO other than the process old, or None."""
    v = [p["pid"] for p in ps() if p["kind"] == "voco" and " --" not in p["args"] and p["parent"] != "voco" and p["pid"] != old]
    return v[0] if v else None
def gone(pid, seconds=10): return bool(L.wait(f"process {pid} to end", lambda: L.me(f"test -e /proc/{pid}")[0] != 0, seconds, .3))


def second(seconds=15, more=""):
    """Opens VOCO once more while one runs, as a person does who sees nothing happen. Returns its exit status (None while
    it runs on, when it has become the VOCO), after how many seconds it ended, and what it said."""
    k = next(SECONDS); log = f"/home/tester/chaos/second-{k}.log"
    L.me(f"rm -f {log}; systemd-run --user --collect -q --unit=lab-chaos-second-{k} -p KillMode=process {more} -- /home/tester/chaos/second.sh {log}")
    done = L.wait("the second start to end", lambda: re.search(r"rc=(\d+) ms=(\d+)", L.me(f"tail -1 {log} 2>/dev/null")[1]), seconds, .4)
    said_ = L.me(f"grep -v '^rc=' {log} 2>/dev/null | tail -4 | cut -c1-400")[1]
    return {"rc": int(done[1]) if done else None, "after s": round(int(done[2]) / 1000, 1) if done else None, "said": said_}
def hold(seconds, kill=True):
    """Freezes VOCO's next speech worker as it appears, for so many seconds, as a slow disk would; with kill, ends the present one first."""
    N["hold"] += 1; L.me(f"systemd-run --user --collect -q --unit=lab-chaos-hold-{N['hold']} -- /home/tester/chaos/hold.sh {seconds} {'kill' if kill else ''}")
def watch_bus(on=True):
    """Records what GNOME's panel companion and VOCO say to each other; read it with probe("actions")."""
    L.me("systemctl --user stop lab-chaos-bus 2>/dev/null; true")
    if on:
        rules = "\"type='method_call',interface='com.sergiopesch.voco.Panel1'\" \"type='method_return'\" \"type='error'\""
        L.me("cat > ~/chaos/bus.sh && chmod +x ~/chaos/bus.sh", stdin=f"#!/bin/sh\nexec stdbuf -oL dbus-monitor --session {rules}\n")
        L.me("rm -f ~/chaos/bus.log; systemd-run --user --collect -q --unit=lab-chaos-bus -p StandardOutput=append:/home/tester/chaos/bus.log -- /home/tester/chaos/bus.sh"); time.sleep(1.5)
def saved(n):
    """How many times since mark n the person was told that a dictation VOCO ended in the middle of is in Review."""
    return sum(SAVED.lower() in line.lower() for line in since(n))


def start(ready=True, env="", more=""):
    """Starts VOCO as at login, in the tray. KillMode=process: when VOCO dies, systemd ends nothing it left behind,
    as nothing would in the scope a desktop starts it in, so whatever outlives it can be seen."""
    N["start"] += 1; unit = f"lab-chaos-voco-{N['start']}"
    exe = "/home/tester/start-voco" if L.DE in ("sway", "hyprland") else "snap run voco" if L.SNAP else "voco"
    L.me(f"systemd-run --user --collect -q --unit={unit} -p KillMode=process -E VOCO_PERFORMANCE_LOG=1 {env} {more} -- {exe}")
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
    return [t for _, t in entries()]
def entries():
    r = journal().get("recovered.json")
    return [(e.get("id"), e.get("text", "")) for e in r] if isinstance(r, list) else []
def ids(): return {i for i, _ in entries()}
def kept_since(before):
    """The newest text Review gained since ids(), by its id: the same sentence twice is two entries."""
    new = [t for i, t in entries() if i not in before]; return new[0] if new else ""
def reports():
    """The crash reports the desktop holds, by name (Ubuntu's Apport)."""
    return L.sh("ls /var/crash 2>/dev/null | tr '\\n' ' '")[1].split()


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
def strike(mode, pid, action, seconds=30, delay=0):
    """Runs the probe's strike (see PROBE) and returns what it reports."""
    return probe("strike", f"{mode} {pid} {action} {seconds} {delay}", root=(mode == "uinput"), timeout=seconds + 20) or {"hit": None}


def dumps(t):
    """What the system kept of a crash of VOCO's own processes since a time: core dumps, Ubuntu's reports, core files."""
    return ([" ".join(l.split()[4:12]) for l in L.crashes(t) if re.search(r"voco|python|WebKit", l)] + [r for r in reports() if re.search(r"voco|python|webkit", r, re.I)]
            + L.sh(f"find /home/tester /tmp -maxdepth 2 -name 'core*' -type f -newermt @{t} 2>/dev/null | head -5")[1].split())
def covers(kept, typed, ref):
    """Whether a text in Review holds what a dictation had typed when it ended: the clip's start, no shorter than what was typed."""
    return bool(kept) and head(ref, kept) <= .34 and len(L.words(kept)) >= len(L.words(typed)) - 3


def private_logs(since):
    """How many lines of what VOCO and the system logged since a time hold the long clip's words: must be none."""
    j = L.sh(f"journalctl --since=@{since} --no-pager -o cat 2>/dev/null | grep -icE '{WORDS}'", timeout=90)[1].strip()
    p = L.me(f"grep -rilE '{WORDS}' {L.STATE_DIR} --include='*.jsonl' --include='*.log' 2>/dev/null | tr '\\n' ' '; grep -rihE '{WORDS}' {L.STATE_DIR} --include='*.jsonl' --include='*.log' 2>/dev/null | wc -l", timeout=90)[1].strip()
    v = L.me(f"grep -icE '{WORDS}' ~/voco.log 2>/dev/null")[1].strip()
    return {"system and session journal lines": j, "state folder logs (files, lines)": p, "voco.log lines": v or "0"}


def step(name, f, *a):
    """One experiment. Whatever it raises is recorded, and VOCO is brought back for the next one."""
    L.log("──", name); target()
    try: f(*a)
    except Exception as e:
        traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e))
        try: L.q.shot(re.sub(r"[^a-z0-9]+", "-", name.lower())[:40])
        except Exception: pass
    try: restore(name)
    except Exception as e: traceback.print_exc(); L.check(f"{name}: VOCO could be brought back", False, repr(e))
def finish(name, since):
    """What must hold after a chaos scenario: VOCO runs, the microphone is closed, a dictation arrives, the logs hold no words."""
    dismiss(); L.close_targets(); restore(name); time.sleep(1.5)
    L.check(f"{name}: the microphone is closed at rest", not L.recording(), str(probe("mic")))
    logs = private_logs(since)
    L.check(f"{name}: no dictated word in any log", all(str(v).split()[-1] == "0" for v in logs.values()), logs)
    L.canary(name)
