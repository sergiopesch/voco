"""The clipboard helpers VOCO leaves running (xclip, wl-copy). They hold the last words after VOCO has gone, by
design. But do they end when they are asked to? VOCO blocks SIGTERM for its own shutdown thread, and a program it
starts inherits that. Measured: which of VOCO's children block SIGTERM; whether a helper ends within 5 s of one;
how long systemd needs to stop the unit VOCO ran in, with and without a dictation; and how long the computer needs
to restart after each, with what systemd had to kill.

Params: parts (mask, unit, restart)."""
import json, re, time
import vmlib as L
from scenarios import delivery_common as C

MASKS = r"""
import json, os
out = []
for p in filter(str.isdigit, os.listdir('/proc')):
    try:
        s = dict(l.split(':\t', 1) for l in open(f'/proc/{p}/status').read().splitlines() if ':\t' in l)
        args = open(f'/proc/{p}/cmdline').read().replace(chr(0), ' ').strip()
        parent = open(f"/proc/{s['PPid']}/comm").read().strip() if s['PPid'] != '0' else ''
    except (OSError, KeyError, ValueError): continue
    if s['Name'] in ('voco', 'xclip', 'wl-copy') or 'stream_worker' in args or parent == 'voco':
        blocked = int(s['SigBlk'], 16)
        out.append({'pid': int(p), 'name': s['Name'], 'parent': parent, 'term': bool(blocked >> 14 & 1), 'int': bool(blocked >> 1 & 1), 'args': args[:90],
                    'cgroup': open(f'/proc/{p}/cgroup').read().strip().split('/')[-1]})
print(json.dumps(out))
"""
def children():
    out = L.py(MASKS)[1]
    try: return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): L.log("masks said", out[-300:]); return []
def helpers(): return [c for c in children() if c["name"] in ("xclip", "wl-copy")]


def one(target, n=8):
    words = C.many(n); got, facts = C.dictate(words, target, every=2)
    C.exact(f"a dictation of {n} words before the helpers are looked at", got, C.expected(words), facts, fail=False)


def masks(P):
    if not C.scripted_voco(): return
    t = C.RawTerm("x")
    if not C.opened(t): return
    try:
        one(t); found = children()
        L.log("VOCO's processes:\n" + "\n".join(f"  {c['pid']} {c['name']} parent={c['parent']} SIGTERM {'BLOCKED' if c['term'] else 'taken'} SIGINT {'BLOCKED' if c['int'] else 'taken'} in {c['cgroup']}: {c['args']}" for c in found))
        mine = [c for c in found if c["name"] in ("xclip", "wl-copy")]
        deaf = [c for c in found if c["term"] and c["name"] != "voco"]
        L.check("the programs VOCO starts take SIGTERM as any program does", not deaf, "blocked in: " + ", ".join(sorted({c["name"] for c in deaf})) if deaf else f"{len(found) - 1} programs")
        L.quit_voco(); time.sleep(1); left = helpers()
        L.note("clipboard helpers left after VOCO ended (by design: they hold the last words)", f"{len(left)} of {len(mine)}: {[c['name'] for c in left]}")
        if left:
            pids = " ".join(str(c["pid"]) for c in left); L.me(f"kill -TERM {pids}"); time.sleep(5)
            alive = [p for p in pids.split() if L.me(f"kill -0 {p}")[0] == 0]
            L.check("a clipboard helper left behind ends when it is asked to (SIGTERM, five seconds)", not alive, f"{len(alive)} of {len(left)} still run")
    finally: t.close()


