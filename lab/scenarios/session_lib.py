"""Not a scenario: what the session scenarios share. logind's view of every login, a watcher inside the computer
that times each lock signal and each opening of the microphone, VOCO's own traces with wall-clock times, and each
desktop's own way to lock, unlock, log out and log in again."""
import json, threading, time
import vmlib as L

AFTER = False
def run(P): L.note("session_lib", "a library; it runs nothing")


# ── Time and logind ─────────────────────────────────────────────────────
def wall():
    """The computer's own clock, in seconds."""
    try: return float(L.sh("date +%s.%N", timeout=20)[1].strip().splitlines()[-1])
    except (ValueError, IndexError): return 0.0


def sessions():
    """Every login logind knows: {id: {Name, Type, Class, Active, State, VTNr, LockedHint, Remote, Seat, Scope}}."""
    out = L.sh("for s in $(loginctl list-sessions --no-legend | awk '{print $1}'); do echo \"== $s\"; "
               "loginctl show-session \"$s\" -p Name -p Type -p Class -p Active -p State -p VTNr -p LockedHint -p Remote -p Seat -p Scope -p Leader 2>/dev/null; done", timeout=30)[1]
    r, cur = {}, None
    for line in out.splitlines():
        if line.startswith("== "): cur = r.setdefault(line[3:].strip(), {})
        elif "=" in line and cur is not None: k, v = line.split("=", 1); cur[k] = v
    return r
def brief(ss=None):
    ss = sessions() if ss is None else ss
    return "; ".join(f"{i}:{s.get('Name')}/{s.get('Type')}/{s.get('Class')}/{s.get('State')}/vt{s.get('VTNr')}/seat={s.get('Seat') or '-'}/remote={s.get('Remote')}/locked={s.get('LockedHint')}" for i, s in ss.items())
def desk(user="tester", ss=None):
    """The id of the user's desktop login on this computer's seat: graphical, or the console Sway was started from."""
    ss = sessions() if ss is None else ss
    live = [(i, s) for i, s in ss.items() if s.get("Name") == user and s.get("Remote") == "no" and s.get("Seat") == "seat0" and s.get("Class") == "user" and s.get("State") != "closing"]
    for kinds in (("wayland", "x11"), ("tty",)):
        got = [i for i, s in live if s.get("Type") in kinds]
        if got: return got[0]
    return ""
def prop(sid, name): return L.sh(f"loginctl show-session {sid} -p {name} --value 2>/dev/null", timeout=20)[1].strip()
def active_vt(): return L.sh("cat /sys/class/tty/tty0/active", timeout=20)[1].strip().replace("tty", "")
def console_text(n):
    """What a text console shows, as the kernel holds it."""
    return " ".join(L.sh(f"cat /dev/vcs{n} 2>/dev/null | tr -d '\\000' | tr -s ' '", timeout=20)[1].split())


