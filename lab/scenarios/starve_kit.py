"""What the starve scenarios share: the notifications VOCO sends, its own log, pressure (busy processors, a frozen
or throttled process, a slow disk), and one measured dictation that says whether the words arrived whole, were cut
short with a message, or were lost in silence. Run as a scenario it records the facts of this computer and proves
that the notification watcher sees a notification."""
import json, re, shlex, threading, time
import vmlib as L

NOTES = "/dev/shm/lab-notes.jsonl"   # in memory: a full disk must not lose the lab's own record
MATCH = "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
MODEL = "/usr/lib/voco/speech/models/nemotron-speech-streaming-en-0.6b.q8_0.gguf"


# ── What VOCO told the person ───────────────────────────────────────────
def watch():
    """Records every desktop notification of the session from now on. Safe to call again."""
    if L.me("systemctl --user is-active lab-notes")[1].strip() == "active": return
    L.me("systemctl --user reset-failed lab-notes 2>/dev/null; true")
    L.app("sh -c " + shlex.quote(f'exec busctl --user monitor --json=short --match "{MATCH}" >> {NOTES} 2>/dev/shm/lab-notes.err'), "lab-notes")
    time.sleep(2)


def notes():
    """Every notification so far, oldest first: [(sender's name, title, body)]."""
    out = []
    for l in L.me(f"cat {NOTES} 2>/dev/null", timeout=90)[1].splitlines():
        if '"Notify"' not in l: continue
        try: d = json.loads(l)["payload"]["data"]; out.append((str(d[0]), str(d[3]), str(d[4])))
        except (ValueError, KeyError, IndexError, TypeError): pass
    return out


def said(since):
    """VOCO's notifications after the first `since` of all: ['title: body']."""
    return [f"{t}: {b}" for a, t, b in notes()[since:] if a == "VOCO"]


# ── VOCO's own records ──────────────────────────────────────────────────
PERF = f'f=$(find {L.STATE_DIR} -name performance.jsonl 2>/dev/null | head -1); [ -n "$f" ] && '
def perf_mark():
    out = L.me(PERF + 'wc -l < "$f"', timeout=60)[1].strip()
    return int(out) if out.isdigit() else 0
def perf_since(mark, pattern, n=14):
    """Lines of VOCO's timing log after a mark that match a pattern, shortened. The log holds no dictated words."""
    out = L.me(PERF + f'tail -n +{mark + 1} "$f" | grep -E {shlex.quote(pattern)} | grep -vE "resource_sample|audio_level" | tail -{n} | cut -c1-420', timeout=60)[1]
    return [re.sub(r'"(seq|t_ms|session_type|backend_used|stream_session_hash|unix_ms|pid|run_id)":("[^"]*"|[^,}]*),?', "", l) for l in out.splitlines()]
FAILURES = "speech_queue_failed|speech_worker_failed|outcome\":\"(?!ok|dispatched|inserted|success)|dictation_interrupted|capture_health|stream_failed|paste_unavailable|web_process"
def failures(mark):
    out = L.me(PERF + f'tail -n +{mark + 1} "$f" | grep -P {shlex.quote(FAILURES)} | tail -8 | cut -c1-300', timeout=60)[1]
    return [re.sub(r'"(seq|t_ms|session_type|backend_used|stream_session_hash|unix_ms|pid|run_id)":("[^"]*"|[^,}]*),?', "", l) for l in out.splitlines()]


def worker_log(n=3, pattern="worker_ready|worker_startup_failed"):
    """The speech worker's own last records of a kind: how long the model took to load and warm up."""
    return L.me(f"tail -c 2000000 {L.STATE_DIR}/stream-performance/worker.jsonl 2>/dev/null | grep -E {shlex.quote(pattern)} | tail -{n} | cut -c1-600", timeout=60)[1]


def voco_said(n=40, pattern="."):
    """VOCO's own log lines (the session's journal, or ~/voco.log where the compositor starts it)."""
    return L.me(f"if [ -s ~/voco.log ]; then cat ~/voco.log; else journalctl --user -b --no-pager -o cat _COMM=voco 2>/dev/null; fi | grep -E {shlex.quote(pattern)} | tail -{n} | cut -c1-300", timeout=60)[1]


def status():
    """What VOCO's tray or panel says now, from its debug log (start it with debug=True)."""
    m = re.findall(r"status='([^']*)'", voco_said(3, "Tray update"))
    return m[-1] if m else ""


