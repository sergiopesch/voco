"""A small computer. Run it on one made small in the run file ("cpus": 2, "ram": "4G"; then 1 and "2G"). Parts:
start    how long until VOCO's speech model is ready after a start, with the model in the file cache and not; what
         VOCO shows meanwhile and afterwards; and a shortcut pressed two seconds after the start, as after a login.
dictate  short, longer and minute-long dictations: do the words arrive, and what does VOCO say when they don't;
         what VOCO needs of the processors and the memory meanwhile.
squeeze  another program takes memory until little is left (400, 150, 30 MB), a dictation at each step: who the
         kernel or systemd-oomd ends, what VOCO says, and whether dictation comes back once the memory is free.
one      the computer made smaller still while it runs: one processor, and 2 GB of memory held by something else, as
         on the smallest computer that can run a desktop; then a start and dictations.
Params: parts, leave [MB], rounds."""
import shlex, time, traceback
import vmlib as L
from scenarios import starve_kit as K


def stamp(): return L.sh("date '+%Y-%m-%d %H:%M:%S'")[1].strip()
def since(when, pattern):
    """VOCO's own log lines since a moment."""
    return L.me(f"journalctl --user --no-pager -o cat --since {shlex.quote(when)} _COMM=voco 2>/dev/null | grep -E {shlex.quote(pattern)} | tail -12 | cut -c1-260", timeout=60)[1]
def memory(): return L.sh("free -m | sed -n 2,3p | tr -s ' ' | tr '\\n' ';'; grep -E 'some|full' /proc/pressure/memory | tr '\\n' ';'")[1].strip()


def one_start(label, cold):
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); time.sleep(2)
    if cold: K.forget_model(); L.sh("sync; echo 3 > /proc/sys/vm/drop_caches"); time.sleep(1)
    n0 = len(K.notes()); when = stamp(); t0 = time.monotonic(); K.start(wait=False); t = {}; shown = []
    while time.monotonic() - t0 < 150:
        now = round(time.monotonic() - t0, 1)
        if "voco" not in t and L.voco_pid(): t["voco"] = now
        if "worker" not in t and K.worker_pid(): t["worker"] = now
        said = since(when, "streaming model ready|startup failed|panicked")
        s = K.status()
        if s and (not shown or shown[-1][1] != s): shown.append((now, s))
        if "streaming model ready" in said: t["ready"] = now; break
        if "startup failed" in said or "panicked" in said: t["failed"] = now; break
        time.sleep(.7)
    time.sleep(3); s = K.status()
    if s and (not shown or shown[-1][1] != s): shown.append((round(time.monotonic() - t0, 1), s))
    L.note(label, f"seconds after the start: {t}; VOCO showed {shown}; said {K.said(n0)}; the worker: {K.worker_log(1)[-330:]}; {since(when, 'startup failed|warm-up|timed out')[-300:]}; memory {memory()}")
    return t, s, n0


def start(P, where=""):
    for i in range(P.get("rounds", 2)):
        for cold in (False, True):
            label = f"a start{where} with the model {'read from the disk' if cold else 'in the file cache'} ({i + 1})"
            t, shows, n0 = one_start(label, cold)
            if "ready" in t:
                L.check(f"{label}: ready, and VOCO shows it", "attention" not in shows.lower(), f"{t['ready']} s; shows {shows!r}")
                continue
            # The model missed VOCO's thirty seconds, or failed. What does the person see, and does dictation work anyway?
            L.q.shot(f"small-start-{i}-{'cold' if cold else 'warm'}")
            L.check(f"{label}: the speech model is ready within VOCO's own limit", False, f"{t}; shows {shows!r}; said {K.said(n0)}")
            for k in range(3):
                r = K.trial(f"dictation {k + 1} after the model was not ready at start-up", L.LONGER, open_wait=15, settle=40)
                if r["verdict"] == "whole": break
                time.sleep(15)
            shows = K.status()
            L.check("once dictation works after such a start, VOCO stops asking for attention", r["verdict"] != "whole" or "attention" not in shows.lower(), f"dictation: {r['verdict']}; VOCO shows {shows!r}")
    # The shortcut right after the start, as a person who logs in and starts to speak.
    for wait in P.get("early", [2, 6]):
        L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); time.sleep(2); K.forget_model(); when = stamp()
        t0 = time.monotonic(); K.start(wait=False); time.sleep(wait)
        r = K.trial(f"the shortcut {wait} s after VOCO starts on this computer{where}", L.LONGER, open_wait=15, settle=40)
        L.note(f"the shortcut {wait} s after a start", f"{r['verdict']}; said {r['said']}; {since(when, 'streaming model ready|startup failed')[-200:]} ({round(time.monotonic() - t0)} s after the start); {K.worker_log(1)[-200:]}")
        K.trial(f"the next dictation after an early one ({wait} s){where}", L.SHORT)


def dictate(P, where="", minutes=2):
    K.restart(); table = []
    for label, ids in (("short", L.SHORT), ("longer", L.LONGER), ("longer again", L.LONGER), ("minute-long", L.LONG), ("short again", L.SHORT), ("second minute-long", L.LONG))[:4 + minutes if minutes else 3]:
        a = L.procs(); t = time.monotonic()
        r = K.trial(f"a {label} dictation on this computer{where}", ids, open_wait=15, settle=45)
        b = L.procs(); dt = time.monotonic() - t
        use = "; ".join(f"{n} {(c - a[p][1]) / dt:.0f}% of a processor, {m} MB" for p, (n, c, m, f, th) in b.items() if p in a)
        table.append(f"{label}: {r['verdict']} ({r['words']} words, microphone after {r['opened']} s, idle {r.get('idle_after_s')} s after the stop; {use})")
    L.note(f"dictation on this computer{where}", " | ".join(table))
    L.note("memory after dictating", f"{memory()}; {L.usage(5)}")


