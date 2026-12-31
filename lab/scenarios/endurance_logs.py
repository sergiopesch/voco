"""VOCO's opt-in timing logs at their limits. docs/troubleshooting.md promises: at 8 MiB VOCO starts a new file, and
keeps one older performance file and up to three older worker files, readable by the person alone. The logs are
filled to just under the limit six times, each followed by a long dictation: the files must rotate, never exceed their
count or size, stay private, and dictation must go on. Then the state folder is deleted while VOCO runs, as a person
tidying up would: dictation must still work, and a restart must make the folder again.

Params: fills (6)."""
import json, time
import vmlib as L
import scenarios.endurance_lib as E

LIMIT = 8 * 1024 * 1024
FILL = r'''
import json, os, sys
path, target = sys.argv[1], int(sys.argv[2])
os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
size = os.fstat(fd).st_size; n = 0
line = lambda n: (json.dumps({"event": "resource_sample", "available": True, "cpu_us": n, "peak_rss_kib": 1, "schema": 1, "run_id": "0-0", "seq": n + 1, "t_us": n, "dropped_events": 0, "pad": "x" * 400}) + "\n").encode()
while size < target:
    b = line(n); n += 1
    if size + len(b) > target: break
    os.write(fd, b); size += len(b)
os.close(fd); print(size)
'''


def listing():
    rc, out = L.me(f"cd {L.STATE_DIR} 2>/dev/null && find . -type f -printf '%p %s %m\\n' | sort")
    files = {}
    for l in out.splitlines():
        a = l.rsplit(" ", 2)
        if len(a) == 3 and a[1].isdigit(): files[a[0][2:]] = (int(a[1]), a[2])
    return files


def run(P):
    fills = P.get("fills", 6); E.begin(); since = L.now()
    L.me("cat > ~/endurance_fill.py", stdin=FILL)
    if not L.open_terminal(): return
    perf, worker = f"{E.STATE}/performance/performance.jsonl", f"{E.STATE}/stream-performance/worker.jsonl"
    worst = dict(perf_files=0, worker_files=0, biggest=0, modes=set(), total=0); bad = []
    for i in range(fills):
        L.me("pkill -x voco"); L.wait("VOCO to quit", lambda: not L.voco_pid(), 15); time.sleep(1.5)
        for p, room in ((perf, 5000), (worker, 30000)): L.me(f"python3 ~/endurance_fill.py {p} {LIMIT - room}")
        E.start(None, True); L.ready(90); time.sleep(6)
        r = E.dictate(L.terminal_text, L.LONG, f"logs {i + 1}", settle=30); time.sleep(3)
        if not E.good(r): bad.append((i + 1, r["wer"], r["opened"], r["closed"]))
        f = listing(); L.log(f"after fill {i + 1}:", json.dumps(f))
        pf = [k for k in f if k.startswith("performance/")]; wf = [k for k in f if k.startswith("stream-performance/")]
        worst.update(perf_files=max(worst["perf_files"], len(pf)), worker_files=max(worst["worker_files"], len(wf)), biggest=max([worst["biggest"]] + [f[k][0] for k in pf + wf]), total=max(worst["total"], sum(v[0] for v in f.values())))
        worst["modes"] |= {f[k][1] for k in pf + wf}
        if i == 0:
            L.check("logs: a full performance log starts a new file and keeps the old one", "performance/performance.previous.jsonl" in f and f.get("performance/performance.jsonl", (LIMIT,))[0] < LIMIT // 2, json.dumps({k: f[k] for k in pf}))
            L.check("logs: a full worker log starts a new file and keeps the old one", "stream-performance/worker.jsonl.1" in f and f.get("stream-performance/worker.jsonl", (LIMIT,))[0] < LIMIT // 2, json.dumps({k: f[k] for k in wf}))
    f = listing()
    L.check(f"logs: after {fills} full logs, one older performance file and three older worker files at most", worst["perf_files"] <= 2 and worst["worker_files"] <= 4, f"at most {worst['perf_files']} performance and {worst['worker_files']} worker files; now {sorted(f)}")
    L.check("logs: no log file grows past 8 MiB", worst["biggest"] <= LIMIT + 4096, f"the largest was {worst['biggest']} bytes; the whole state folder at most {worst['total'] / 1048576:.1f} MiB")
    L.check("logs: every log file is the person's alone", worst["modes"] <= {"600"}, str(worst["modes"]))
    L.check(f"logs: dictation went on through every rotation ({fills - len(bad)} of {fills})", not bad, str(bad))
    rc, out = L.me("python3 ~/report-performance.py --json 2>&1 | head -c 1500", 60)
    L.note("logs: the report script on rotated logs", out[:700].replace("\n", " "))
    # The person deletes the state folder while VOCO runs.
    pid = L.voco_pid(); L.me(f"rm -rf {L.STATE_DIR}"); time.sleep(1)
    r = E.dictate(L.terminal_text, L.LONGER, "logs: folder deleted")
    L.check("logs: dictation works after the state folder was deleted under VOCO", E.good(r) and L.voco_pid() == pid, f"opened={r['opened']} closed={r['closed']} wer={r['wer']} got={r['got'][:80]!r}; VOCO said: {L.voco_log(6)[-500:]}")
    L.note("logs: what VOCO made again in the deleted folder while running", json.dumps(listing()))
    pid = E.restart(None, True); f = listing()
    r = E.dictate(L.terminal_text, L.SHORT, "logs: after a restart")
    L.check("logs: a restart makes the state folder again and dictation works", bool(pid) and E.good(r) and any(k.startswith("performance/") for k in listing()), f"{sorted(f)}; wer={r['wer']}")
    L.close_terminal()
    new = L.crashes(since); L.check("logs: nothing crashed", not new, "\n".join(new)[-500:])