# ── VOCO's processes ────────────────────────────────────────────────────
def worker_pid(): return L.me("pgrep -f stream_worker.py | head -1")[1].strip()
def web_pid():
    for p, v in L.procs().items():
        if v[0].startswith("WebKitWeb"): return p
    return ""
def unit_of(pid):
    """The systemd user unit a process runs in, as it was really started."""
    out = L.me(f"cat /proc/{pid}/cgroup 2>/dev/null")[1].strip()
    return out.rsplit("/", 1)[-1] if out else ""


def start(props=(), env=(), debug=True, unit="lab-voco", seconds=90, wait=True):
    """Starts VOCO as at login, in its own unit, with systemd properties (limits) and environment for this start only."""
    # VOCO's clipboard helpers (xclip) outlive it and block SIGTERM. Without a short stop the old unit stays for
    # 45 to 90 s and the next start fails, which round 1 took for a VOCO that was gone.
    L.me(f"systemctl --user kill -s KILL {unit} 2>/dev/null; systemctl --user stop {unit} 2>/dev/null; systemctl --user reset-failed {unit} 2>/dev/null; true")
    props = ("TimeoutStopSec=2", "TimeoutStopFailureMode=terminate", *props)
    e = " ".join(f"-E {shlex.quote(x)}" for x in ("VOCO_PERFORMANCE_LOG=1", *(("RUST_LOG=debug",) if debug else ()), *env))
    p = " ".join(f"-p {shlex.quote(x)}" for x in props)
    rc, out = L.me(f"systemd-run --user --collect -q --unit={unit} {p} {e} -- voco")
    if rc: L.log("start:", out)
    if not wait: return L.voco_pid()
    return L.ready(seconds)


def restart(debug=True, props=(), env=()):
    """Quits VOCO and starts it again; True once its worker runs."""
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); time.sleep(1.5)
    pid = start(props, env, debug); time.sleep(6); return pid


def warm(seconds=90):
    """Waits until the speech model is warm: the worker's own record of readiness that is newer than `since`."""
    return L.wait("the model", lambda: "Bundled Nemotron streaming model ready" in voco_said(400, "Nemotron"), seconds, 1)


# ── Pressure ────────────────────────────────────────────────────────────
def cpus():
    out = L.sh("nproc")[1].strip()
    return int(out) if out.isdigit() else 4


def busy(n, nice=0, user=True, unit="lab-hog"):
    """n endless loops: the person's own program in their session, as a compile in a terminal is, or a system service."""
    loop = f"for i in $(seq {n}); do (while :; do :; done) & done; wait"
    run = L.me if user else L.sh
    rc, out = run(f"systemd-run {'--user' if user else ''} --collect -q --unit={unit} -p Nice={nice} -- sh -c {shlex.quote(loop)}")
    if rc: L.log("busy:", out)
    return rc == 0


def idle(unit="lab-hog"):
    L.me(f"systemctl --user stop {unit} 2>/dev/null; true", timeout=120); L.sh(f"systemctl stop {unit} 2>/dev/null; true", timeout=120)


def freeze(pid, seconds):
    """Stops a process for some seconds, as a machine that swaps or a debugger does, then lets it go on."""
    L.sh(f"kill -STOP {pid}; sleep {seconds}; kill -CONT {pid}", timeout=seconds + 60)


THROTTLE = r'''
import os, signal, sys, time
pid, share, period, seconds = int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
def bye(*_): raise SystemExit
signal.signal(signal.SIGTERM, bye)
end = time.monotonic() + seconds
try:
    while time.monotonic() < end:
        os.kill(pid, signal.SIGCONT); time.sleep(period * share)
        os.kill(pid, signal.SIGSTOP); time.sleep(period * (1 - share))
finally:
    try: os.kill(pid, signal.SIGCONT)
    except OSError: pass
'''
def throttle(pid, share, seconds=120, period=.1):
    """Lets a process run only this share of the time (0.05 is a 5 % CPU quota), by stopping and continuing it."""
    L.sh("cat > /root/lab-throttle.py", stdin=THROTTLE)
    L.sh(f"systemctl stop lab-throttle 2>/dev/null; systemd-run --collect -q --unit=lab-throttle -p Nice=-15 -- python3 /root/lab-throttle.py {pid} {share} {period} {seconds}")
def unthrottle(pid=""):
    L.sh(f"systemctl stop lab-throttle 2>/dev/null; sleep .3; {('kill -CONT ' + str(pid)) if pid else 'true'}; true")


def disk():
    """QEMU's name for the computer's disk, for disk_speed."""
    for d in L.q.q("query-block"):
        if "disk.qcow2" in json.dumps(d.get("inserted", {})): return d
    return {}
