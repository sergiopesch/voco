"""The speech worker starved alone, while the rest of the computer is free: frozen for seconds in the middle of a
dictation (shorter and longer than VOCO's three-second limit and its ten-second timeout), killed while idle and in
the middle (what the kernel's out-of-memory killer does), at the lowest priority beside busy programs, and held to
a share of a processor. The same for VOCO's window process, which carries the sound from the recorder to the
worker and renews the recorder's five-second lease, and for VOCO itself. After each: what arrived, what VOCO said, and whether the very next dictation works.
Params: freezes [seconds], shares [fraction of the time the worker may run], skip [part names]."""
import time
import vmlib as L
from scenarios import starve_kit as K


def follow(label, clips=None):
    """The dictations right after: the first shows whether VOCO recovered by itself, the second whether it stays so."""
    first = K.trial(f"the next dictation after {label}", clips or L.LONGER)
    if first["verdict"] != "whole":
        L.note("the worker's start after " + label, K.worker_log(2))
        time.sleep(2); K.trial(f"the second dictation after {label}", clips or L.LONGER, must="whole")
    return first


def frozen(P):
    for s in P.get("freezes", [1.5, 2.6, 4, 7, 12]):
        w = K.worker_pid()
        if not w: L.check(f"a worker to freeze for {s} s", False, K.voco_said(20)); K.restart(); continue
        r = K.trial(f"the worker frozen for {s} s in the middle", L.LONGER, during=lambda: K.freeze(w, s), at=4, settle=30)
        L.note(f"the worker after a {s} s freeze", f"was {w}, is {K.worker_pid() or 'gone'}; {r['verdict']}")
        follow(f"a {s} s freeze")


def killed(P):
    # While idle: the next dictation finds no worker.
    for i in range(P.get("idle_kills", 2)):
        w = K.worker_pid(); L.sh(f"kill -9 {w}"); time.sleep(3)
        L.note("after the worker was killed while idle", f"VOCO says {K.status()!r}; worker now {K.worker_pid() or 'none'}; said {K.said(-3)}")
        follow(f"the worker was killed while idle ({i + 1})")
    # In the middle of a dictation.
    w = K.worker_pid()
    K.trial("the worker killed in the middle", L.LONGER, during=lambda: L.sh(f"kill -9 {w}"), at=6)
    follow("the worker was killed in the middle")
    # While it types the first words of a dictation's start: killed, then the shortcut at once.
    w = K.worker_pid(); L.sh(f"kill -9 {w}")
    K.trial("the shortcut pressed the moment after the worker was killed", L.LONGER)
    follow("that")


def low_priority(P):
    n = K.cpus(); w = K.worker_pid()
    L.sh(f"renice -n 19 -p {w}; for t in /proc/{w}/task/*; do renice -n 19 -p ${{t##*/}} >/dev/null; done; ps -o pid,ni,nlwp,comm -p {w}", quiet=False)
    K.trial("the worker at nice 19, the computer free", L.LONGER, must="whole")
    for per in P.get("beside", [1, 2]):
        K.busy(per * n); time.sleep(3)
        K.trial(f"the worker at nice 19 beside {per * n} busy loops on {n} processors", L.LONGER, open_wait=20, settle=40)
        K.idle(); time.sleep(4)
        K.trial(f"right after the worker at nice 19 beside {per * n} loops", L.SHORT, must="whole")
    L.sh(f"renice -n 0 -p {w}; for t in /proc/{w}/task/*; do renice -n 0 -p ${{t##*/}} >/dev/null; done; true")


def share(P):
    for part in P.get("shares", [.5, .25, .1, .05]):
        w = K.worker_pid()
        if not w: K.restart(); w = K.worker_pid()
        K.throttle(w, part, 150); time.sleep(1)
        K.trial(f"the worker held to {int(part * 100)} % of the time", L.LONGER, open_wait=20, settle=40)
        K.unthrottle(w); time.sleep(2)
        follow(f"the worker was held to {int(part * 100)} %", L.SHORT)


def quota(P):
    """All of VOCO held to a share of one processor by its own unit's CPU quota, where the session allows that."""
    for q in P.get("quotas", [100, 50, 20]):
        K.restart(props=(f"CPUQuota={q}%",)); got = L.me("systemctl --user show lab-voco -p CPUQuotaPerSecUSec --value")[1].strip()
        if not K.worker_pid() or got in ("", "infinity"):
            L.note(f"a CPU quota of {q} % for VOCO", f"not applied here: {got!r}; {K.voco_said(8)}"); continue
        L.note(f"VOCO under a CPU quota of {q} %", f"{got}; {K.worker_log(1)}")
        K.trial(f"all of VOCO held to {q} % of one processor", L.LONGER, open_wait=25, settle=45)
        K.trial(f"all of VOCO held to {q} % of one processor, a short dictation", L.SHORT, open_wait=25, settle=45)
    K.restart()
    K.trial("after the quota was lifted", L.SHORT, must="whole")


def others(P):
    """VOCO's window process and VOCO itself frozen, then held to a share of the time, while the worker is free."""
    for what, pid_of in (("window process", K.web_pid), ("own process", L.voco_pid)):
        for s in P.get("other_freezes", [2, 4.5, 8]):
            p = pid_of()
            K.trial(f"VOCO's {what} frozen for {s} s in the middle", L.LONGER, during=lambda: K.freeze(p, s), at=4, settle=30, tail=2)
            follow(f"VOCO's {what} was frozen for {s} s")
        for part in P.get("other_shares", [.25, .1, .05]):
            p = pid_of(); K.throttle(p, part, 150); time.sleep(1)
            K.trial(f"VOCO's {what} held to {int(part * 100)} % of the time", L.LONGER, open_wait=25, settle=45)
            K.unthrottle(p); time.sleep(2)
            follow(f"VOCO's {what} was held to {int(part * 100)} %", L.SHORT)


PARTS = {"others": others, "frozen": frozen, "killed": killed, "low_priority": low_priority, "share": share, "quota": quota}
def run(P):
    K.watch(); K.restart()   # with its debug log, so the status VOCO shows is in the journal
    if not L.open_terminal(): return
    K.trial("before anything", L.SHORT, must="whole")
    for name in P.get("parts", list(PARTS)):
        if name in P.get("skip", []): continue
        L.log("part", name, "begins")
        try: PARTS[name](P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check(f"the part {name} ran to its end", False, repr(e))
            K.unthrottle(K.worker_pid()); K.idle()
        if not L.me("pgrep -f guest/term.py")[1].strip(): L.close_terminal(); L.open_terminal()
    L.close_terminal()
