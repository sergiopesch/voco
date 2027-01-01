"""The rudest interruptions of the guided installer, over and over: Ctrl+C, the terminal closed and a TERM signal, at
moments spread across the package's installation, each time over 2026.0.81. After each one the installer is simply run
again, as a person would, and must finish the job with no other command. What each one leaves of the 670 MB download in
/tmp is counted. Any package will do: it puts 2026.0.81 in place itself."""
import re, time
import vmlib as L
from scenarios import packaging_common as C
from scenarios.packaging_install_faults import UNPACKING

AFTER = False
# What happens, how many seconds into the package's setup, and whether the terminal is a dumb one, where APT prints for itself.
PLAN = (("hangup", 1, False), ("ctrl_c", .3, True), ("hangup", 4, False), ("term", 2, False), ("hangup", 6, False), ("ctrl_c", 3.5, False),
        ("hangup", 2.5, True), ("term", 5, True), ("hangup", 3, False), ("ctrl_c", 6, True), ("hangup", 8, False), ("term", .1, False))
CODES = {"ctrl_c": 130, "term": 143}
BUSY = "pgrep -x 'apt-get|dpkg|dnf|dnf5|rpm'"


def run(P):
    C.setup(); C.mend(); path = C.fetch_release(C.EARLIER); n = int(P.get("times", 6)); finished = tried = 0; rows = []; kept = {}; codes, lies = [], []
    for i, (kind, delay, plain) in enumerate(PLAN[:n]):
        L.log(f"── interruption {i + 1} of {n}: {kind} {delay}s into the package's setup")
        L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); rc, out = C.pm(path)
        if not C.installed(C.EARLIER): L.check(f"interruption {i + 1}: the lab put {C.EARLIER} in place", False, f"{C.state()!r} {out[-300:]}"); L.sh("dpkg --configure -a 2>&1 | tail -2" if C.APT else "dnf remove -y --duplicates 2>&1 | tail -2", timeout=600); continue
        r = C.installer(f"{kind} {delay}s into the package's setup{' (plain)' if plain else ''}", timeout=600, quiet=True, env={"TERM": "dumb", "COLORTERM": None} if plain else None, acts=[{"re": UNPACKING, "delay": delay, "do": kind}])
        landed = any(e[1] == kind for e in r.events)
        for _ in range(60):
            if L.sh(BUSY)[0] != 0: break
            time.sleep(3)
        time.sleep(2); left = C.downloads(); kept.setdefault(f"{kind}{' plain' if plain else ' with the progress display'}", []).append(left or "nothing"); tried += 1
        L.sh("for d in /tmp/tmp.*/; do ls \"$d\" 2>/dev/null | grep -qE '^(voco|ui-|apt-)' && rm -rf \"$d\"; done; true")   # so the next one is counted alone, and memory isn't used up
        state = C.state(); broken = L.sh("dpkg --audit 2>&1 | head -4; ls /var/lib/dpkg/updates 2>/dev/null | head -3" if C.APT else "rpm -q voco 2>&1 | head -3")[1]
        again = C.installer(f"the installer again after {kind} at {delay}s", timeout=700, quiet=True)
        ok = again.status == 0 and C.installed()
        finished += ok; rows.append(f"{kind} at {delay}s{' plain' if plain else ''}: landed={landed} status={r.status} left {state!r} {broken[:80]!r}, megabytes in /tmp: {left or 'none'} -> again status={again.status} {C.state()!r}")
        whole = state == f"ii {C.RELEASED}" + ("" if C.APT else "-1"); said = re.search(r"Installation failed|could not install", r.text) is not None
        if kind != "hangup" and (r.status != CODES[kind] and not (r.status == 0 and whole)): codes.append(f"{kind} at {delay}s{' plain' if plain else ''}: status {r.status}, VOCO {state!r}")
        if kind != "hangup" and whole and said: lies.append(f"{kind} at {delay}s{' plain' if plain else ''}: VOCO {state!r}, and it said {r.tail(260)!r}")
        L.log(rows[-1])
        if not ok:
            L.check(f"after {kind} {delay}s into the package's setup, running the installer again finishes the job", False, f"first run: status={r.status}, left {state!r} {broken[-200:]}\nsecond run: status={again.status}, {C.state()!r}\n{again.tail(900)}")
            L.sh("dpkg --configure -a 2>&1 | tail -3; apt-get install -f -y 2>&1 | tail -2" if C.APT else "dnf remove -y --duplicates 2>&1 | tail -3", quiet=False, timeout=900)
    L.check(f"{n} interruptions of the installation: running the installer again finished the job every time", finished == n, f"{finished} of {n}\n" + "\n".join(rows))
    left = {k: f"{sum(x != 'nothing' for x in v)} of {len(v)}: {v}" for k, v in kept.items()}
    L.check(f"{tried} interruptions of the installation: none leaves its 670 MB download in /tmp", not any(x != "nothing" for v in kept.values() for x in v), str(left))
    asked = sum(k != "hangup" for k, *_ in PLAN[:n])
    L.check(f"{asked} times Ctrl+C or TERM: the status is the page's 130 or 143, or 0 where the package manager went on and VOCO is installed", not codes, "\n".join(codes) or "every time")
    L.check(f"{asked} times Ctrl+C or TERM: it never says that VOCO couldn't be installed when it was", not lies, "\n".join(lies) or "never")
    L.note("the interruptions, one by one", "\n".join(rows))
    C.health("after the interruptions")
    if not C.installed(): C.pm(C.fetch_release(C.RELEASED))
    if L.config() is None: L.seed_config()
    if not L.voco_pid(): L.start_voco(); L.ready(90)
