"""Starting VOCO again and again: 20 quits and starts, most of them warm, some after the page cache was dropped (as
after a restart of the computer), some after a kill. For each: the time from launch to ready (the window's shortcut
handler answers and the speech model is warm), by VOCO's own timing log; what each process read from disk; and what a
quit leaves behind: processes, sockets, folders, zombies. At the end one start is traced to list the files it opens.

Params: restarts (20), cold_every (4), kill_every (5), trace (true), quick ({"gaps": [...], "each": 4}: a start this
soon after a quit)."""
import json, shlex, statistics, time
import vmlib as L
import scenarios.endurance_lib as E

STARTER = r'''
import json, os, subprocess, sys, time
A = json.loads(sys.argv[1]); perf = A["perf"]
def size():
    try: return os.path.getsize(perf)
    except OSError: return 0
off = size(); t0 = time.time()
subprocess.run(A["cmd"], shell=True, capture_output=True)
got = {"cmd_s": time.time() - t0}; run = None
while time.time() - t0 < A.get("wait", 90):
    if size() < off: off = 0
    try:
        with open(perf, "rb") as f: f.seek(off); data = f.read()
    except OSError: data = b""
    cut = data.rfind(b"\n") + 1; off += cut
    for l in data[:cut].splitlines():
        try: r = json.loads(l)
        except ValueError: continue
        e = r.get("event")
        if e == "run_metadata": run = r.get("run_id"); got.update(run=run, recorder=r.get("started_unix_us", 0) / 1e6 - t0)
        elif run is None or r.get("run_id") != run: continue
        elif e == "lifecycle" and r.get("name") in ("app_start", "frontend_app_mounted", "frontend_init_complete", "frontend_hotkey_handler_ready"): got.setdefault(r["name"], r.get("t_us", 0) / 1e6)
        elif e == "speech_exchange" and r.get("op") == "warmup": got.update(warmup_done=r.get("t_us", 0) / 1e6, warmup_s=r.get("ipc_total_us", 0) / 1e6, warmup_outcome=r.get("outcome"))
    if "warmup_done" in got and "frontend_hotkey_handler_ready" in got: break
    time.sleep(0.1)
got["waited"] = time.time() - t0
if run:
    try:
        pid = run.rsplit("-", 1)[1]; ticks = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[19])
        got["exec"] = time.time() - float(open("/proc/uptime").read().split()[0]) + ticks / os.sysconf("SC_CLK_TCK") - t0; got["pid"] = int(pid)
    except (OSError, ValueError, IndexError): pass
    for k in ("app_start", "frontend_app_mounted", "frontend_init_complete", "frontend_hotkey_handler_ready", "warmup_done"):
        if k in got: got[k] = got["recorder"] + got[k]
    if "warmup_done" in got and "frontend_hotkey_handler_ready" in got: got["ready"] = max(got["warmup_done"], got["frontend_hotkey_handler_ready"])
print(json.dumps({k: round(v, 3) if isinstance(v, float) else v for k, v in got.items()}))
'''

OPENS = r'''
import collections, os, re
ok, missing, execs, tried = {}, collections.Counter(), collections.Counter(), 0
for l in open("/tmp/endurance-open.txt", errors="replace"):
    m = re.search(r'openat\([^,]+, "([^"]+)", ([A-Z_|]+).*\)\s+= (-?\d+)', l)
    if m:
        tried += 1; path, flags, ret = m[1], m[2], int(m[3])
        if ret < 0: missing[os.path.dirname(path)[:70]] += 1
        elif "O_DIRECTORY" not in flags and os.path.isfile(path) and not path.startswith(("/proc/", "/sys/", "/dev/", "/run/")): ok[path] = os.path.getsize(path)
    m = re.search(r'execve\("([^"]+)".*= 0', l)
    if m: execs[m[1]] += 1
def kind(p):
    for k in ("/usr/lib/voco", "/snap/voco", "/home/"):
        if p.startswith(k): return k
    if ".so" in os.path.basename(p): return "shared libraries"
    for k in ("/usr/share/fonts", "/usr/share/icons", "/usr/share", "/usr/lib", "/etc", "/var"):
        if p.startswith(k): return k
    return "other"
groups = collections.defaultdict(lambda: [0, 0])
for p, s in ok.items(): g = groups[kind(p)]; g[0] += 1; g[1] += s
print(f"opens tried {tried}, files opened {len(ok)} holding {sum(ok.values()) / 1e6:.0f} MB, opens that failed {sum(missing.values())}")
for k, (n, s) in sorted(groups.items(), key=lambda x: -x[1][1]): print(f"  {k}: {n} files, {s / 1e6:.1f} MB")
print("largest:", "; ".join(f"{p} {s / 1e6:.1f} MB" for p, s in sorted(ok.items(), key=lambda x: -x[1])[:12]))
print("failed opens by folder:", "; ".join(f"{d} x{n}" for d, n in missing.most_common(10)))
print("programs started:", "; ".join(f"{p} x{n}" for p, n in execs.most_common(20)))
'''


