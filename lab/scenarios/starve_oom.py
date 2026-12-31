"""The kernel's out-of-memory killer, aimed at one of VOCO's processes at a time, with VOCO started by the desktop as
a person has it: at login, and by a click on its launcher. The killer is the real one: the process is marked as the
first to go, and the kernel is asked to free memory now (SysRq f).
What must hold: VOCO itself stays, says what happened, closes the microphone, and the next dictation works.
Round 1 showed on Fedora 44 GNOME that VOCO is gone each time, without a word: GNOME puts it in a scope of its own and
systemd's OOMPolicy=stop ends the whole scope. So this also tries the cure on the same computer: drop-in files that say
OOMPolicy=continue for exactly those units, then the same kills again. If only the drop-in changes the outcome, the
cause is proven and the cure works.
Params: shipped, cured [[process, "at rest"|"dictating"], ...]; launcher (true: also as started from the launcher)."""
import shlex, time
import vmlib as L
from scenarios import starve_kit as K

SHIPPED = [["worker", "at rest"], ["window", "at rest"], ["worker", "dictating"]]
CURED = [["worker", "at rest"], ["worker", "at rest"], ["window", "at rest"], ["worker", "dictating"], ["window", "dictating"], ["worker", "at rest"]]
# The units a desktop gives VOCO: GNOME's scopes (login entry, launcher), and systemd's units for KDE (start-up entry, launcher).
UNITS = ["app-gnome-voco\\x2dlogin-.scope", "app-gnome-VOCO-.scope", "app-voco\\x2dlogin@autostart.service", "app-VOCO@.service", "app-VOCO-.scope"]


def pid_of(what): return {"worker": K.worker_pid, "window": K.web_pid, "voco": L.voco_pid}[what]()
def kill(pid):
    L.sh(f"echo 1000 > /proc/{pid}/oom_score_adj && echo f > /proc/sysrq-trigger; sleep 1.5; dmesg | grep -E 'Out of memory|Killed process|oom_reaper' | tail -2 | cut -c1-200", quiet=False)


def facts(how):
    """The unit VOCO really runs in, and what that unit does when the killer takes one of its processes."""
    pid = L.voco_pid(); unit = K.unit_of(pid) if pid else ""
    policy = L.me(f"systemctl --user show {shlex.quote(unit)} -p OOMPolicy -p KillMode -p Restart -p ExitType -p DropInPaths 2>&1 | tr '\\n' ' '")[1] if unit else ""
    if unit.startswith("session-"): policy = L.sh(f"systemctl show {shlex.quote(unit)} -p OOMPolicy | tr '\\n' ' '")[1]
    L.note(f"VOCO {how}", f"process {pid} runs in {unit!r}: {policy}"); return pid, unit


def login(how):
    """VOCO as the desktop starts it at login."""
    L.close_terminal(); L.restart(); pid = L.ready(120); time.sleep(10); K.watch()
    return facts(how) if pid else (None, "")


def click():
    """VOCO as a click on its launcher starts it: the desktop's own search, its name, Enter."""
    L.quit_voco(); time.sleep(2); L.q.chord("meta_l"); time.sleep(3); L.q.type("voco"); time.sleep(4); L.q.shot("launcher"); L.q.chord("ret")
    pid = L.ready(60); time.sleep(8)
    if not pid: L.q.chord("esc"); L.q.chord("esc"); L.note("VOCO from the launcher", "the search didn't start it: " + L.screen_words()[:300]); return None, ""
    return facts("from its launcher")


def one(label, what, when, pid, unit):
    """One kill. True when VOCO itself is still there afterwards."""
    target = pid_of(what); n0 = len(K.notes()); since = L.sh("date '+%Y-%m-%d %H:%M:%S'")[1].strip()
    if not target: L.note(label, f"no such process: {L.procs()}"); return bool(L.voco_pid())
    if when == "dictating":
        # Not K.trial: that starts VOCO again when it is gone, and here its absence is the question.
        before = L.terminal_text(); L.toggle(); time.sleep(1); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(6)
        kill(target); speech.wait(); time.sleep(3); got = L.settle(L.terminal_text, before)[len(before):]
        L.note(f"{label}: what arrived", f"the microphone was open={live}; {got!r}; clipboard {K.clipboard()!r}")
    else: kill(target)
    time.sleep(6); now = L.voco_pid(); rec = L.recording(); told = list(dict.fromkeys(K.said(n0)))
    log = L.me(f"journalctl --user --no-pager -o cat --since {shlex.quote(since)} 2>/dev/null | grep -iE 'voco.*(oom|killed|failed|stopp)' | head -4 | cut -c1-220")[1]
    f = f"killed {what} {target}; VOCO was {pid}, is {now or 'gone'}; told {told}; systemd: {log!r}; worker now {K.worker_pid() or 'none'}, window {K.web_pid() or 'none'}"
    L.check(f"{label}: VOCO itself stays", now == pid, f)
    L.check(f"{label}: the microphone is closed", not rec, f)
    if when == "dictating": L.check(f"{label}: the person is told", bool(told), f)
    if rec: L.toggle(); time.sleep(4)
    if now != pid: L.q.shot("oom-" + label.replace(" ", "-")[:50]); return False
    return True


def series(name, targets, how):
    pid, unit = login(how)
    if not pid: L.check(f"{name}: VOCO runs after a login", False, L.voco_log(20)); return
    if not L.open_terminal(): return
    K.trial(f"{name}: after a login, before anything", L.SHORT, must="whole")
    for i, (what, when) in enumerate(targets):
        label = f"{name} {i + 1}: the kernel's killer takes VOCO's {what} {when}"
        if not pid:
            pid, unit = login(how + ", again")
            if not pid or not L.open_terminal(): return
        if one(label, what, when, pid, unit):
            first = K.trial(f"{label}: the next dictation", L.LONGER, open_wait=15, settle=35)
            if first["verdict"] != "whole": time.sleep(3); K.trial(f"{label}: the second dictation", L.LONGER, must="whole")
            pid = L.voco_pid()
        else: pid = None


def from_launcher(name):
    pid, unit = click()
    if pid: one(f"{name}: started from the launcher, the kernel's killer takes VOCO's worker at rest", "worker", "at rest", pid, unit)


def run(P):
    series("as shipped", P.get("shipped", SHIPPED), "at login, as shipped")
    if P.get("launcher", True): from_launcher("as shipped")
    if P.get("cured", CURED):
        for u in UNITS:
            d = shlex.quote(f"/etc/systemd/user/{u}.d"); kind = "Service" if u.endswith("service") else "Scope"
            L.sh(f"mkdir -p {d} && printf '[{kind}]\\nOOMPolicy=continue\\n' > {d}/lab.conf")
        L.sh("ls -d /etc/systemd/user/app-*.d", quiet=False)
        series("with OOMPolicy=continue", P.get("cured", CURED), "at login, with the drop-in")
        if P.get("launcher", True): from_launcher("with OOMPolicy=continue")
        L.sh("rm -rf /etc/systemd/user/app-*.d"); L.me("systemctl --user daemon-reload")
    if not L.voco_pid(): L.quit_voco(); K.start(); time.sleep(6)
    L.close_terminal()
