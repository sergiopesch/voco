"""Shared by the endurance scenarios: one sample of everything VOCO costs the computer (each process's memory, files,
threads, CPU time and context switches, gnome-shell, the sound server, the journal, VOCO's folders, /tmp, zombies and
its own timing logs), a dictation that checks its own state, and slopes. As a scenario it takes one sample and logs it."""
import json, math, shlex, statistics, time
import vmlib as L

HOME = "/home/tester"
STATE = L.STATE_DIR.replace("~", HOME)
CONFIG = L.CONFIG_DIR.replace("~", HOME)
SERIES, DICTATIONS, STATE_OF = [], [], {"perf": 0, "worker": 0, "t0": None, "env": {}}
ALL = list(L.CLIPS)                       # every clip, 71 s of speech
HEAP = {"GLIBC_TUNABLES": "glibc.malloc.check=3", "LD_PRELOAD": "libc_malloc_debug.so.0", "MALLOC_PERTURB_": "165"}

# Runs in the computer as root: prints one JSON object. Arguments: one JSON object {state, config, perf, worker, light}.
SAMPLER = r'''
import glob, json, os, pwd, re, subprocess, sys, time
A = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
U = pwd.getpwnam("tester"); UID, HOME = U.pw_uid, U.pw_dir
RUN = f"/run/user/{UID}"
def rd(p):
    try: return open(p, errors="replace").read()
    except OSError: return ""
def cmd(c, user=False, timeout=25):
    if user: c = ["runuser", "-u", "tester", "--", "env", f"XDG_RUNTIME_DIR={RUN}", f"DBUS_SESSION_BUS_ADDRESS=unix:path={RUN}/bus"] + c
    try: return subprocess.run(c, capture_output=True, text=True, timeout=timeout, errors="replace").stdout
    except (OSError, subprocess.SubprocessError): return ""
P = {}
for p in filter(str.isdigit, os.listdir("/proc")):
    try:
        st = rd(f"/proc/{p}/stat").rsplit(")", 1)[1].split()
        P[int(p)] = dict(comm=rd(f"/proc/{p}/comm").strip(), cmd=rd(f"/proc/{p}/cmdline").replace("\0", " ").strip(), ppid=int(st[1]), st=st[0],
                         ticks=int(st[11]) + int(st[12]), threads=int(st[17]), start=int(st[19]), uid=os.stat(f"/proc/{p}").st_uid)
    except (OSError, IndexError, ValueError): pass
def under_voco(p):
    for _ in range(8):
        p = P.get(p, {}).get("ppid", 0)
        if not p: return False
        if P.get(p, {}).get("comm") == "voco": return True
    return False
def name(p, i):
    c, m = i["comm"], i["cmd"]
    if i["uid"] != UID and c not in ("pipewire", "wireplumber", "pipewire-pulse"): return None
    if c == "voco": return None if re.search(r" --(toggle|check|setup|version|help)", m) else "voco"
    if "stream_worker" in m: return "worker"
    if "voco_ibus_engine" in m or "voco-ibus-engine" in m: return "ibus-engine"
    if "voco_gnome_panel" in m: return "panel-helper"
    if c.startswith("WebKit") and under_voco(p): return "webkit-net" if "Network" in c else "webkit-web"
    if c in ("gnome-shell", "ibus-daemon", "pipewire", "wireplumber", "pipewire-pulse", "Xwayland", "kwin_wayland", "plasmashell", "sway", "Hyprland", "xfwm4", "cinnamon", "Xorg"): return c
    if c.startswith("xdg-desktop-por"): return c
    return None
def one(p, i, detail):
    r = dict(pid=p, start=i["start"], ticks=i["ticks"], threads=i["threads"])
    m = {}
    for l in rd(f"/proc/{p}/smaps_rollup").splitlines()[1:]:
        k, _, v = l.partition(":")
        try: m[k] = int(v.split()[0])
        except (ValueError, IndexError): pass
    r.update(pss=m.get("Pss", 0), rss=m.get("Rss", 0), anon=m.get("Anonymous", 0), swap=m.get("Swap", 0), priv=m.get("Private_Dirty", 0) + m.get("Private_Clean", 0))
    try: fds = os.listdir(f"/proc/{p}/fd")
    except OSError: fds = []
    r["fds"] = len(fds)
    vol = inv = 0; names = {}
    try: tasks = os.listdir(f"/proc/{p}/task")
    except OSError: tasks = []
    for t in tasks:
        s = rd(f"/proc/{p}/task/{t}/status")
        a, b = re.search(r"^voluntary_ctxt_switches:\s+(\d+)", s, re.M), re.search(r"nonvoluntary_ctxt_switches:\s+(\d+)", s)
        v, n = (int(a[1]) if a else 0), (int(b[1]) if b else 0); vol += v; inv += n
        if detail:
            c = rd(f"/proc/{p}/task/{t}/comm").strip(); e = names.setdefault(c, [0, 0, 0])
            ts = rd(f"/proc/{p}/task/{t}/stat").rsplit(")", 1)
            tk = sum(map(int, ts[1].split()[11:13])) if len(ts) == 2 else 0
            e[0] += 1; e[1] += v + n; e[2] += tk
    r.update(vol=vol, inv=inv)
    io = dict(l.split(": ") for l in rd(f"/proc/{p}/io").splitlines() if ": " in l)
    r.update(rchar=int(io.get("rchar", 0)), read_bytes=int(io.get("read_bytes", 0)), wchar=int(io.get("wchar", 0)), write_bytes=int(io.get("write_bytes", 0)))
    if detail:
        kinds = {}
        for f in fds:
            try: t = os.readlink(f"/proc/{p}/fd/{f}")
            except OSError: continue
            k = t.split(":")[0] if t.startswith(("socket:", "pipe:", "anon_inode:")) else "/dev" if t.startswith("/dev/") else "/memfd" if t.startswith("/memfd") else "deleted" if t.endswith("(deleted)") else "file"
            if t.startswith("anon_inode:"): k = t
            kinds[k] = kinds.get(k, 0) + 1
        r.update(fdkinds=kinds, tnames=names)
    return r
out = dict(t=time.time(), mono=time.monotonic(), procs={}, helpers=dict(n=0, pss=0, names={}))
for p, i in sorted(P.items()):
    if i["comm"] in ("xclip", "wl-copy") and i["uid"] == UID:
        out["helpers"]["n"] += 1; out["helpers"]["names"][i["comm"]] = out["helpers"]["names"].get(i["comm"], 0) + 1
        for l in rd(f"/proc/{p}/smaps_rollup").splitlines():
            if l.startswith("Pss:"): out["helpers"]["pss"] += int(l.split()[1])
        continue
    n = name(p, i)
    if not n: continue
    r = one(p, i, n in ("voco", "webkit-web", "worker") and not A.get("light"))
    if n in out["procs"]: n = f"{n}#{p}"
    out["procs"][n] = r
out["zombies"] = [[p, i["ppid"], i["comm"], P.get(i["ppid"], {}).get("comm", "?")] for p, i in P.items() if i["st"] == "Z"]
out["nprocs"] = len(P)
# The sound server, as the person's own programs see it.
cl = [l.split("\t") for l in cmd(["pactl", "list", "short", "clients"], True).splitlines()]
out["pulse"] = dict(clients=len(cl), voco=sum(1 for c in cl if len(c) > 2 and c[2] in ("voco", "WebKitWebProcess", "python3", "python3.12")),
    rec=len(cmd(["pactl", "list", "short", "source-outputs"], True).splitlines()), play=len(cmd(["pactl", "list", "short", "sink-inputs"], True).splitlines()),
    sources=[l.split("\t")[-1] for l in cmd(["pactl", "list", "short", "sources"], True).splitlines()], sinks=[l.split("\t")[-1] for l in cmd(["pactl", "list", "short", "sinks"], True).splitlines()],
    who=sorted(set(c[2] for c in cl if len(c) > 2)))
if not A.get("light"):
    try:
        d = json.loads(cmd(["pw-dump"], True) or "[]"); kinds = {}
        for o in d: k = o.get("type", "?").split(":")[-1]; kinds[k] = kinds.get(k, 0) + 1
        out["pw"] = dict(n=len(d), kinds=kinds)
    except ValueError: out["pw"] = None
out["alsa"] = {f.split("/proc/asound/")[1].replace("/status", ""): (rd(f).split("\n")[0].replace("state: ", "") or "?") for f in sorted(glob.glob("/proc/asound/card*/pcm*/sub*/status"))}
out["vkbd"] = rd("/proc/bus/input/devices").count("VOCO virtual keyboard")
# Logs.
def journal(*match):
    o = cmd(["journalctl", "-b", "-o", "cat", "--no-pager", f"_UID={UID}", *match], timeout=40); return [len(o.encode()), o.count("\n")]
if not A.get("light"):
    vp = next((p for p, i in P.items() if i["comm"] == "voco" and i["uid"] == UID and "--" not in i["cmd"]), None)
    unit = (re.findall(r"/([^/\n]+\.(?:service|scope))\s*$", rd(f"/proc/{vp}/cgroup")) or [""])[0] if vp else ""
    out["unit"] = unit
    out["journal"] = dict(voco=journal("_COMM=voco"), unit=journal(f"_SYSTEMD_USER_UNIT={unit}") if unit else [0, 0], webkit=journal("_COMM=WebKitWebProces"), worker=journal("_COMM=python3"),
        shell_voco=cmd(["bash", "-c", f"journalctl -b -o cat --no-pager _UID={UID} _COMM=gnome-shell | grep -ci voco"], timeout=40).strip(),
        disk=(re.findall(r"take up ([0-9.]+[BKMG])", cmd(["journalctl", "--disk-usage"])) or ["?"])[0])
try: out["vocolog"] = os.path.getsize(f"{HOME}/voco.log")
except OSError: out["vocolog"] = None
# Folders.
def tree(root):
    b = n = 0
    for d, _, fs in os.walk(root):
        for f in fs:
            try: b += os.lstat(os.path.join(d, f)).st_size; n += 1
            except OSError: pass
    return [b, n]
roots = [A.get("state", f"{HOME}/.local/state/voco"), A.get("config", f"{HOME}/.config/voco")]
roots += sorted(set(glob.glob(f"{HOME}/.cache/*oco*") + glob.glob(f"{HOME}/.local/share/*oco*") + glob.glob(f"{HOME}/snap/voco/current/.cache") + glob.glob(f"{HOME}/snap/voco/common")))
out["dirs"] = {r.replace(HOME, "~"): tree(r) for r in roots if os.path.exists(r)}
st = A.get("state", f"{HOME}/.local/state/voco"); files = {}
for d, _, fs in os.walk(st):
    for f in fs:
        try: files[os.path.join(d, f)[len(st) + 1:]] = os.lstat(os.path.join(d, f)).st_size
        except OSError: pass
out["statefiles"] = dict(sorted(files.items())[:60])
def entries(root, depth, mine=True):
    got = []
    for d, ds, fs in os.walk(root):
        if d[len(root):].count("/") >= depth: ds[:] = []
        for f in ds + fs:
            p = os.path.join(d, f)
            try:
                if not mine or os.lstat(p).st_uid == UID: got.append(p)
            except OSError: pass
    return got
WORDS = re.compile(r"voco|tray|webkit|tauri|xclip|gst|\.org\.chromium|pulse-", re.I)
tmp = entries("/tmp", 2); run = entries(RUN, 2, False); shm = entries("/dev/shm", 1)
out["tmp"] = dict(n=len(tmp), ours=sorted(p for p in tmp if WORDS.search(p))[:40])
out["run"] = dict(n=len(run), ours=sorted(p[len(RUN) + 1:] for p in run if re.search(r"voco|voice|tray", p, re.I) and "/tray-" not in p.rsplit("/", 1)[0])[:40])
out["shm"] = len(shm)
mi = dict(l.split(":") for l in rd("/proc/meminfo").splitlines() if ":" in l)
out["mem"] = {k: int(mi[k].split()[0]) // 1024 for k in ("MemAvailable", "MemFree", "Cached", "Shmem", "Slab", "SwapFree") if k in mi}
out["load"] = rd("/proc/loadavg").split()[:3]
# VOCO's own timing logs, from where the last sample stopped.
WANT = {"dictation_stop_to_final_transcript": "final", "dictation_desktop_first_phrase_dispatched": "first", "dictation_stop_to_idle": "idle", "dictation_recording_duration": "dur",
    "dictation_interrupted": "interrupted", "dictation_desktop_remainder_copied": "copied", "dictation_desktop_remainder_kept": "kept", "dictation_desktop_stream_failed": "stream_failed",
    "dictation_desktop_paste_unavailable": "paste_unavailable", "dictation_recording_limit_reached": "limit", "dictation_capture_health_interrupted": "capture_interrupted",
    "dictation_capture_input_gap": "gap", "dictation_desktop_stop_space_failed": "space_failed", "dictation_desktop_paste_deferred": "deferred"}
def tail(path, offset):
    try: size = os.path.getsize(path)
    except OSError: return [], offset, False
    rotated = size < offset
    if rotated: offset = 0
    with open(path, "rb") as f:
        f.seek(offset); data = f.read(24 * 1024 * 1024)
    cut = data.rfind(b"\n") + 1
    rows = []
    for l in data[:cut].splitlines():
        try: rows.append(json.loads(l))
        except ValueError: pass
    return rows, offset + cut, rotated
perf = {"sessions": {}, "counts": {}, "starts": [], "dropped": 0}
rows, perf["offset"], perf["rotated"] = tail(f"{st}/performance/performance.jsonl", A.get("perf", 0))
for r in rows:
    e = r.get("event"); perf["dropped"] = max(perf["dropped"], r.get("dropped_events") or 0)
    if e == "run_metadata": perf["starts"].append(dict(run=r.get("run_id"), unix_us=r.get("started_unix_us"), version=r.get("version"), exe=(r.get("executable_sha256") or "")[:12]))
    elif e == "lifecycle":
        n = r.get("name", ""); perf["counts"][n] = perf["counts"].get(n, 0) + 1
        k = f'{r.get("run_id", "")[-6:]}/{r.get("dictation_session_id")}'
        if n in WANT: perf["sessions"].setdefault(k, {})[WANT[n]] = r.get("duration_ms", True)
        if n in ("recording_state_requested", "recording_state_active", "dictation_recording_stopped"): perf["sessions"].setdefault(k, {})[n.rsplit("_", 1)[1] + "_us"] = r.get("t_us")
        if n in ("app_start", "frontend_init_complete", "frontend_hotkey_handler_ready", "frontend_app_mounted"): perf.setdefault("boot", {}).setdefault(r.get("run_id"), {})[n] = r.get("t_us")
    elif e == "speech_exchange":
        k = f'exchange_{r.get("op")}_{r.get("outcome")}'; perf["counts"][k] = perf["counts"].get(k, 0) + 1
        if r.get("op") == "warmup": perf.setdefault("boot", {}).setdefault(r.get("run_id"), {})["warmup"] = [r.get("t_us"), r.get("ipc_total_us")]
        if r.get("op") == "push" and r.get("outcome") == "ok": perf["slow_push_us"] = max(perf.get("slow_push_us", 0), r.get("ipc_total_us") or 0)
    elif e == "speech_quality":
        k = f'quality_{r.get("stage")}_{r.get("outcome")}'; perf["counts"][k] = perf["counts"].get(k, 0) + 1
    elif e not in ("resource_sample",):
        perf["counts"][e] = perf["counts"].get(e, 0) + 1
    if e == "resource_sample" and r.get("available"): perf["rust"] = dict(cpu_us=r.get("cpu_us"), peak_rss_kib=r.get("peak_rss_kib"), vol=r.get("voluntary_context_switches"), inv=r.get("involuntary_context_switches"), t_us=r.get("t_us"))
out["perf"] = perf
wk = {"sessions": {}, "counts": {}}
rows, wk["offset"], wk["rotated"] = tail(f"{st}/stream-performance/worker.jsonl", A.get("worker", 0))
for r in rows:
    e = r.get("event"); wk["counts"][e] = wk["counts"].get(e, 0) + 1; wk["rss"] = r.get("rss_bytes", wk.get("rss")); wk["dropped"] = r.get("dropped_events")
    h = (r.get("stream_session_hash") or "")[:8]
    if e == "first_hypothesis": wk["sessions"].setdefault(h, {}).update(first_ms=round(r.get("elapsed_ms", 0)), first_audio_s=r.get("audio_s"), id=r.get("dictation_session_id"))
    elif e == "request_completed":
        s = wk["sessions"].setdefault(h, {"n": 0, "asr": 0.0, "max": 0.0}); s.setdefault("n", 0); s.setdefault("asr", 0.0); s.setdefault("max", 0.0)
        s["id"] = r.get("dictation_session_id")
        if r.get("op") == "push":
            s["n"] += 1; s["asr"] += r.get("total_ms") or 0; s["max"] = max(s["max"], r.get("total_ms") or 0); s["audio_s"] = r.get("audio_s")
            if r.get("first_nonzero_audio_s") is not None: s["onset_s"] = r.get("first_nonzero_audio_s")
            if r.get("queue_age_ms") is not None: s["age"] = max(s.get("age", 0), r["queue_age_ms"])
        elif r.get("op") == "finish": s["finish_ms"] = round(r.get("total_ms") or 0)
    elif e in ("request_failed", "worker_ready", "worker_startup_failed", "protocol_rejected"):
        wk.setdefault("notes", []).append({k: r.get(k) for k in ("event", "op", "error_code", "load_ms", "warmup_ms", "cpu_threads", "pid") if r.get(k) is not None})
for s in wk["sessions"].values():
    for k in ("asr", "max"):
        if k in s: s[k] = round(s[k], 1)
out["worker"] = wk
print(json.dumps(out, separators=(",", ":")))
'''