def children():
    s = E.sample("startup", light=True, keep=False)
    return ({n: p for n, p in s["procs"].items() if n.split("#")[0] in ("voco", "webkit-web", "webkit-net", "worker")} if s else {}), s


def quick(gaps, each):
    """Quit, and a start `gap` seconds later, as a person who picks Quit and clicks the launcher again: the new VOCO
    must not hand itself to the one that is leaving."""
    rows = []
    for gap in gaps:
        for i in range(each):
            unit = f"lab-voco-q{len(rows)}"; old = L.voco_pid()
            what = "/home/tester/start-voco-endurance" if L.DE in ("sway", "hyprland") else f"-E VOCO_PERFORMANCE_LOG=1 -- {'snap run voco' if L.SNAP else 'voco'}"
            L.me(f"pkill -x voco; sleep {gap}; systemd-run --user --collect -q --unit={unit} {what}"); time.sleep(7)
            pid = L.voco_pid(); row = dict(gap=gap, started=bool(pid) and pid != old and bool(L.ready(60)))
            if not row["started"]:
                row["said"] = (L.me(f"journalctl --user -u {unit} --no-pager -o cat | tail -4")[1] or L.voco_log(4))[-300:]; L.log("QUICK miss", json.dumps(row))
                L.me("pkill -x voco"); L.wait("VOCO to quit", lambda: not L.voco_pid(), 15); L.me(f"systemd-run --user --collect -q --unit={unit}b {what}"); L.ready(60)
            rows.append(row); time.sleep(4)
    L.me("pkill -x voco"); L.wait("VOCO to quit", lambda: not L.voco_pid(), 15); time.sleep(1); E.start(); L.ready(90); time.sleep(4)
    by = {g: (sum(1 for r in rows if r["gap"] == g and r["started"]), sum(1 for r in rows if r["gap"] == g)) for g in gaps}
    print("QUICK " + json.dumps(rows), flush=True)
    L.check("startup: VOCO started again when launched right after a quit", all(a == b for a, b in by.values()),
            "; ".join(f"{g} s after the quit: {a} of {b} started" for g, (a, b) in by.items()) + "; " + str(next((r.get("said") for r in rows if not r["started"]), ""))[:300])