def disk_speed(read_mb=0, write_mb=0, read_ops=0, write_ops=0):
    """Makes the whole disk as slow as this (0 is no limit), as an old or failing drive is."""
    d = disk(); a = {"bps": 0, "bps_rd": int(read_mb * 1e6), "bps_wr": int(write_mb * 1e6), "iops": 0, "iops_rd": int(read_ops), "iops_wr": int(write_ops)}
    for key in ("device", "id"):
        name = d.get("device") if key == "device" else (d.get("qdev") or "")
        if not name: continue
        try: L.q.q("block_set_io_throttle", **{key: name}, **a); L.log("disk speed", a, "on", name); return True
        except RuntimeError as e: L.log("disk speed refused for", key, name, e)
    return False


def forget_model():
    """Drops the speech model from memory's file cache, so its next load reads the disk as after a restart."""
    L.sh("sync", timeout=300); L.py("import os, sys; f = os.open(sys.argv[1], os.O_RDONLY); os.posix_fadvise(f, 0, 0, os.POSIX_FADV_DONTNEED)", "root", args=MODEL)
    return cached_mb()


def cached_mb(path=MODEL):
    """How much of a file is in memory's file cache, in MB, or -1."""
    out = L.py(MINCORE, "root", args=path)[1].strip()
    return int(out) // 1000000 if out.isdigit() else -1
MINCORE = """
import ctypes, mmap, os, sys
f = os.open(sys.argv[1], os.O_RDONLY); n = os.fstat(f).st_size; c = ctypes.CDLL(None, use_errno=True)
c.mmap.restype = ctypes.c_void_p; c.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
c.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]
a = c.mmap(None, n, mmap.PROT_READ, mmap.MAP_SHARED, f, 0); v = ctypes.create_string_buffer((n + 4095) // 4096)
c.mincore(a, n, v); print(sum(b & 1 for b in v.raw) * 4096)
"""


# ── One measured dictation ──────────────────────────────────────────────
def clipboard():
    return L.me("timeout 4 wl-paste -n 2>/dev/null || timeout 4 xclip -o -selection clipboard 2>/dev/null", timeout=40)[1][:400]


def closes(seconds=25):
    """Seconds until no program records any more, or None when one still does after that long."""
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if not L.recording(): return round(time.monotonic() - t, 1)
        time.sleep(.5)
    return None


def rest(label):
    """Brings VOCO back to rest after a trial, and says so when it was not: the microphone must be closed."""
    if not L.recording(): return True
    time.sleep(6)
    if not L.recording(): return True
    L.check(f"{label}: the microphone closes", False, L.me("pactl list source-outputs | grep -E 'application.name|media.name'")[1])
    L.toggle(); time.sleep(4)
    if L.recording(): L.me("pkill -x voco"); time.sleep(3); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); start(); time.sleep(6)
    return False


def trial(label, ids=None, read=None, during=None, at=3.0, must=None, open_wait=12, settle=25, tail=1.0, quiet=False):
    """One dictation, measured. Presses the shortcut, waits for the microphone, speaks the clips (calling `during`
    `at` seconds into them), stops unless VOCO already ended, and reads what arrived and what VOCO said.
    Verdict: whole | cut short, told | cut short, SILENT | no start, told | no start, SILENT.
    Fails the job when words were lost in silence, the microphone stays open or VOCO is gone; with must="whole",
    also when the words did not all arrive. Returns the facts as a dict."""
    ids = ids or L.LONGER; read = read or L.terminal_text
    pid0 = L.voco_pid(); n0 = len(notes()); m0 = perf_mark(); before = read(); ref = L.reference(ids)
    r = {"label": label, "opened": None, "ended_itself": None, "got": "", "wer": 1.0, "closed": None}
    t0 = time.monotonic(); L.toggle()
    while time.monotonic() - t0 < open_wait:
        if L.recording(): r["opened"] = round(time.monotonic() - t0, 1); break
        time.sleep(.25)
    if r["opened"] is not None:
        timer = None
        if during: timer = threading.Timer(at, during); timer.start()
        time.sleep(.4); L.say(ids); time.sleep(tail)
        if timer: timer.join(180)
        r["ended_itself"] = not L.recording()
        if not r["ended_itself"]: L.toggle()
        t1 = time.monotonic(); after = L.settle(read, before, seconds=settle)
        r["got"] = after[len(before):] if after.startswith(before) else after
        r["closed"] = closes(25); r["idle_after_s"] = round(time.monotonic() - t1, 1)
    else:
        time.sleep(3)
        if L.recording(): r["opened"] = "late"; L.toggle(); r["closed"] = closes(25)
    time.sleep(1.2)
    r["wer"] = round(L.wer(ref, r["got"]), 2); r["said"] = said(n0); r["log"] = failures(m0)
    whole = r["wer"] <= .34 and "[2~" not in r["got"]
    pid1 = L.voco_pid(); r["alive"] = bool(pid1) and pid1 == pid0
    if not whole: r["clipboard"] = clipboard()
    told = "told" if r["said"] else "SILENT"
    r["verdict"] = "whole" if whole else f"no start, {told}" if r["opened"] is None else f"cut short, {told}"
    r["words"] = f"{len(L.words(r['got']))} of {len(L.words(ref))}"
    open_mic = r["opened"] is not None and r["closed"] is None
    bad = "SILENT" in r["verdict"] or open_mic or not r["alive"] or (must == "whole" and not whole)
    r["said"] = list(dict.fromkeys(r["said"]))   # GNOME hands each notification on, so the watcher sees it twice
    detail = json.dumps({k: r[k] for k in ("verdict", "words", "wer", "opened", "ended_itself", "closed", "idle_after_s", "alive", "said", "got", "clipboard", "log") if k in r}, ensure_ascii=False)
    L.check(f"{label}: {r['verdict']}{', the microphone stays open' if open_mic else ''}{'' if r['alive'] else ', VOCO is gone'}",
            False if bad else True if whole else None, detail)
    if bad and not quiet: L.q.shot(re.sub(r"[^a-z0-9]+", "-", label.lower())[:60])
    if not r["alive"]:
        L.log("VOCO said:\n" + voco_said(30)); start(); time.sleep(8)
    rest(label)
    return r