def install():
    """Puts the sampler in the computer, once."""
    if not STATE_OF.get("installed"): L.sh("cat > /root/endurance_sample.py", stdin=SAMPLER); STATE_OF["installed"] = True
    if STATE_OF["t0"] is None: STATE_OF["t0"] = time.monotonic()


def begin():
    """Starts a scenario's own series: empties what an earlier scenario kept and skips the logs written so far."""
    SERIES.clear(); DICTATIONS.clear(); STATE_OF["t0"] = time.monotonic(); install()
    sample("begin", light=True, keep=False)


def sample(tag, light=False, keep=True, **more):
    """One sample of the computer at this moment, logged as a SAMPLE line and kept in SERIES. None if it couldn't be read."""
    install()
    a = json.dumps({"state": STATE, "config": CONFIG, "perf": STATE_OF["perf"], "worker": STATE_OF["worker"], "light": light})
    rc, out = L.sh(f"python3 /root/endurance_sample.py {shlex.quote(a)}", timeout=120, keep=200000)
    line = next((l for l in reversed(out.splitlines()) if l.startswith("{")), None)
    if not line: L.log("no sample:", out[-600:]); return None
    try: s = json.loads(line)
    except ValueError: L.log("unreadable sample:", line[-300:]); return None
    STATE_OF["perf"], STATE_OF["worker"] = s["perf"].get("offset", 0), s["worker"].get("offset", 0)
    s.update(tag=tag, h=(time.monotonic() - STATE_OF["t0"]) / 3600, **more)
    print("SAMPLE " + json.dumps(s, separators=(",", ":")), flush=True)
    if keep: SERIES.append(s)
    return s


