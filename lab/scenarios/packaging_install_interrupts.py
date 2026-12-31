"""The rudest interruptions of the guided installer, over and over: Ctrl+C, the terminal closed and a TERM signal, at
moments spread across the package's installation, each time over 2026.0.81. After each one the installer is simply run
again, as a person would, and must finish the job with no other command. Needs "package": "none"."""
import time
import vmlib as L
from scenarios import packaging_common as C
from scenarios.packaging_install_faults import UNPACKING

AFTER = False
PLAN = (("ctrl_c", .3), ("hangup", 1), ("term", 2), ("ctrl_c", 3.5), ("hangup", 5), ("term", 7), ("ctrl_c", 9), ("hangup", 12), ("ctrl_c", 16), ("term", .1), ("hangup", 20), ("ctrl_c", 6))
BUSY = "pgrep -x 'apt-get|dpkg|dnf|dnf5|rpm'"


def run(P):
    C.setup(); C.mend(); path = C.fetch_release(C.EARLIER); n = int(P.get("times", 6)); finished = 0; rows = []
    for i, (kind, delay) in enumerate(PLAN[:n]):
        L.log(f"── interruption {i + 1} of {n}: {kind} {delay}s into the package's setup")
        L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); rc, out = C.pm(path)
        if not C.installed(C.EARLIER): L.check(f"interruption {i + 1}: the lab put {C.EARLIER} in place", False, f"{C.state()!r} {out[-300:]}"); L.sh("dpkg --configure -a 2>&1 | tail -2" if C.APT else "dnf remove -y --duplicates 2>&1 | tail -2", timeout=600); continue
        plain = i % 2 == 1   # every other one in a dumb terminal, where APT and DNF print for themselves
        r = C.installer(f"{kind} {delay}s into the package's setup{' (plain)' if plain else ''}", timeout=600, quiet=True, env={"TERM": "dumb", "COLORTERM": None} if plain else None, acts=[{"re": UNPACKING, "delay": delay, "do": kind}])
        landed = any(e[1] == kind for e in r.events)
        for _ in range(60):
            if L.sh(BUSY)[0] != 0: break
            time.sleep(3)
        state = C.state(); broken = L.sh("dpkg --audit 2>&1 | head -4; ls /var/lib/dpkg/updates 2>/dev/null | head -3" if C.APT else "rpm -q voco 2>&1 | head -3")[1]
        again = C.installer(f"the installer again after {kind} at {delay}s", timeout=700, quiet=True)
        ok = again.status == 0 and C.installed()
        finished += ok; rows.append(f"{kind} at {delay}s{' plain' if plain else ''}: landed={landed} status={r.status} left {state!r} {broken[:80]!r} -> again status={again.status} {C.state()!r}")
        L.log(rows[-1])
        if not ok:
            L.check(f"after {kind} {delay}s into the package's setup, running the installer again finishes the job", False, f"first run: status={r.status}, left {state!r} {broken[-200:]}\nsecond run: status={again.status}, {C.state()!r}\n{again.tail(900)}")
            L.sh("dpkg --configure -a 2>&1 | tail -3; apt-get install -f -y 2>&1 | tail -2" if C.APT else "dnf remove -y --duplicates 2>&1 | tail -3", quiet=False, timeout=900)
        C.stray(f"after {kind} at {delay}s")
    L.check(f"{n} interruptions of the installation: running the installer again finished the job every time", finished == n, f"{finished} of {n}\n" + "\n".join(rows))
    L.note("the interruptions, one by one", "\n".join(rows))
    C.health("after the interruptions")
    if not C.installed(): C.pm(C.fetch_release(C.RELEASED))
    if L.config() is None: L.seed_config()
    if not L.voco_pid(): L.start_voco(); L.ready(90)