def run(P):
    n, cold_every, kill_every = P.get("restarts", 20), P.get("cold_every", 4), P.get("kill_every", 5)
    E.begin(); L.close_targets(); L.me("cat > ~/endurance_start.py", stdin=STARTER)
    perf = f"{E.STATE}/performance/performance.jsonl"; rows, left_behind = [], []
    if not L.voco_pid(): E.start(); L.ready(90); time.sleep(5)
    for i in range(n):
        cold, kill = i % cold_every == cold_every - 1, i % kill_every == kill_every - 1
        mine, before = children(); pids = ",".join(str(p["pid"]) for p in mine.values())
        t = time.monotonic(); L.me("pkill -9 -x voco" if kill else "pkill -x voco")
        gone = L.wait("VOCO to quit", lambda: not L.voco_pid(), 15, .2); quit_s = time.monotonic() - t
        if not gone: L.me("pkill -9 -x voco"); time.sleep(1)
        time.sleep(2.5)
        still = L.sh(f"ps -o pid=,stat=,comm= -p {pids}")[1].strip() if pids else ""
        after = E.sample("startup after quit", light=True, keep=False)
        left = dict(i=i, kill=kill, quit_s=round(quit_s, 2), still=still.replace("\n", "; "), run=after["run"]["ours"] if after else None, zombies=after["zombies"] if after else None, helpers=after["helpers"]["n"] if after else None, rec=after["pulse"]["rec"] if after else None)
        left_behind.append(left)
        if cold: L.sh("sync; echo 3 > /proc/sys/vm/drop_caches"); time.sleep(1)
        a = json.dumps({"cmd": E.start_command(None, True), "perf": perf, "wait": 120})
        rc, out = L.me(f"python3 ~/endurance_start.py {shlex.quote(a)}", timeout=200)
        try: r = json.loads(out.splitlines()[-1])
        except (ValueError, IndexError): r = {"error": out[-300:]}
        time.sleep(2); now, s = children()
        r.update(i=i, cold=cold, after_kill=kill, read_mb={k: round(p["read_bytes"] / 1e6, 1) for k, p in now.items()}, rchar_mb={k: round(p["rchar"] / 1e6, 1) for k, p in now.items()},
                 pss_mb={k: p["pss"] // 1024 for k, p in now.items()}, run_files=s["run"]["n"] if s else None, tmp_files=s["tmp"]["n"] if s else None)
        rows.append(r); print("START " + json.dumps(r), flush=True); L.log("left behind:", json.dumps(left))
        if "ready" not in r: L.q.shot(f"startup-{i}"); L.log("VOCO said:\n" + L.voco_log(15))
        time.sleep(3)
    ok = [r for r in rows if "ready" in r]
    L.check(f"startup: VOCO became ready every time ({len(ok)} of {len(rows)})", len(ok) == len(rows), json.dumps([r for r in rows if "ready" not in r])[:900])
    for label, pick in (("warm", lambda r: not r["cold"]), ("cold, the page cache dropped", lambda r: r["cold"])):
        v = sorted(r["ready"] for r in ok if pick(r))
        if not v: continue
        parts = {k: round(statistics.median(r[k] for r in ok if pick(r) and k in r), 2) for k in ("cmd_s", "exec", "recorder", "frontend_app_mounted", "frontend_hotkey_handler_ready", "warmup_s", "warmup_done")}
        L.note(f"startup, {label}: launch to ready", f"n={len(v)} median {statistics.median(v):.2f} s, fastest {v[0]:.2f}, slowest {v[-1]:.2f}; medians of its parts, seconds after launch: {json.dumps(parts)}")
        reads = {k: round(statistics.median(r["read_mb"].get(k, 0) for r in ok if pick(r)), 1) for k in ("voco", "worker", "webkit-web", "webkit-net")}
        L.note(f"startup, {label}: read from disk, MB (and through read calls)", f"{json.dumps(reads)} ({json.dumps({k: round(statistics.median(r['rchar_mb'].get(k, 0) for r in ok if pick(r)), 1) for k in reads})})")
    warm = [r["ready"] for r in ok if not r["cold"]]
    if len(warm) >= 6:
        k = len(warm) // 3
        L.check("startup: a warm start is as fast the last times as the first", statistics.median(warm[-k:]) <= statistics.median(warm[:k]) * 1.5 + .5, f"first third {statistics.median(warm[:k]):.2f} s, last third {statistics.median(warm[-k:]):.2f} s")
    stuck = [x for x in left_behind if x["still"]]
    L.check("startup: a quit leaves none of VOCO's processes", not stuck, json.dumps(stuck)[:900])
    L.check("startup: no zombie after a quit", not any(x["zombies"] for x in left_behind), json.dumps([x for x in left_behind if x["zombies"]])[:600])
    L.check("startup: no microphone stream after a quit", not any(x["rec"] for x in left_behind), json.dumps([x["i"] for x in left_behind if x["rec"]]))
    clean = [x for x in left_behind if not x["kill"]]
    L.note("startup: files a clean quit leaves in XDG_RUNTIME_DIR", json.dumps(sorted({f for x in clean for f in (x["run"] or [])}))[:800])
    L.note("startup: files a kill leaves in XDG_RUNTIME_DIR", json.dumps(sorted({f for x in left_behind if x["kill"] for f in (x["run"] or [])}))[:800])
    L.note("startup: quit takes", f"median {statistics.median(x['quit_s'] for x in clean):.2f} s, slowest {max(x['quit_s'] for x in clean):.2f} s" if clean else "-")
    L.note("startup: clipboard helpers left after each quit", str([x["helpers"] for x in left_behind]))
    first, last = rows[0], rows[-1]
    L.check("startup: files in XDG_RUNTIME_DIR and /tmp don't pile up over the restarts", (last["run_files"] or 0) - (first["run_files"] or 0) < 6 and (last["tmp_files"] or 0) - (first["tmp_files"] or 0) < 6,
            f"XDG_RUNTIME_DIR {first['run_files']} -> {last['run_files']}, /tmp {first['tmp_files']} -> {last['tmp_files']}")
    s = E.sample("startup end")
    if s and s["worker"].get("notes"): L.note("startup: the speech worker's own account of its starts", json.dumps(s["worker"]["notes"][-6:]))
    q = P.get("quick", {"gaps": [0, .05, .15, .4, 1.0], "each": 4})
    if q and rows: quick(q["gaps"], q["each"])
    if P.get("trace", True) and not L.SNAP:
        L.me("pkill -x voco"); L.wait("VOCO to quit", lambda: not L.voco_pid(), 15); time.sleep(2); L.sh("rm -f /tmp/endurance-open.txt")
        L.me(E.start_command(None, True, wrap="strace -f -e trace=openat,execve -o /tmp/endurance-open.txt")); ok_ = L.ready(150); time.sleep(8)
        L.sh("cat > /root/endurance_opens.py", stdin=OPENS); rc, out = L.sh("python3 /root/endurance_opens.py", timeout=120, keep=20000)
        L.group("files VOCO opens as it starts"); print(out, flush=True); L.end()
        L.note("startup: files opened by one traced start", out.splitlines()[0][:400] if out else f"no trace (ready={ok_})")
        E.restart(None, True)
