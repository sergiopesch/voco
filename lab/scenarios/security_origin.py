"""Does the screen's lock stop VOCO whatever login VOCO was started from? VOCO follows the lock of the login it belongs
to. Login start and a click on its launcher put it with the desktop. Started from a terminal that belongs to another
login (over SSH with the desktop's variables, or in a tmux that was begun over SSH and is open on the desktop) it
belongs to that one, which never locks. For each: dictations with a lock in their middle, then the shortcut and
voco --toggle behind the lock, and the facts a repair needs: which login the kernel and logind give VOCO, the
compositor and the X server, and what each login says of itself.

Params: normal, ssh, tmux: how many locks each start gets (5, 5, 3; 0 leaves it out)."""
import json, time
import vmlib as L
from scenarios import security_base as B

FACTS = r'''
import json, os, socket, struct, sys
from gi.repository import Gio, GLib
bus = Gio.bus_get_sync(Gio.BusType.SYSTEM); out = {}
def call(path, iface, method, args): return bus.call_sync("org.freedesktop.login1", path, iface, method, args, None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
def login(pid):
    try: return call("/org/freedesktop/login1", "org.freedesktop.login1.Manager", "GetSessionByPID", GLib.Variant("(u)", (pid,)))[0].rsplit("/", 1)[-1]
    except GLib.Error as e: return "none: " + (Gio.DBusError.get_remote_error(e) or e.message)[-50:]
def about(pid):
    try: return {"pid": pid, "name": open(f"/proc/{pid}/comm").read().strip(), "login": login(pid), "cgroup": open(f"/proc/{pid}/cgroup").read().strip().split("::")[-1]}
    except OSError as e: return {"pid": pid, "error": repr(e)}
def listener(path):
    s = socket.socket(socket.AF_UNIX); s.settimeout(3)
    try:
        s.connect(path); pid, uid, _ = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)); return about(pid) if pid else {"pid": 0}
    except OSError as e: return {"error": repr(e)}
    finally: s.close()
voco = int(sys.argv[1]); out["voco"] = about(voco)
env = dict(l.split("=", 1) for l in open(f"/proc/{voco}/environ", errors="replace").read().split("\0") if "=" in l)
out["voco"]["variables"] = {k: env.get(k) for k in ("XDG_SESSION_ID", "XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DISPLAY")}
out["the compositor's socket"] = listener(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), os.environ.get("WAYLAND_DISPLAY") or "wayland-0"))
out["the X server's socket"] = listener("\0/tmp/.X11-unix/X" + (os.environ.get("DISPLAY") or ":0").split(":")[-1].split(".")[0])
out["logins"] = []
for s in call("/org/freedesktop/login1", "org.freedesktop.login1.Manager", "ListSessions", None)[0]:
    try: p = call(s[4], "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", ("org.freedesktop.login1.Session",)))[0]
    except GLib.Error: continue
    out["logins"].append({k: p.get(k) for k in ("Id", "Name", "Type", "Class", "State", "Active", "Remote", "Display", "LockedHint")} | {"Seat": p.get("Seat", ("",))[0]})
print(json.dumps(out))
'''


def facts(label):
    pid = L.voco_pid(); rc, out = L.py(FACTS, args=pid); d = B.last_json(out) if pid else None
    L.log(f"{label}: who belongs where\n" + (json.dumps(d, indent=1) if d else out[-600:])); return d or {}


def stopped():
    L.quit_voco(); L.sh("pkill -KILL -x voco; pkill -KILL -x xclip; true"); time.sleep(1.5)


def by_user_manager(): L.start_voco()
def over_ssh(): L.me("(setsid voco >/tmp/labsec-origin.log 2>&1 </dev/null &); sleep 1; true")
def in_tmux():
    """A tmux begun over SSH and left running, then opened on the desktop, a new window made in it, and voco typed there."""
    L.sh("command -v tmux >/dev/null || (apt-get install -y tmux || dnf install -y tmux) >/dev/null 2>&1", timeout=300)
    # As a bare SSH login does it, without the desktop's variables that L.me sets.
    L.sh("printf 'voco >/tmp/labsec-origin.log 2>&1\\n' > ~/v; tmux -L lab kill-server 2>/dev/null; tmux -L lab new-session -d -s lab; tmux -L lab ls", "tester", quiet=False)
    name, run = L.terminal_command("tmux -L lab attach -t lab")
    L.app(run, "labsec-tmux"); time.sleep(5); L.q.click(640, 420); time.sleep(.6)
    L.q.chord("ctrl+b"); time.sleep(.2); L.q.chord("c"); time.sleep(1.5); L.q.type("sh v\n"); time.sleep(2); L.q.shot("origin-tmux")