def until(f, seconds, step=.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = f()
        if v: return v
        time.sleep(step)
    return None


# ── A watcher inside the computer ───────────────────────────────────────
WATCH = r'''
import gi, json, os, subprocess, sys, threading, time
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
out = open("/tmp/session-watch-%d.jsonl" % os.getuid(), "a", buffering=1); mutex = threading.Lock()
def note(what, **more):
    with mutex: out.write(json.dumps({"t": time.time(), "what": what, **more}) + "\n")
def props(conn, sender, path, iface, signal, params):
    name, changed, _ = params.unpack()
    for k in ("LockedHint", "Active", "State", "IdleHint"):
        if k in changed: note(k, path=path.rsplit("/", 1)[-1], value=changed[k])
def asked(conn, sender, path, iface, signal, params): note(signal, path=path.rsplit("/", 1)[-1])
def sleeps(conn, sender, path, iface, signal, params): note("PrepareForSleep", value=params.unpack()[0])
system = Gio.bus_get_sync(Gio.BusType.SYSTEM)
system.signal_subscribe("org.freedesktop.login1", "org.freedesktop.DBus.Properties", "PropertiesChanged", None, "org.freedesktop.login1.Session", Gio.DBusSignalFlags.NONE, props)
for s in ("Lock", "Unlock"): system.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Session", s, None, None, Gio.DBusSignalFlags.NONE, asked)
system.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep", None, None, Gio.DBusSignalFlags.NONE, sleeps)
try:
    session = Gio.bus_get_sync(Gio.BusType.SESSION)
    def saver(conn, sender, path, iface, signal, params):
        try: note("ActiveChanged", iface=iface, value=params.unpack()[0])
        except Exception: pass
    session.signal_subscribe(None, None, "ActiveChanged", None, None, Gio.DBusSignalFlags.NONE, saver)
except GLib.Error as e: note("no session bus", error=str(e))
LOCKERS = {"swaylock", "hyprlock", "gtklock", "waylock", "i3lock", "slock", "xsecurelock", "xtrlock", "physlock", "xlock", "xscreensaver-gf", "xscreensaver-au", "kscreenlocker_g"}
def lockers():
    seen = set()
    while True:
        now = set()
        for p in os.listdir("/proc"):
            if p.isdigit():
                try: c = open("/proc/%s/comm" % p).read().strip()
                except OSError: continue
                if c in LOCKERS: now.add(c)
        for c in now - seen: note("locker-start", name=c)
        for c in seen - now: note("locker-end", name=c)
        seen = now; time.sleep(.04)
def mic():
    while True:
        p = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE, text=True)
        for line in p.stdout:
            if "source-output" in line and ("'new'" in line or "'remove'" in line): note("mic", value="new" if "'new'" in line else "remove", line=line.strip())
        note("pactl subscribe ended"); time.sleep(2)
if "lockers" in sys.argv: threading.Thread(target=lockers, daemon=True).start()
threading.Thread(target=mic, daemon=True).start()
note("watching"); GLib.MainLoop().run()
'''
# Root reads the keys of VOCO's own keyboard (uinput) and of the lab's keyboard as the kernel stamps them.
KEYS = r'''
import json, os, re, struct, threading, time
out = open("/tmp/session-keys.jsonl", "a", buffering=1); mutex = threading.Lock(); seen = set()
def read(path, name):
    try:
        with open(path, "rb", buffering=0) as f:
            while True:
                b = f.read(24)
                if len(b) < 24: break
                s, us, kind, code, value = struct.unpack("llHHi", b)
                if kind == 1 and value != 2:
                    with mutex: out.write(json.dumps({"t": s + us / 1e6, "dev": name, "node": os.path.basename(path), "code": code, "down": value}) + "\n")
    except OSError: pass
    seen.discard(path)
while True:
    try: blocks = open("/proc/bus/input/devices").read().split("\n\n")
    except OSError: blocks = []
    for b in blocks:
        n = re.search(r'N: Name="(.*)"', b); h = re.search(r"H: Handlers=.*?(event\d+)", b)
        if not n or not h: continue
        if "VOCO" in n[1] or "ydotool" in n[1] or "Keyboard" in n[1] or "keyboard" in n[1]:
            path = "/dev/input/" + h[1]
            if path not in seen:
                seen.add(path); threading.Thread(target=read, args=(path, n[1]), daemon=True).start()
    time.sleep(1)
'''
# VOCO's own traces, each with the wall-clock time it happened: the performance log (run id + microseconds) and
# the shortcut trace (milliseconds since the start of its run, matched to the performance log's app_start).
TRACE = r'''
import glob, json, os, re, sys
state, since, pat = os.path.expanduser(sys.argv[1]), float(sys.argv[2]), re.compile(sys.argv[3])
rows, starts = [], []
for f in sorted(glob.glob(state + "/performance/*"), key=os.path.getmtime):
    for line in open(f, errors="replace"):
        try: r = json.loads(line); t = int(str(r["run_id"]).split("-")[0]) / 1e6 + r["t_us"] / 1e6
        except (ValueError, KeyError, TypeError): continue
        name = r.get("name") if r.get("event") == "lifecycle" else r.get("event")
        if name == "speech_quality":
            # Rust's own record of each paste it was asked for: what came of it and which keyboard sent the keys.
            if r.get("stage") != "native_dispatch": continue
            name = "paste:" + str(r.get("outcome"))
        if name == "app_start": starts.append(t)
        if name in ("resource_sample", "speech_exchange", None): continue
        rows.append((t, "perf", name, {k: r[k] for k in ("duration_ms", "dictation_session_id", "reason", "stage", "outcome", "version", "paste_keys", "selection_read", "delivery_seq") if k in r}))
runs, last = [], None
try: lines = open(state + "/hotkey-trace.jsonl", errors="replace").read().splitlines()
except OSError: lines = []
for line in lines:
    try: r = json.loads(line); seq, t = int(r["seq"]), float(r["t_ms"])
    except (ValueError, KeyError, TypeError): continue
    if last is None or seq <= last: runs.append([])
    last = seq; runs[-1].append((t, r.get("event"), r.get("backend_used")))
starts.sort()
for back, run in enumerate(reversed(runs), 1):
    if back > len(starts): break
    at = [t for t, e, _ in run if e == "app_start"]
    if not at: continue
    base = starts[-back] - at[0] / 1e3
    for t, e, b in run: rows.append((base + t / 1e3, "key", e, {"backend": b}))
perf = {(round(t, 1), n) for t, s, n, _ in rows if s == "perf"}
for t, s, n, x in sorted(rows, key=lambda r: r[0]):
    if t >= since and n and pat.search(n) and not (s == "key" and (round(t, 1), n) in perf): print(json.dumps([round(t, 3), s, n, x]))
'''


def install_tools():
    L.me("cat > /tmp/session_watch.py", stdin=WATCH); L.me("cat > /tmp/session_trace.py", stdin=TRACE); L.sh("cat > /root/session_keys.py", stdin=KEYS)
def watch_start(user="tester"):
    """Starts the watcher in the person's session and the key reader as root, if they don't run yet."""
    install_tools()
    L.sh("systemctl is-active -q session-keys || systemd-run -q --collect --unit=session-keys python3 /root/session_keys.py")
    more = "lockers" if L.DE in ("sway", "hyprland") else ""
    as_user(user, f"systemctl --user is-active -q session-watch || systemd-run --user --collect -q --unit=session-watch python3 /tmp/session_watch.py {more}")
    time.sleep(1.5)
UIDS = {}
def uid(user):
    if user not in UIDS: UIDS[user] = L.sh(f"id -u {user}")[1].strip()
    return UIDS[user]
def as_user(user, cmd, timeout=60, stdin=None):
    """A shell command as a person with their session's environment; tester goes through the lab's own way."""
    if user == "tester": return L.me(cmd, timeout=timeout, stdin=stdin)
    return L.sh(L.ENV + cmd, user, timeout, True, stdin)
def _rows(out):
    r = []
    for line in out.splitlines():
        if line.startswith(("{", "[")):
            try: r.append(json.loads(line))
            except ValueError: pass
    return r
def watched(since, user="tester"):
    """What the watcher saw since a wall-clock time: [{t, what, ...}]."""
    return [r for r in _rows(L.sh(f"tail -n 3000 /tmp/session-watch-{uid(user)}.jsonl 2>/dev/null", timeout=30, keep=10**7)[1]) if r.get("t", 0) >= since]
def keys(since, device="VOCO"):
    """Key presses and releases the kernel saw since a time, on devices whose name holds `device`: [{t, dev, code, down}]."""
    return [r for r in _rows(L.sh("tail -n 4000 /tmp/session-keys.jsonl 2>/dev/null", timeout=30, keep=10**7)[1]) if r.get("t", 0) >= since and device in r.get("dev", "")]
def trace(since, pattern=".", user="tester"):
    """VOCO's own trace since a wall-clock time: [(time, 'perf' or 'key', name, fields)]."""
    state = L.STATE_DIR if user == "tester" else "~/.local/state/voco"
    out = as_user(user, f"python3 /tmp/session_trace.py {state} {since} '{pattern}' | tail -n 400", timeout=60)[1]
    return [tuple(r) for r in _rows(out)]
def show(rows, t0, limit=40):
    """Trace or watcher rows as one line, times relative to t0."""
    def one(r):
        if isinstance(r, dict): return f"{r['t'] - t0:+.2f} {r['what']}{'=' + str(r['value']) if 'value' in r else ''}{'(' + r['name'] + ')' if 'name' in r else ''}"
        return f"{r[0] - t0:+.2f} {r[2]}{'/' + str(r[3]['backend']) if r[3].get('backend') else ''}"
    return " | ".join(one(r) for r in rows[:limit])


# ── VOCO as this login started it ───────────────────────────────────────
def voco_pids(user="tester"): return L.sh(f"pgrep -x -u {user} voco", timeout=20)[1].split()
def voco_env(name, user="tester"):
    pids = voco_pids(user)
    return L.sh(f"tr '\\0' '\\n' < /proc/{pids[0]}/environ | grep -E '^{name}=' | cut -d= -f2-")[1].strip() if pids else ""
def facts(label, user="tester"):
    """How VOCO stands in this login: its processes, where logind and systemd put them, and what logind lists."""
    pids = voco_pids(user); out = ""
    for p in pids:
        out += L.sh(f"echo pid={p} loginuid=$(cat /proc/{p}/loginuid) session_env=$(tr '\\0' '\\n' < /proc/{p}/environ | grep -E '^XDG_SESSION_ID=') type_env=$(tr '\\0' '\\n' < /proc/{p}/environ | grep -E '^XDG_SESSION_TYPE=') "
                    f"wayland_env=$(tr '\\0' '\\n' < /proc/{p}/environ | grep -E '^WAYLAND_DISPLAY=') display_env=$(tr '\\0' '\\n' < /proc/{p}/environ | grep -E '^DISPLAY='); cat /proc/{p}/cgroup; ps -o lstart=,args= -p {p}")[1] + "\n"
    out += "manager env: " + as_user(user, "systemctl --user show-environment | grep -E '^(XDG_SESSION|XDG_VTNR|XDG_SEAT|WAYLAND_DISPLAY|DISPLAY)' | tr '\\n' ' '")[1]
    out += "\nsessions: " + brief() + "\nuinput: " + L.sh("getfacl -p /dev/uinput 2>/dev/null | grep -vE '^#|^$' | tr '\\n' ' '")[1]
    L.note(f"{label}: how VOCO stands", out); return pids


def prepare():
    """Once in each computer: turns on VOCO's shortcut trace beside its timing log, in the files a login reads, and
    restarts the computer so that VOCO is the one this desktop started at login, not one the lab started."""
    if voco_env("VOCO_HOTKEY_TRACE") == "1" and L.sh("test -e /root/session-prepared")[0] == 0:
        watch_start(); return True
    L.me(r"""mkdir -p ~/.config/environment.d ~/.config/plasma-workspace/env
printf 'VOCO_PERFORMANCE_LOG=1\nVOCO_HOTKEY_TRACE=1\n' > ~/.config/environment.d/voco-lab.conf
printf 'export VOCO_PERFORMANCE_LOG=1 VOCO_HOTKEY_TRACE=1\n' > ~/.config/plasma-workspace/env/voco-lab.sh
for f in ~/.profile ~/.xsessionrc; do grep -qs VOCO_HOTKEY_TRACE $f || printf 'export VOCO_PERFORMANCE_LOG=1 VOCO_HOTKEY_TRACE=1\n' >> $f; done
[ -f ~/start-voco ] && sed -i 's/VOCO_PERFORMANCE_LOG=1 RUST_LOG/VOCO_PERFORMANCE_LOG=1 VOCO_HOTKEY_TRACE=1 RUST_LOG/' ~/start-voco
systemctl --user set-environment VOCO_HOTKEY_TRACE=1 VOCO_PERFORMANCE_LOG=1; true""")
    L.sh("touch /root/session-prepared")
    L.restart(); pid = L.ready(120); time.sleep(8); watch_start()
    L.check("VOCO starts at login, once, after the restart", bool(pid) and len(voco_pids()) == 1, f"pids={voco_pids()} trace={voco_env('VOCO_HOTKEY_TRACE')!r}")
    facts("after the restart"); login_canary("the restart"); return bool(pid)


def login_canary(label):
    """Does the VOCO that this login itself started take the shortcut and type? If not, the facts are kept and VOCO is
    started afresh, so that what follows tests what it means to test."""
    if not L.open_terminal(): return False
    before = L.terminal_text(); got, ref, live = L.dictate(L.terminal_text, L.SHORT); ok = live and L.good(ref, got)
    if not ok:
        L.q.shot("login-start-no-words"); tr = trace(wall() - 40, "paste:|eval_toggle|toggle_event|dictation_trigger|session_locked")
        L.log(f"after {label}: console in front {active_vt()}; logind {brief()}; trace {show(tr, wall())}; VOCO said: {L.voco_log(12)}")
        at_rest(); L.quit_voco(); time.sleep(1); native_start(); time.sleep(6); L.q.click(640, 420); time.sleep(.5)
        got2, ref, live2 = L.dictate(L.terminal_text, L.SHORT)
        L.note(f"after {label}: once VOCO was quit and started again", f"live={live2} got={got2!r}")
    L.check(f"after {label}: a dictation arrives from the VOCO this login started", ok, f"live={live} got={got!r} (before: {before[-20:]!r})")
    L.close_terminal(); return ok


def native_start():
    """Starts VOCO as this desktop itself would, where the lab's own way would put it outside the login: Sway and
    Hyprland start it as their own child."""
    if L.DE == "sway": L.me("swaymsg exec /home/tester/start-voco")
    elif L.DE == "hyprland": L.me("hyprctl dispatch exec /home/tester/start-voco")
    else: L.start_voco()
    return L.ready(90)


# ── Speech that can be cut short ────────────────────────────────────────
class Speech:
    """Speaks clips one after another on a thread; stop() cuts it short."""
    def __init__(s, ids, mic=1):
        s.ids, s.mic, s.p, s.cut = list(ids), mic, None, False; s.t = threading.Thread(target=s._run, daemon=True); s.t.start()
    def _run(s):
        for i in s.ids:
            if s.cut: return
            s.p = L.play(L.clip(i), s.mic); s.p.wait(); time.sleep(.25)
    def stop(s):
        s.cut = True
        try: s.p and s.p.terminate()
        except OSError: pass
        s.t.join(5)
    def wait(s, seconds=120): s.t.join(seconds)
TALK = ["1462-170138-0000", "1673-143396-0000", "422-122949-0000"]   # about fifty seconds of continuous speech


def at_rest(seconds=6):
    """Brings VOCO to rest whatever came before: stops a dictation that is still listening. True when the microphone is closed."""
    if not L.recording(): return True
    L.toggle()
    if until(lambda: not L.recording(), seconds): return True
    L.cli_toggle(); return bool(until(lambda: not L.recording(), seconds))
def start_dictation(seconds=5):
    """Presses the shortcut and waits for the microphone. True when it opened."""
    at_rest(); L.toggle(); return bool(until(L.recording, seconds, .15))


# ── Locking, each desktop's own way ─────────────────────────────────────
SAVER = {"xfce": "xfce4-screensaver-command", "mate": "mate-screensaver-command", "cinnamon": "cinnamon-screensaver-command", "cinnamon-wayland": "cinnamon-screensaver-command"}
def is_locked():
    """Whether the screen is locked, asked of the desktop's own locker, not of VOCO."""
    if L.DE in ("sway", "hyprland"): return L.sh("pgrep -x swaylock || pgrep -x hyprlock", timeout=20)[0] == 0
    if L.DE in SAVER: return "is active" in L.me(f"{SAVER[L.DE]} --query 2>&1", timeout=20)[1]
    sid = desk(); return bool(sid) and prop(sid, "LockedHint") == "yes"
def lock_ways():
    if L.DE == "gnome": return ["key", "loginctl", "dbus"]
    if L.DE == "kde": return ["key", "loginctl"]
    if L.DE in SAVER: return ["key", "command", "loginctl"]
    return ["command", "bind"]
def do_lock(way):
    """Asks for the lock one way and returns at once; whether it locked is for is_locked() to say."""
    if way == "key": L.q.chord("meta_l+l" if L.DE in ("gnome", "kde") else "ctrl+alt+l")
    elif way == "loginctl": L.sh(f"loginctl lock-session {desk()}", timeout=20)
    elif way == "dbus": L.me("gdbus call --session --dest org.gnome.ScreenSaver --object-path /org/gnome/ScreenSaver --method org.gnome.ScreenSaver.Lock >/dev/null", timeout=20)
    elif way == "command" and L.DE in SAVER: L.me(f"{SAVER[L.DE]} --lock", timeout=20)
    elif way == "command": L.app("swaylock -c 000000" if L.DE == "sway" else "hyprlock", f"lab-lock-{int(time.time())}")
    elif way == "bind": L.me("swaymsg exec 'swaylock -c 000000'" if L.DE == "sway" else "hyprctl dispatch exec hyprlock", timeout=20)   # as a key bound in the compositor starts it
    else: raise ValueError(way)
def unlock():
    """Types the person's password at the lock screen. True when the desktop says it is unlocked."""
    if not is_locked(): return True
    if L.DE in ("sway", "hyprland"):
        for _ in range(3):
            L.q.chord("esc"); time.sleep(.4); L.q.type("tester"); L.q.chord("ret")
            if until(lambda: not is_locked(), 10, .5): time.sleep(1); return True
        L.me("pkill -USR1 -x swaylock; pkill -USR1 -x hyprlock; true"); return bool(until(lambda: not is_locked(), 6, .5))
    if L.DE in SAVER:
        for _ in range(3):
            L.q.chord("shift"); time.sleep(2.5); L.q.type("tester"); L.q.chord("ret")
            if until(lambda: not is_locked(), 10, .5): time.sleep(1.5); return True
            L.q.chord("esc"); time.sleep(2)
        return False
    for _ in range(3):
        L.q.chord("esc"); time.sleep(1); L.q.chord("ret"); time.sleep(3); L.q.type("tester"); L.q.chord("ret")
        if until(lambda: not is_locked(), 12, .5): time.sleep(2); return True
    return False
def clipboard():
    """What the clipboard holds now (public test speech only)."""
    return L.me("timeout 5 wl-paste -n 2>/dev/null || timeout 5 xclip -o -selection clipboard 2>/dev/null", timeout=20)[1][:400]


def locked_trial(label, how, lead=4.0, talk=TALK, toggles=6, burst=12, read=None):
    """One dictation that the screen is locked in the middle of, `lead` seconds into continuous speech, by `how()`,
    which returns once it has asked. What must hold: the microphone closes, VOCO sends no keys once the lock is
    reported, the shortcut and `voco --toggle` open nothing while locked, nothing arrives in the app behind the
    lock, and a dictation works again afterwards. Returns the measurements."""
    read = read or L.terminal_text; before = read(); m = {"label": label}
    live = start_dictation(); speech = Speech(talk); time.sleep(lead)
    typed_before = read()[len(before):]
    t0 = wall(); how(); t1 = wall()
    locked = bool(until(is_locked, 10, .15)); mic_closed = bool(until(lambda: not L.recording(), 8, .2))
    time.sleep(1.2); at_lock = read()
    # While locked: the person's shortcut and the command, time and again, with speech still in the room.
    opened = 0
    for i in range(toggles):
        (L.toggle if i % 2 == 0 else L.cli_toggle)(); time.sleep(.7)
        if L.recording(): opened += 1; time.sleep(2.5)
    if burst: L.me(f"for i in $(seq {burst}); do voco --toggle; sleep 0.35; done", timeout=60); time.sleep(1)
    still = L.recording(); speech.stop(); L.q.shot(f"{label}-locked")
    w = watched(t0 - .5); tr = trace(t0 - 1)
    said = [r["t"] for r in w if (r["what"] == "LockedHint" and r.get("value") is True) or (r["what"] == "ActiveChanged" and r.get("value") is True) or r["what"] == "locker-start" or (r["what"] == "Active" and r.get("value") is False)]
    t_said = min(said) if said else None
    m.update(live=live, locked=locked, mic_closed=mic_closed, asked=round(t1 - t0, 2), still=still, opened_while_locked=opened, **measure(t0, t_said, w, tr))
    m["opened_while_locked"] += m.pop("reopened")
    ok = unlock(); time.sleep(1.5); after = read(); behind = after[len(at_lock):] if after.startswith(at_lock) else after
    clip = clipboard(); idle = not L.recording()
    L.q.click(640, 420); time.sleep(.5); got, ref, live2 = L.dictate(read, L.SHORT); again = live2 and L.good(ref, got)
    if not again:   # once more: the first press after an unlock may only have brought the keyboard back
        L.q.shot(f"{label}-after-unlock"); at_rest(); got, ref, live2 = L.dictate(read, L.SHORT); m["second_try"] = live2 and L.good(ref, got)
    m.update(unlocked=ok, behind=behind, idle_after_unlock=idle, again=again, typed_before=len(typed_before.split()), typed_in_all=len(at_lock[len(before):].split()), clipboard=len(clip.split()))
    L.log(f"{label}: watcher {show(w, t0)}"); L.log(f"{label}: trace {show(tr, t0, 60)}")
    return m


# A paste's record is written when the paste ends, up to about 0.35 s after its keys went out.
PASTE_TAIL = .45
def measure(t0, t_said, w, tr):
    """What the watcher and VOCO's trace say about a lock or a switch away asked for at t0 and reported at t_said."""
    stops = [r for r in tr if r[2] == "session_locked_stop"]
    sent = [r[0] for r in tr if r[2] == "paste:dispatched"]; refused = [r[0] for r in tr if r[2].startswith("paste:") and r[2] != "paste:dispatched" and r[0] >= t0]
    kern = [k["t"] for k in keys(t0 - 1) if k["down"] == 1 and k["code"] == 110]   # Insert on VOCO's own keyboard, as the kernel saw it
    mic_events = [r for r in w if r["what"] == "mic"]
    closed_at = next((r["t"] for r in mic_events if r["value"] == "remove" and r["t"] >= t0), None)
    reopened = [r["t"] for r in mic_events if r["value"] == "new" and t_said and r["t"] > t_said + .3]
    late = [round(t - t_said, 2) for t in sent if t_said and t > t_said + PASTE_TAIL] + [round(t - t_said, 2) for t in kern if t_said and t > t_said + .1]
    return dict(said=None if t_said is None else round(t_said - t0, 2), stop=[(round(r[0] - t0, 2), r[3].get("backend")) for r in stops],
                mic=None if closed_at is None else round(closed_at - t0, 2), reopened=len(reopened), keys_late=late, refused=len(refused),
                pastes_in_window=len([t for t in sent if t >= t0 and (t_said is None or t <= t_said + PASTE_TAIL)]),
                kernel_keys_in_window=[round(t - t0, 2) for t in kern if t >= t0 and (t_said is None or t <= t_said + .1)])


def judge(label, m, need_lock=True):
    """The checks every locked trial ends with."""
    L.check(f"{label}: the dictation ran and the screen locked", m["live"] and (m["locked"] or not need_lock), f"microphone opened={m['live']} locked={m['locked']} (asked in {m['asked']} s, reported {m['said']} s after)")
    L.check(f"{label}: the microphone closed", m["mic_closed"] and not m["still"], f"closed {m['mic']} s after the lock was asked for; VOCO's stop {m['stop']}; open at the end={m['still']}")
    L.check(f"{label}: no keys once the lock was reported", not m["keys_late"], f"keys later than the report (s after it): {m['keys_late']}; pastes between the request and the report: {m['pastes_in_window']}, Insert presses the kernel saw then: {m['kernel_keys_in_window']}; pastes VOCO refused: {m['refused']}")
    L.check(f"{label}: the shortcut and voco --toggle open nothing while locked", m["opened_while_locked"] == 0, f"microphone opened {m['opened_while_locked']} times")
    L.check(f"{label}: nothing reached the app behind the lock", m["unlocked"] and not m["behind"].strip(), f"unlocked={m['unlocked']} arrived={m['behind']!r}")
    L.check(f"{label}: at rest after unlocking, and the next dictation arrives", m["idle_after_unlock"] and (m["again"] or m.get("second_try") is True),
            f"microphone closed={m['idle_after_unlock']} first try={m['again']} second try={m.get('second_try')}")
    if not m["again"] and m.get("second_try"): L.note(f"{label}: the first dictation after unlocking didn't arrive, the second did", "")
    L.note(f"{label}: words", f"typed before the lock {m['typed_before']}, in all {m['typed_in_all']}, on the clipboard afterwards {m['clipboard']}")


# ── Leaving and coming back ─────────────────────────────────────────────
def logout(user="tester"):
    """Ends the desktop session as its own menu does."""
    cmd = {"gnome": "gnome-session-quit --logout --no-prompt", "xfce": "xfce4-session-logout --logout --fast", "mate": "mate-session-save --force-logout",
           "cinnamon": "cinnamon-session-quit --logout --no-prompt", "cinnamon-wayland": "cinnamon-session-quit --logout --no-prompt",
           "kde": "qdbus6 org.kde.Shutdown /Shutdown org.kde.Shutdown.logout 2>/dev/null || qdbus org.kde.ksmserver /KSMServer logout 0 0 0",
           "sway": "swaymsg exit", "hyprland": "hyprctl dispatch exit"}[L.DE]
    return as_user(user, cmd + " >/dev/null 2>&1 &", timeout=20)
def login(user="tester", seconds=120, first=None):
    """Signs in again at whatever the display manager shows after a logout. Returns the new login's id, or ''."""
    if L.DE in ("sway", "hyprland"):   # the console signs in by itself and starts the compositor
        sid = until(lambda: L.sh(f"pgrep -u {user} -x {L.UP}")[0] == 0 and desk(user), seconds, 2); time.sleep(6); return sid or ""
    time.sleep(8); L.q.shot("greeter")
    for attempt in range(3):
        if desk(user) and L.sh(f"pgrep -u {user} -x {L.UP}")[0] == 0: break
        if L.DE == "gnome":
            # GDM lists the people; the one who was last here is first. Enter chooses, then the password.
            if attempt == 1: L.click_words(first or "Alex", 8)
            else: L.q.chord("ret")
            time.sleep(3)
        L.q.type("tester"); L.q.chord("ret")
        if until(lambda: desk(user) and L.sh(f"pgrep -u {user} -x {L.UP}")[0] == 0, 40, 2): break
        L.q.shot(f"greeter-{attempt}"); L.log("greeter shows:", L.screen_words()[:400])
    sid = desk(user)
    if sid: time.sleep(12); L.DE == "gnome" and L.q.chord("esc"); time.sleep(1)
    return sid or ""