def brief(s):
    """A sample in one line for the log's reader."""
    if not s: return "no sample"
    p = s["procs"]; f = lambda n: f"{n} {p[n]['pss'] // 1024}/{p[n]['anon'] // 1024} MB {p[n]['fds']} fd {p[n]['threads']} th" if n in p else f"{n} -"
    return "; ".join(f(n) for n in ("voco", "webkit-web", "worker", "gnome-shell")) + f"; helpers {s['helpers']['n']}; zombies {len(s['zombies'])}; pulse {s['pulse']['clients']} clients {s['pulse']['rec']} rec {s['pulse']['play']} play; tmp {s['tmp']['n']} run {s['run']['n']}"


def wait_recording(want, seconds=5.0):
    """Waits until a microphone stream exists (or none does). Returns how long it took, or None."""
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if L.recording() == want: return time.monotonic() - t
        time.sleep(.15)
    return None


def rest(label=""):
    """Brings VOCO to rest if it records, and says whether it had to."""
    if not L.recording(): return True
    time.sleep(3)
    if not L.recording(): return True
    L.log(f"{label}: a microphone stream is open at rest:", L.me("pactl list source-outputs | grep -E 'application.name|application.process.binary|media.name'")[1][:400])
    L.toggle(); wait_recording(False, 8); return False