STARTS = {"normal": ("started with the desktop", by_user_manager), "ssh": ("started over SSH with the desktop's variables", over_ssh), "tmux": ("started in a tmux that was begun over SSH", in_tmux)}


def trials(label, n, say=L.check):
    """n dictations, each with a lock in its middle; then, still locked, whether the shortcut or voco --toggle opens the
    microphone. Returns (dictations locked, still recording 3 s after the lock, microphone opened behind the lock)."""
    heard = late = opened = 0
    for i in range(n):
        if not L.open_terminal(): break
        L.toggle(); time.sleep(1)
        if not L.recording(): L.cli_toggle(); time.sleep(1.5)   # without its shortcut, as under X11 in a Wayland desktop
        live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(3); before = L.terminal_text()
        locked = L.lock(); t = B.guest_time(); time.sleep(3); still = L.recording(); speech.wait()
        if still and i == 0: L.q.shot(f"origin-{label.split()[-1]}-still-recording"[:60])
        end = L.recording()
        if end: L.cli_toggle(); time.sleep(3)      # its own Stop, so that a start can be tried
        rest = not L.recording(); again = []
        for how, act in (("the shortcut", L.toggle), ("voco --toggle", L.cli_toggle)):
            act(); time.sleep(2.5)
            if L.recording():
                again.append(how); L.cli_toggle(); time.sleep(2.5)
        # It can also be left listening here: the unlock is no reason to go on.
        ok = L.unlock(); time.sleep(1.5); typed = L.terminal_text()[len(before):]
        if L.recording(): L.cli_toggle(); time.sleep(2.5)
        L.close_terminal()
        L.log(f"{label}, lock {i + 1}: recording before={live} locked={locked} 3 s later={still} at the clip's end={end} its Stop worked={rest} opened behind the lock by {again} unlocked={ok} text after the lock={typed[:80]!r} at {t}")
        if live and locked: heard += 1; late += still; opened += bool(again)
    say(f"VOCO {label}: the lock stops the dictation", heard > 0 and not late, f"the microphone was still open 3 s after the lock in {late} of {heard}")
    say(f"VOCO {label}: nothing opens the microphone behind the lock", heard > 0 and not opened, f"the shortcut or voco --toggle opened it in {opened} of {heard}")
    return heard, late, opened


def origin(which, n, say=L.check):
    label, start = STARTS[which]; B.mark(f"origin: {label}")
    # The VOCO that login itself started is the truest of the normal ones, so it is kept where it still runs.
    if which != "normal" or "voco\\x2dlogin" not in L.sh(f"cat /proc/{L.voco_pid() or 0}/cgroup 2>/dev/null")[1]: stopped(); start()
    pid = L.ready(90); time.sleep(6)
    if not pid: L.q.shot(f"origin-{which}"); return L.note(f"VOCO {label}", "didn't start, so nothing was learned: " + L.sh("tail -5 /tmp/labsec-origin.log | cut -c1-300")[1])
    if which == "tmux": L.me("tmux -L lab detach-client"); time.sleep(2)   # its terminal closes, and VOCO goes on in it
    facts(label); trials(label, n, say)
    said = L.me("(cat /tmp/labsec-origin.log 2>/dev/null; journalctl --user -b --no-pager -o cat _COMM=voco | tail -60) | grep -iE 'lock|login' | sort -u | tail -6 | cut -c1-300")[1]
    L.note(f"VOCO {label}: what its log says of the lock", said or "nothing"); L.me("rm -f /tmp/labsec-origin.log")


def run(P):
    B.watch(); B.mark("origin begins")
    try:
        for which, n in (("normal", 5), ("ssh", 5), ("tmux", 3)):
            if int(P.get(which, n)): origin(which, int(P.get(which, n)))
    finally:
        L.me("tmux -L lab kill-server 2>/dev/null; systemctl --user stop labsec-tmux 2>/dev/null; rm -f ~/v; true")
        stopped(); L.start_voco(); L.ready(90); time.sleep(5)
    B.mark("origin ends")
