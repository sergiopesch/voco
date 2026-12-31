"""What VOCO costs while nobody dictates. Three stretches at rest: VOCO as the lab starts it (with its timing log), VOCO
as a person has it (no timing log) for 15 minutes, and no VOCO at all for comparison. For each process: CPU time and
context switches a second, by thread; whether a microphone or playback stream exists; whether the sound card runs.
A tray app at rest must cost next to nothing and must keep no stream and no sound card awake.

Params: minutes (15, the person's stretch), other (4, each of the other two), strace (20 s of system calls),
open (4 minutes with the popover left open)."""
import json, time
import vmlib as L
import scenarios.endurance_lib as E

SUMMARY = r'''
import collections, re, sys
names = {}
for l in open("/tmp/endurance-comm.txt"):
    a = l.split(None, 1)
    if len(a) == 2: names[a[0]] = a[1].strip()
calls, per, examples = collections.Counter(), collections.Counter(), {}
for l in open("/tmp/endurance-strace.txt", errors="replace"):
    m = re.match(r"(\d+)\s+[\d:.]+\s+(?:<\.\.\. )?(\w+)", l)
    if not m or "resumed" in l: continue
    k = (names.get(m[1], m[1]), m[2]); calls[k] += 1; per[names.get(m[1], m[1])] += 1; examples.setdefault(k, l.strip()[:230])
secs = float(sys.argv[1])
print("system calls a second by thread:", ", ".join(f"{n} {c / secs:.1f}" for n, c in per.most_common(14)))
by = collections.defaultdict(collections.Counter)
for l in open("/tmp/endurance-strace.txt", errors="replace"):
    m = re.match(r"(\d+)\s+[\d:.]+\s+(\w+)\(", l)
    if m: by[m[1]][m[2]] += 1
for t, k in sorted(by.items(), key=lambda x: -sum(x[1].values()))[:14]: print(f"thread {t} {names.get(t, '?'):18}", ", ".join(f"{c} {n / secs:.1f}/s" for c, n in k.most_common(7)))
for (n, c), k in calls.most_common(22): print(f"{k / secs:7.1f}/s {n:18} {c:16} {examples[(n, c)]}")
'''