def dictate(read, ids, tag="", lead=.5, tail=.6, settle=20, quiet=1.5):
    """One dictation that checks its own state: shortcut, wait for the microphone, speech, shortcut, wait for it to close,
    then the text. Returns a record: got, wer, opened (seconds or None), closed (seconds or None), seconds of speech."""
    before = read(); t0 = time.monotonic(); L.toggle(); opened = wait_recording(True, 6)
    r = dict(tag=tag, clips=len(ids), ref=L.reference(ids), opened=opened, closed=None, got="", wer=1.0, h=(time.monotonic() - (STATE_OF["t0"] or t0)) / 3600)
    if opened is None:
        # Nothing opened: leave the shortcut alone, or the next press would be the wrong way round.
        r["after"] = L.settle(read, before, 3, 1.0)[len(before):]; DICTATIONS.append(r); L.log("DICT", json.dumps(r)); return r
    time.sleep(lead); s0 = time.monotonic(); L.say(ids); r["spoke"] = round(time.monotonic() - s0, 1); time.sleep(tail)
    t1 = time.monotonic()
    if not L.recording():
        r["self_stopped"] = True; r["closed"] = 0.0          # VOCO ended it itself: a press now would start another
    else:
        L.toggle(); t1 = time.monotonic(); r["closed"] = wait_recording(False, 8)
        if r["closed"] is None:
            L.toggle(); r["second_stop"] = wait_recording(False, 8)
    after = L.settle(read, before, settle, quiet); r["settled"] = round(time.monotonic() - t1, 1)
    got = after[len(before):] if after.startswith(before) else after
    r.update(got=got, wer=round(L.wer(r["ref"], got), 3), stray="[2~" in got, opened=round(opened, 2), closed=None if r["closed"] is None else round(r["closed"], 2))
    DICTATIONS.append(r); L.log("DICT", json.dumps(r)); return r