def unit(P):
    """VOCO in a unit of systemd's defaults, as programs a desktop starts are: how long does stopping it take?"""
    times = {}
    for dictated in (False, True):
        C.end_voco(); name = f"lab-stop-{int(dictated)}"
        L.me(f"systemd-run --user --collect -q --unit={name} -E VOCO_PERFORMANCE_LOG=1 -E VOCO_STREAM_WORKER={C.WORKER} -- voco")
        if not L.wait("VOCO", L.voco_pid, 40): L.note("VOCO in a unit of its own", "it didn't start"); return
        L.wait("the worker", lambda: C.running("delivery_stream_worker.py"), 40); time.sleep(6)
        if dictated:
            t = C.RawTerm(f"x{int(dictated)}")
            if not C.opened(t): return
            try: one(t)
            finally: t.close()
        t0 = time.monotonic(); L.me(f"systemctl --user stop {name}", timeout=130); times[dictated] = time.monotonic() - t0
        L.log(f"stopping VOCO's unit, dictated={dictated}: {times[dictated]:.1f} s\n" + L.me(f"journalctl --user -b --no-pager -o short-monotonic _SYSTEMD_USER_UNIT={name}.service + USER_UNIT={name}.service | grep -vE 'EGL|MESA|voco_lib' | tail -8 | cut -c1-220")[1])
    L.check("systemd stops VOCO within ten seconds of being asked, after a dictation as before one", max(times.values()) < 10, "without a dictation {:.1f} s, after one {:.1f} s".format(times[False], times[True]))


def shutdown_time(label):
    """Restarts the computer; returns the seconds from the request to the end of the old boot's journal."""
    began = float(L.sh("date +%s.%N")[1]); L.restart()
    last = L.sh("journalctl -b -1 --no-pager -o short-unix | tail -1")[1].split(" ")[0]
    try: took = float(last) - began
    except ValueError: took = -1
    said = L.sh("journalctl -b -1 --no-pager -o short-monotonic | grep -iE 'timed out|SIGKILL|Killing process|stop-sig|Failed with result .timeout' | tail -12 | cut -c1-240")[1]
    L.log(f"restart, {label}: the old session took {took:.1f} s to end\n{said}")
    return took, said


def restart(P):
    """The restart a person does at the end of the day, from the login start, without and with a dictation before it."""
    rows = {}; L.sh("mkdir -p /var/log/journal; systemctl restart systemd-journald; journalctl --flush")   # an old boot can be read
    for label in ("without a dictation", "after a dictation", "after a dictation, VOCO started from the app menu"):
        if "menu" in label:
            if L.DE not in ("gnome", "kde"): continue
            C.end_voco(); L.q.chord("meta_l"); time.sleep(2.5); L.q.type("voco"); time.sleep(3); L.q.chord("ret")
            if not L.wait("VOCO from the app menu", L.voco_pid, 15): L.q.shot("menu-start"); L.note("VOCO started from the app menu", "it didn't start, so that restart wasn't measured"); L.q.chord("esc"); C.real_voco(); continue
            time.sleep(12); L.q.chord("esc"); time.sleep(1)
        elif not L.wait("VOCO", L.voco_pid, 60): L.note(f"restart, {label}", "VOCO wasn't running"); continue
        L.ready(60); time.sleep(3)
        if "after" in label: L.canary(f"before the restart {label}")
        L.log("VOCO lives in", L.me("cat /proc/$(pgrep -x voco | head -1)/cgroup")[1][-160:], "helpers", [c["cgroup"] for c in helpers()])
        rows[label] = shutdown_time(label)
    if rows:
        took = {k: round(v[0], 1) for k, v in rows.items()}; killed = {k: v[1] for k, v in rows.items() if re.search(r"xclip|wl-copy|voco", v[1], re.I)}
        L.check("a restart isn't held up by what VOCO leaves running", not killed and max(took.values()) < took.get("without a dictation", 30) + 5, f"seconds to end the session: {took}; systemd had to kill: {json.dumps(killed)[:500]}")
    L.ready(90); time.sleep(6)


PARTS = {"mask": masks, "unit": unit, "restart": restart}
def run(P):
    try:
        for part in P.get("parts", list(PARTS)):
            L.log("part", part)
            try: PARTS[part](P)
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"helpers, {part}: ran to its end", False, repr(e))
            finally:
                if part != "restart": C.real_voco()
    finally:
        if not L.voco_pid(): C.real_voco()