def stretch(label, minutes, results):
    """Samples at rest for some minutes and returns each process's cost a second."""
    time.sleep(45)                               # start-up work, such as the update check, isn't rest
    a = E.sample(f"idle {label} begin"); t = time.monotonic(); sound = []
    while time.monotonic() - t < minutes * 60:
        time.sleep(min(30, max(1, minutes * 60 - (time.monotonic() - t))))
        s = E.sample(f"idle {label}", light=True, keep=False)
        if s: sound.append((s["pulse"]["rec"], s["pulse"]["play"], [v for v in s["alsa"].values() if v != "closed"], s["pulse"]["sources"], s["pulse"]["sinks"], s["pulse"]["who"]))
    b = E.sample(f"idle {label} end")
    if not a or not b: L.note(f"idle, {label}", "no samples"); return
    secs = b["mono"] - a["mono"]; rows = {}
    for n, p in b["procs"].items():
        q = a["procs"].get(n)
        if not q or q["pid"] != p["pid"]: continue
        rows[n] = dict(cpu=round((p["ticks"] - q["ticks"]) / secs, 3), sw=round((p["vol"] + p["inv"] - q["vol"] - q["inv"]) / secs, 2), mb=p["pss"] // 1024, anon_kb=p["anon"] - q["anon"])
        if "tnames" in p and "tnames" in q:
            th = {t: (v[0], round((v[1] - q["tnames"].get(t, [0, 0, 0])[1]) / secs, 2), round((v[2] - q["tnames"].get(t, [0, 0, 0])[2]) / secs, 3)) for t, v in p["tnames"].items()}
            rows[n]["threads"] = dict(sorted(((t, v) for t, v in th.items() if v[1] >= .05), key=lambda x: -x[1][1])[:14])
    results[label] = rows
    ours = [n for n in rows if n.split("#")[0] in ("voco", "webkit-web", "webkit-net", "worker", "ibus-engine", "panel-helper")]
    total_cpu, total_sw = sum(rows[n]["cpu"] for n in ours), sum(rows[n]["sw"] for n in ours)
    print(f"IDLE {label} | " + json.dumps(rows), flush=True)
    L.note(f"idle, {label}: VOCO's processes over {secs / 60:.1f} min", f"{total_cpu:.2f}% of one CPU, {total_sw:.1f} context switches a second; " + "; ".join(f"{n} {rows[n]['cpu']:.2f}% {rows[n]['sw']:.1f}/s {rows[n]['mb']} MB" for n in ours))
    L.note(f"idle, {label}: the desktop's own", "; ".join(f"{n} {r['cpu']:.2f}% {r['sw']:.1f}/s" for n, r in rows.items() if n not in ours))
    for n in ours:
        if "threads" in rows[n]: L.note(f"idle, {label}: {n}'s threads that woke (count, switches a second, % CPU)", json.dumps(rows[n]["threads"]))
    streams = [x for x in sound if x[0] or x[1]]; running = [x for x in sound if x[2]]
    states = sorted({st for x in sound for st in x[3] + x[4]})
    results[label + " sound"] = dict(streams=len(streams), running=len(running), states=states, samples=len(sound), who=sound[-1][5] if sound else [])
    L.note(f"idle, {label}: sound", f"{len(sound)} looks: {len(streams)} with a stream, {len(running)} with the sound card running; source and sink states seen: {states}; the sound server's clients: {sound[-1][5] if sound else '?'}; ALSA at the end: {b['alsa']}")
    return dict(cpu=total_cpu, sw=total_sw, streams=len(streams), running=len(running), looks=len(sound), secs=secs)


def strace(seconds):
    """Which system calls VOCO makes at rest, by thread."""
    pid = L.voco_pid()
    if not pid: return
    L.sh(f"for t in /proc/{pid}/task/*; do echo \"$(basename $t) $(cat $t/comm)\"; done > /tmp/endurance-comm.txt; timeout {seconds} strace -f -q -tt -p {pid} -o /tmp/endurance-strace.txt; wc -l /tmp/endurance-strace.txt", timeout=seconds + 40, quiet=False)
    L.sh("cat > /root/endurance_strace.py", stdin=SUMMARY)
    rc, out = L.sh(f"python3 /root/endurance_strace.py {seconds}", timeout=60, keep=12000)
    L.group("system calls at rest"); print(out, flush=True); L.end()
    L.note("idle: VOCO's system calls at rest", out.splitlines()[0][:900] if out else "none read")
    L.check("idle: VOCO still runs after being traced", L.voco_pid() == pid, f"{pid} -> {L.voco_pid()}")


def run(P):
    E.begin(); results = {}; other = P.get("other", 4)
    L.close_targets()
    pid = E.restart(None, True); L.note("idle: VOCO with its timing log", E.environment_of(pid) if pid else "didn't start")
    with_log = stretch("with the timing log", other, results)
    pid = E.restart(None, False); L.note("idle: VOCO as a person has it", E.environment_of(pid) if pid else "didn't start")
    plain = stretch("as a person has it", P.get("minutes", 15), results)
    if P.get("strace", 20): strace(P.get("strace", 20))
    if P.get("open", 4):
        # The popover left open, as a person who glanced at it and walked away leaves it.
        E.open_popover(); time.sleep(3); L.q.shot("idle-popover-open")
        shown = stretch("with the popover open", P.get("open", 4), results); L.q.shot("idle-popover-still-open"); L.q.chord("esc"); time.sleep(2)
        if shown and plain:
            L.check("idle: an open popover costs little", shown["cpu"] < 6.0, f"{shown['cpu']:.2f}% of one CPU and {shown['sw']:.1f} context switches a second with the popover open, {plain['cpu']:.2f}% and {plain['sw']:.1f} hidden")
            grow = {n: r["anon_kb"] for n, r in results["with the popover open"].items() if n.split("#")[0] in ("voco", "webkit-web", "webkit-net", "gnome-shell")}
            L.check("idle: an open popover doesn't grow", all(v < 12000 * max(1, P.get("open", 4) / 4) for v in grow.values()), f"own memory over {shown['secs'] / 60:.1f} min, kB: {grow}")
    mine = [str(p["pid"]) for n, p in (E.SERIES[-1]["procs"] if E.SERIES else {}).items() if n.split("#")[0] in ("voco", "webkit-web", "webkit-net", "worker")]
    L.quit_voco(); time.sleep(3)
    left = L.sh(f"ps -o pid=,comm=,args= -p {','.join(mine)} | cut -c1-150")[1] if mine else ""
    L.check("idle: quitting VOCO leaves none of its processes", not left.strip(), left[:400])
    none = stretch("without VOCO", other, results)
    E.restart(None, True)
    if plain:
        L.check("idle: VOCO at rest uses next to no CPU", plain["cpu"] < 1.0, f"{plain['cpu']:.2f}% of one CPU over {plain['secs'] / 60:.0f} min (with the timing log: {with_log['cpu'] if with_log else '?'}%)")
        L.check("idle: VOCO at rest rarely wakes", plain["sw"] < 60, f"{plain['sw']:.1f} context switches a second (with the timing log: {with_log['sw'] if with_log else '?'})")
        L.check("idle: no microphone or playback stream at rest", plain["streams"] == 0, f"{plain['streams']} of {plain['looks']} looks had one")
        base = none["running"] if none else 0
        L.check("idle: VOCO doesn't keep the sound card awake", plain["running"] <= base, f"the sound card ran in {plain['running']} of {plain['looks']} looks with VOCO, {base} of {none['looks'] if none else '?'} without")
    for n in ("gnome-shell", "ibus-daemon", "pipewire", "wireplumber", "pipewire-pulse"):
        a, b = results.get("as a person has it", {}).get(n), results.get("without VOCO", {}).get(n)
        if a and b: L.note(f"idle: {n} with VOCO against without", f"{a['cpu']:.2f}% and {a['sw']:.1f} switches/s with, {b['cpu']:.2f}% and {b['sw']:.1f} without")
    print("IDLE-RESULTS " + json.dumps(results), flush=True)