def good(r): return r["opened"] is not None and r["closed"] is not None and r["wer"] <= .34 and not r.get("stray")


def prefix_wer(ref, got):
    """Word error rate of got against the best prefix of ref: for a dictation that was cut off before the speech ended."""
    r, h = L.words(ref), L.words(got)
    if not h: return 1.0, 0
    d = list(range(len(r) + 1))                     # d[j]: distance of h[:i] to r[:j]
    for i, a in enumerate(h, 1):
        p, d[0] = d[0], i
        for j, b in enumerate(r, 1): p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (a != b))
    j = min(range(len(r) + 1), key=lambda k: d[k])
    return d[j] / max(1, j), j


# ── Starting VOCO with a chosen environment ─────────────────────────────
def start_command(env=None, perf=True, wrap=""):
    """The shell command that starts VOCO as at login, with more environment: the heap checks, or the timing log off as
    a person has it. wrap: a program to run VOCO under, such as strace with its options."""
    e = {"VOCO_PERFORMANCE_LOG": "1" if perf else "0", **(env or {})}; STATE_OF["env"] = e
    if L.DE in ("sway", "hyprland"):
        exports = " ".join(f"{k}={shlex.quote(v)}" for k, v in e.items())
        L.me("cat > ~/start-voco-endurance; chmod +x ~/start-voco-endurance", stdin=f"#!/bin/bash\n{exports} RUST_LOG={L.LOGLEVEL} {wrap} voco >> ~/voco.log 2>&1\necho \"$(date +%T.%N) voco ended with $?\" >> ~/voco.log\n")
        return "systemctl --user reset-failed lab-voco-start 2>/dev/null; systemctl --user stop lab-voco-start 2>/dev/null; systemd-run --user --collect -q --unit=lab-voco-start -- /home/tester/start-voco-endurance"
    return ("systemctl --user reset-failed lab-voco 2>/dev/null; systemctl --user stop lab-voco 2>/dev/null; "
            f"systemd-run --user --collect -q --unit=lab-voco {' '.join('-E ' + shlex.quote(f'{k}={v}') for k, v in e.items())} -- {wrap} {'snap run voco' if L.SNAP else 'voco'}")


