"""The kernel's out-of-memory killer, aimed at one of VOCO's processes at a time, with VOCO started by the desktop
at login as a person has it (the computer is restarted for that, so VOCO runs in the desktop's own unit with the
desktop's own rules for a unit that loses a process to the killer). The killer is the real one: the process is
marked as the first to go, and the kernel is asked to free memory now (SysRq f).
After each: who is gone, did VOCO itself survive, what did it say, is the microphone closed, does the next
dictation work without the person starting anything.
Params: targets [[process, "at rest"|"dictating"], ...]."""
import time
import vmlib as L
from scenarios import starve_kit as K

TARGETS = [["worker", "at rest"], ["worker", "dictating"], ["window", "at rest"], ["window", "dictating"], ["voco", "dictating"]]


def pid_of(what): return {"worker": K.worker_pid, "window": K.web_pid, "voco": L.voco_pid}[what]()
def kill(pid):
    L.sh(f"echo 1000 > /proc/{pid}/oom_score_adj && echo f > /proc/sysrq-trigger; sleep 1.5; dmesg | grep -E 'Out of memory|Killed process|oom_reaper' | tail -2 | cut -c1-200", quiet=False)


def login():
    """VOCO as the desktop starts it at login."""
    L.close_terminal(); L.restart(); pid = L.ready(120); time.sleep(10); K.watch()
    unit = K.unit_of(pid) if pid else ""
    policy = L.me(f"systemctl --user show {unit} -p OOMPolicy -p KillMode -p Restart -p Type 2>&1 | tr '\\n' ' '")[1] if unit else ""
    L.note("VOCO after a login", f"runs in {unit!r}: {policy}")
    return pid, unit


def run(P):
    pid, unit = login()
    if not pid: return L.check("VOCO runs after a login", False, L.voco_log(20))
    if not L.open_terminal(): return
    K.trial("after a login, before anything", L.SHORT, must="whole")
    for what, when in P.get("targets", TARGETS):
        label = f"the kernel's killer takes VOCO's {what} {when}"
        if not L.voco_pid() or K.unit_of(L.voco_pid()) != unit:
            pid, unit = login()
            if not pid or not L.open_terminal(): return L.check("VOCO runs after a login", False, L.voco_log(20))
        pid = L.voco_pid(); target = pid_of(what); n0 = len(K.notes())
        if not target: L.note(label, f"no such process: {L.procs()}"); continue
        if when == "dictating":
            r = K.trial(label, L.LONGER, during=lambda: kill(target), at=6, quiet=True)
            L.note(f"{label}: that dictation", f"{r['verdict']}; said {r['said']}")
        else: kill(target)
        time.sleep(5); now = L.voco_pid(); rec = L.recording()
        state = L.me(f"systemctl --user show {unit} -p ActiveState -p SubState -p Result 2>&1 | tr '\\n' ' '; journalctl --user -b --no-pager -o cat -u {unit} 2>/dev/null | grep -iE 'oom|killed|Stopp|Failed' | tail -4 | cut -c1-200")[1]
        facts = f"killed {what} {target}; VOCO was {pid}, is {now or 'gone'}; recording={rec}; said {K.said(n0)}; unit: {state}; processes now {L.procs()}"
        if what == "voco":
            left = L.me("pgrep -a -f 'stream_worker.py|WebKitWebProcess' | cut -c1-100")[1]
            L.check(f"{label}: nothing of VOCO stays behind and the microphone is closed", not rec and "stream_worker" not in left, f"{facts}; left: {left!r}")
            continue
        L.check(f"{label}: VOCO itself stays", now == pid, facts)
        L.check(f"{label}: the microphone is closed", not rec, facts)
        if now != pid:
            L.q.shot(f"oom-{what}-{when.replace(' ', '-')}"); continue
        first = K.trial(f"the next dictation after {label}", L.LONGER, open_wait=15, settle=35)
        if first["verdict"] != "whole":
            time.sleep(3); K.trial(f"the second dictation after {label}", L.LONGER, must="whole")
    L.close_terminal()