def facts():
    n = cpus()
    L.sh("nproc; free -m | head -3; df -h / /tmp /run/user/1000 /home 2>/dev/null; findmnt -no FSTYPE,SOURCE /; findmnt -no FSTYPE /tmp; cat /proc/sys/kernel/pid_max /proc/sys/kernel/threads-max; "
         "systemctl is-active systemd-oomd 2>/dev/null; swapon --show | head -3; uname -r; systemctl --version | head -1", quiet=False)
    pid = L.voco_pid(); unit = unit_of(pid)
    L.me(f"echo voco={pid} unit={unit}; cat /proc/{pid}/cgroup; systemctl --user show {shlex.quote(unit)} -p OOMPolicy -p TasksMax -p MemoryMax -p LimitNOFILE -p LimitNOFILESoft -p LimitNPROC -p CPUWeight -p Type 2>&1 | tr '\\n' ' '; echo; "
         f"cat /proc/{pid}/limits | grep -E 'open files|processes'; cat /proc/{pid}/oom_score /proc/{pid}/oom_score_adj | tr '\\n' ' '; echo; "
         "for c in /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice; do echo $c: $(cat $c/cgroup.controllers) / $(cat $c/cgroup.subtree_control); done; "
         "cat /sys/fs/cgroup/cgroup.subtree_control; ulimit -n; ulimit -u; echo; "
         # What each desktop's way of starting an app does when the kernel's memory killer takes one of its processes:
         # GNOME's own scopes and systemd's units for start-up entries (KDE) follow the first two, a session's scope (Xfce, Sway) the last.
         "systemctl --user show -p DefaultOOMPolicy; systemctl --user show 'app-voco\\x2dlogin@autostart.service' -p Id -p LoadState -p OOMPolicy -p FragmentPath | tr '\\n' ' '; echo; "
         "systemctl show 'session-*.scope' -p Id -p OOMPolicy | tr '\\n' ' '", quiet=False)
    L.note("this computer", f"{n} processors; VOCO runs in {unit}; processes: {L.procs()}")
    return n


def run(P):
    facts(); watch(); n0 = len(notes())
    L.me("gdbus call --session --dest org.freedesktop.Notifications --object-path /org/freedesktop/Notifications --method org.freedesktop.Notifications.Notify lab 0 '' 'lab probe' 'the watcher works' '[]' '{}' 2000", quiet=False)
    time.sleep(1.5); got = notes()[n0:]
    L.check("the lab sees the session's notifications", any(t == "lab probe" for _, t, _ in got), f"{got} | {L.me('tail -c 300 /dev/shm/lab-notes.err')[1]}")
    L.note("the worker's last start", worker_log())
    L.note("the disk QEMU gives this computer", json.dumps({k: disk().get(k) for k in ("device", "qdev")}))
    L.note("how much of the model is in the file cache (MB)", cached_mb())