def start(env=None, perf=True): return L.me(start_command(env, perf))


def restart(env=None, perf=True, how="term", wait=90):
    """Quits VOCO (term: as Quit or a logout does; kill: as a crash does) and starts it again. Returns its process id when ready."""
    L.me("pkill -x voco" if how == "term" else "pkill -9 -x voco")
    gone = L.wait("VOCO to quit", lambda: not L.voco_pid(), 15)
    if not gone: L.me("pkill -9 -x voco"); time.sleep(1)
    time.sleep(1); start(env, perf); pid = L.ready(wait); time.sleep(5); return pid


def open_popover():
    """A click on VOCO's launcher while VOCO runs. gio exits at once, and without KillMode=process systemd would end the
    second voco before it has asked the first. Debian's Sway has no gio: a menu there runs voco itself."""
    if "gio" not in STATE_OF: STATE_OF["gio"] = L.me("command -v gio")[0] == 0; L.log("the launcher is clicked through", "gio launch" if STATE_OF["gio"] else "voco itself: gio isn't installed")
    L.me(f"systemd-run --user --collect -q -p KillMode=process -- {f'gio launch {L.ENTRY}' if STATE_OF['gio'] else 'voco'}")


def heap_env():
    """The heap checks' environment if this computer has glibc's checking allocator, else nothing."""
    rc, out = L.sh("ls /lib/x86_64-linux-gnu/libc_malloc_debug.so.0 /lib64/libc_malloc_debug.so.0 /usr/lib64/libc_malloc_debug.so.0 2>/dev/null | head -1")
    return dict(HEAP) if out.strip() else None


def environment_of(pid):
    """The variables VOCO really runs with, to prove a variant took effect."""
    return L.sh(f"tr '\\0' '\\n' < /proc/{pid}/environ | grep -E '^(GLIBC_TUNABLES|LD_PRELOAD|MALLOC_PERTURB_|VOCO_[A-Z_]+|RUST_LOG)=' | tr '\\n' ' '")[1]


# ── Slopes ──────────────────────────────────────────────────────────────
def theil_sen(xs, ys):
    """The median slope between every pair of points: a steady trend that one spike can't make or hide."""
    s = [(ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(len(xs)) for j in range(i + 1, len(xs)) if xs[j] > xs[i]]
    return statistics.median(s) if s else 0.0


def pearson(xs, ys):
    n = len(xs)
    if n < 3: return 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    sx, sy = math.sqrt(sum((x - mx) ** 2 for x in xs)), math.sqrt(sum((y - my) ** 2 for y in ys))
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy) if sx and sy else 0.0