HOG = r'''
import sys, time
leave, hold = int(sys.argv[1]), float(sys.argv[2]); blocks = []; end = time.monotonic() + hold
def available():
    for l in open('/proc/meminfo'):
        if l.startswith('MemAvailable'): return int(l.split()[1]) // 1024
while time.monotonic() < end:
    a = available()
    if a > leave + 24:
        n = min(48, a - leave) * 1048576; b = bytearray(n)
        for i in range(0, n, 4096): b[i] = 1
        blocks.append(b)
    else: time.sleep(.2)
'''
def squeeze(P):
    K.restart(); L.sh("cat > /root/lab-hog.py", stdin=HOG)
    K.trial("before the squeeze", L.LONGER)
    when = stamp(); L.note("memory before the squeeze", f"{memory()}; {L.usage(3)}")
    for leave in P.get("leave", [400, 150, 30]):
        n0 = len(K.notes()); before = {v[0]: k for k, v in L.procs().items()}
        L.sh(f"systemctl stop lab-squeeze 2>/dev/null; systemd-run --collect -q --unit=lab-squeeze -p OOMScoreAdjust=-900 -p RuntimeMaxSec=150 -- python3 /root/lab-hog.py {leave} 140")
        time.sleep(12); L.sh("free -m | sed -n 2,3p; cat /proc/pressure/memory", quiet=False, timeout=180)
        r = K.trial(f"a dictation with {leave} MB of memory left to the computer", L.LONGER, open_wait=25, settle=45, quiet=True)
        now = {v[0]: k for k, v in L.procs().items()}
        ended = [n for n, p in before.items() if now.get(n) != p]
        kills = L.sh(f"dmesg | grep -iE 'Out of memory|oom-kill|Killed process' | tail -4 | cut -c1-220; journalctl --no-pager -o cat -u systemd-oomd --since {shlex.quote(when)} 2>/dev/null | grep -i kill | tail -4 | cut -c1-220", timeout=180)[1]
        L.note(f"with {leave} MB left", f"{r['verdict']}; said {K.said(n0)}; of VOCO ended or new: {ended or 'nothing'}; {memory()}; the computer's killers: {kills or 'none acted'}")
        L.sh("systemctl stop lab-squeeze 2>/dev/null; true", timeout=180); time.sleep(8)
        if not L.voco_pid(): K.start(); time.sleep(8)
        first = K.trial(f"the next dictation once the memory is free again (after {leave} MB)", L.LONGER, open_wait=15, settle=40)
        if first["verdict"] != "whole": time.sleep(4); K.trial(f"the second dictation once the memory is free again (after {leave} MB)", L.LONGER, must="whole")
    L.sh("systemctl stop lab-squeeze 2>/dev/null; rm -f /root/lab-hog.py; true")


HOLD = r'''
import ctypes, mmap, sys, time
n = int(sys.argv[1]) * 1048576; m = mmap.mmap(-1, n); c = ctypes.CDLL(None, use_errno=True)
c.mlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
print("held", n, c.mlock(ctypes.addressof(ctypes.c_char.from_buffer(m)), n), flush=True)
while True: time.sleep(60)
'''
def one(P):
    L.sh("for c in /sys/devices/system/cpu/cpu[1-9]*/online; do echo 0 > $c; done; nproc; cat > /root/lab-hold.py", stdin=HOLD, quiet=False)
    try:
        if K.cpus() != 1: L.note("one processor", f"this kernel still has {K.cpus()}"); return
        start({**P, "rounds": 1, "early": [4]}, " with one processor"); dictate(P, " with one processor", 1)
        hold = P.get("hold", 2048)
        L.sh(f"systemd-run --collect -q --unit=lab-hold -p OOMScoreAdjust=-1000 -p LimitMEMLOCK=infinity -- python3 /root/lab-hold.py {hold}; sleep 12; free -m; systemctl is-active lab-hold; journalctl -u lab-hold -o cat --no-pager | tail -2", quiet=False, timeout=240)
        was = L.voco_pid(); L.note("with one processor and 2 GB less memory", f"{memory()}; VOCO {was or 'gone'}; {L.procs()}")
        start({**P, "rounds": 1, "early": []}, f" with one processor and {hold} MB less memory"); dictate(P, f" with one processor and {hold} MB less memory", 0)
    finally:
        L.sh("systemctl stop lab-hold 2>/dev/null; for c in /sys/devices/system/cpu/cpu[1-9]*/online; do echo 1 > $c; done; nproc; dmesg | grep -iE 'Out of memory|Killed process' | tail -4 | cut -c1-200", quiet=False)
    K.restart(); K.trial("with both processors and the memory back", L.LONGER, must="whole")


PARTS = {"start": start, "dictate": dictate, "squeeze": squeeze, "one": one}
def run(P):
    K.watch(); n = K.facts()
    L.note("this small computer", f"{n} processors; {memory()}")
    if not L.open_terminal(): return
    for name in P.get("parts", list(PARTS)):
        L.log("part", name, "begins")
        try: PARTS[name](P)
        except Exception as e:
            traceback.print_exc(); L.check(f"the part {name} ran to its end", False, repr(e)); L.q.shot(f"small-{name}-exception")
        L.sh("systemctl stop lab-squeeze 2>/dev/null; true")
        if not L.voco_pid() or not K.worker_pid(): K.restart()
        if L.me("pgrep -f guest/term.py")[0] != 0: L.close_terminal(); L.open_terminal()
        else: L.q.click(640, 420); time.sleep(.5)
    L.close_terminal()