def trend(points):
    """points: [(hours, value)]. Returns a dict: n, first and last (medians of the outer thirds), per hour, r."""
    points = [(x, y) for x, y in points if y is not None]
    if len(points) < 4: return dict(n=len(points), first=None, last=None, per_hour=0.0, r=0.0, span=0.0)
    xs, ys = [p[0] for p in points], [p[1] for p in points]; k = max(1, len(points) // 3)
    return dict(n=len(points), first=statistics.median(ys[:k]), last=statistics.median(ys[-k:]), per_hour=theil_sen(xs, ys), r=pearson(xs, ys), span=xs[-1] - xs[0])


def segments(series, name):
    """The samples of one process, split where its process id changes (a restart). Longest first."""
    segs, last = [], None
    for s in series:
        p = s["procs"].get(name)
        if not p: continue
        if p["pid"] != last: segs.append([]); last = p["pid"]
        segs[-1].append(s)
    return sorted(segs, key=len, reverse=True)


def metric(s, path):
    for k in path.split("."):
        if isinstance(s, dict): s = s.get(k)
        elif isinstance(s, list) and k.isdigit() and int(k) < len(s): s = s[int(k)]
        else: return None
    return s


LIMITS = {  # steady growth above this is called a leak: (per hour, least total growth), memory in MB
    "voco": (6, 6), "webkit-web": (12, 12), "webkit-net": (6, 6), "worker": (12, 12), "gnome-shell": (25, 20), "ibus-engine": (4, 4), "ibus-daemon": (4, 4),
    "pipewire": (4, 4), "wireplumber": (4, 4), "pipewire-pulse": (4, 4), "Xwayland": (10, 10),
}


def report(label, series=None, skip=2, rest_only=True):
    """Fits a slope to every series and judges it. series: samples (SERIES by default); the first `skip` samples of each
    process's life are warm-up and are left out. Logs one TREND line for each series."""
    series = [s for s in (series or SERIES) if not rest_only or s.get("rest", True)]
    if len(series) < 6: L.note(f"{label}: too few samples for a trend", len(series)); return {}
    found = {}
    names = sorted({n for s in series for n in s["procs"] if "#" not in n})
    for n in names:
        seg = segments(series, n)[0][skip:]
        for key, unit, scale in (("anon", "MB", 1 / 1024), ("pss", "MB", 1 / 1024), ("fds", "files", 1), ("threads", "threads", 1)):
            t = trend([(s["h"], s["procs"][n][key] * scale) for s in seg]); found[f"{n}.{key}"] = t
            if not t["n"] or t["first"] is None: continue
            grew = t["last"] - t["first"]
            line = f"{n} {key}: {t['first']:.1f} -> {t['last']:.1f} {unit} over {t['span'] * 60:.0f} min, {t['n']} samples, {t['per_hour']:+.2f} {unit}/h, r={t['r']:+.2f}"
            print("TREND " + label + " | " + line, flush=True)
            if key == "anon" and n in LIMITS:
                per, total = LIMITS[n]; leak = t["per_hour"] > per and grew > total and t["r"] > .6
                L.check(f"{label}: {n}'s memory stays level", not leak, line)
            if key in ("fds", "threads") and n in ("voco", "webkit-web", "webkit-net", "worker", "ibus-engine"):
                leak = grew >= 4 and t["per_hour"] >= 2 and t["r"] > .5
                L.check(f"{label}: {n}'s open {unit} stay level", not leak, line)
    for path, name, unit, scale, limit in (("pulse.clients", "the sound server's clients", "clients", 1, 3), ("pw.n", "PipeWire's objects", "objects", 1, 6), ("tmp.n", "the person's files in /tmp", "files", 1, 4),
            ("run.n", "files in XDG_RUNTIME_DIR", "files", 1, 6), ("shm", "files in /dev/shm", "files", 1, 4), ("helpers.n", "clipboard helper processes", "processes", 1, 3), ("nprocs", "processes in the computer", "processes", 1, 8),
            ("journal.voco.0", "VOCO's lines in the journal", "KB", 1 / 1024, None), ("journal.webkit.0", "WebKit's lines in the journal", "KB", 1 / 1024, None), ("journal.worker.0", "python3's lines in the journal", "KB", 1 / 1024, None),
            ("vocolog", "~/voco.log", "KB", 1 / 1024, None), ("mem.MemAvailable", "memory available in the computer", "MB", 1, None)):
        t = trend([(s["h"], (metric(s, path) or 0) * scale) for s in series[skip:] if metric(s, path) is not None]); found[path] = t
        if t["first"] is None: continue
        line = f"{name}: {t['first']:.1f} -> {t['last']:.1f} {unit} over {t['span'] * 60:.0f} min, {t['per_hour']:+.2f} {unit}/h, r={t['r']:+.2f}"
        print("TREND " + label + " | " + line, flush=True)
        if limit is not None: L.check(f"{label}: {name} stay level", not (t["last"] - t["first"] >= limit and t["per_hour"] > limit / 2 and t["r"] > .5), line)
    for root in sorted({r for s in series for r in s["dirs"]}):
        for i, unit, scale in ((0, "KB", 1 / 1024), (1, "files", 1)):
            t = trend([(s["h"], s["dirs"][root][i] * scale) for s in series[skip:] if root in s["dirs"]]); found[f"{root}.{unit}"] = t
            if t["first"] is None: continue
            line = f"{root}: {t['first']:.1f} -> {t['last']:.1f} {unit} over {t['span'] * 60:.0f} min, {t['per_hour']:+.2f} {unit}/h, r={t['r']:+.2f}"
            print("TREND " + label + " | " + line, flush=True)
            if unit == "files": L.check(f"{label}: the number of files in {root} stays level", not (t["last"] - t["first"] >= 4 and t["per_hour"] > 2 and t["r"] > .5), line)
    z = [s for s in series if s["zombies"]]
    L.check(f"{label}: no zombie processes", len(z) < 2, f"{len(z)} of {len(series)} samples had one: {[s['zombies'] for s in z][:6]}")
    open_mic = [s["tag"] for s in series if s["pulse"]["rec"]]
    L.check(f"{label}: no microphone stream at rest", not open_mic, f"{len(open_mic)} of {len(series)} samples: {open_mic[:8]}")
    kb = [s["vkbd"] for s in series]
    L.check(f"{label}: one VOCO keyboard at most", max(kb) <= 1, f"{min(kb)} to {max(kb)}")
    return found


def timings(label, series=None):
    """From VOCO's own logs: Stop to the final text, the first words, and the recognizer's share of real time, early against late."""
    rows = []
    for s in series or SERIES:
        w = {v.get("id"): v for v in s["worker"]["sessions"].values() if v.get("id") is not None}
        for k, v in s["perf"]["sessions"].items():
            sid = k.split("/")[1]; ws = w.get(int(sid)) if sid.isdigit() else None
            row = dict(h=s["h"], final=v.get("final"), first=v.get("first"), idle=v.get("idle"), dur=v.get("dur"))
            if ws:
                row.update(onset=ws.get("onset_s"), first_audio=ws.get("first_audio_s"), finish=ws.get("finish_ms"), worst_push=ws.get("max"), age=ws.get("age"),
                           rtf=(ws["asr"] / 1000 / ws["audio_s"]) if ws.get("audio_s") else None)
                if v.get("first") is not None and ws.get("onset_s") is not None: row["speech_to_first"] = v["first"] - ws["onset_s"] * 1000
            rows.append(row)
    out = {}
    for key, name, unit in (("final", "Stop to the final text", "ms"), ("speech_to_first", "speech to the first words typed", "ms"), ("first", "start to the first words typed", "ms"),
            ("idle", "Stop to idle", "ms"), ("rtf", "recognition time for each second of speech", "s"), ("worst_push", "slowest 100 ms packet", "ms"), ("finish", "the recognizer's finish", "ms"), ("age", "oldest packet in the queue", "ms")):
        v = [(r["h"], r[key]) for r in rows if isinstance(r.get(key), (int, float)) and not isinstance(r.get(key), bool)]
        if len(v) < 4: continue
        ys = sorted(y for _, y in v); k = max(1, len(v) // 3); a, b = statistics.median(y for _, y in v[:k]), statistics.median(y for _, y in v[-k:])
        out[key] = dict(n=len(v), p50=ys[len(ys) // 2], p95=ys[min(len(ys) - 1, math.ceil(.95 * len(ys)) - 1)], max=ys[-1], early=a, late=b)
        print(f"TIMING {label} | {name}: n={len(v)} p50={out[key]['p50']:.3g} p95={out[key]['p95']:.3g} max={out[key]['max']:.3g} {unit}; first third {a:.3g}, last third {b:.3g}", flush=True)
    return out


def run(P):
    s = sample("one"); L.note("one sample of the computer", brief(s))
    if s: L.log(json.dumps({k: s[k] for k in ("pulse", "alsa", "dirs", "statefiles", "tmp", "run", "journal", "mem") if k in s})[:3000])
