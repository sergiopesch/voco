"""Limits on what VOCO may open, start and hold. Parts:
files   a low limit on open files: at start (64, 128, 256), and set on the running VOCO so that nothing more opens,
        then lifted: what it says, whether words are lost, whether it recovers without a restart.
tasks   a limit on processes and threads of VOCO's unit: at start, and set at the present count on the running
        VOCO (no helper, no thread more), then lifted.
memory  VOCO's unit held to less and less memory until the kernel's out-of-memory killer acts on one of its
        processes; who dies, what VOCO says, and whether dictation comes back once the limit is lifted.
orphans VOCO itself killed as the out-of-memory killer does: nothing of it may stay behind, no open microphone,
        and a new start dictates.
Params: parts, files [limits at start], memory [MB steps]."""
import time, traceback
import vmlib as L
from scenarios import starve_kit as K


def follow(label):
    first = K.trial(f"the next dictation after {label}", L.LONGER)
    if first["verdict"] != "whole":
        time.sleep(3); K.trial(f"the second dictation after {label}", L.LONGER, must="whole")


def count(pid):
    out = L.sh(f"ls /proc/{pid}/fd 2>/dev/null | wc -l")[1].strip()
    return int(out) if out.isdigit() else 0
def limit(pid): return L.sh(f"grep 'open files' /proc/{pid}/limits")[1].split()[3:5]


def files(P):
    pid = L.voco_pid(); L.note("open files at rest", f"VOCO {count(pid)} of {limit(pid)}; its window {count(K.web_pid())}; the worker {count(K.worker_pid())}; {L.usage(5)}")
    for n in P.get("files", [64, 128, 256]):
        n0 = len(K.notes()); L.quit_voco(); time.sleep(1.5)
        pid = K.start(props=(f"LimitNOFILE={n}",), seconds=45); time.sleep(8)
        L.q.shot(f"nofile-{n}")
        facts = f"runs={bool(L.voco_pid())} worker={bool(K.worker_pid())} window={bool(K.web_pid())} open={count(L.voco_pid())} shows={K.status()!r} said={K.said(n0)}"
        L.note(f"a start with at most {n} open files", facts + "\n" + K.voco_said(14, "(?i)error|warn|fail|panic|Too many"))
        if L.voco_pid():
            r = K.trial(f"a dictation with at most {n} open files", L.LONGER, open_wait=10)
            K.trial(f"a second dictation with at most {n} open files", L.SHORT, open_wait=10)
            L.note(f"VOCO with at most {n} open files after dictating", f"open={count(L.voco_pid())} shows={K.status()!r}; {r['verdict']}")
        else:
            L.check(f"a VOCO that can't start with {n} open files says why", bool(K.said(n0)), f"{K.said(n0)} | {K.voco_said(10)}")
    K.restart()
    K.trial("after the limit on open files is gone", L.SHORT, must="whole")
    # The running VOCO may open nothing more (the helper that copies each paste needs pipes), then two more, then all again.
    for spare in P.get("spare", [0, 3]):
        pid = L.voco_pid(); have = count(pid); soft, hard = limit(pid)
        L.sh(f"prlimit --pid {pid} --nofile={have + spare}:{hard}; grep 'open files' /proc/{pid}/limits", quiet=False)
        r = K.trial(f"the running VOCO may open {spare} more files ({have} open)", L.LONGER, open_wait=10)
        L.note(f"with {spare} files to spare", f"{r['verdict']}; open now {count(pid)}; {K.voco_said(8, '(?i)error|warn|fail|panic|Too many')}")
        L.sh(f"prlimit --pid {pid} --nofile={soft}:{hard}; grep 'open files' /proc/{pid}/limits", quiet=False)
        follow(f"the limit of {spare} spare files was lifted")
    # Its window's process the same.
    web = K.web_pid(); have = count(web); soft, hard = limit(web)
    L.sh(f"prlimit --pid {web} --nofile={have}:{hard}")
    K.trial(f"VOCO's window process may open no more files ({have} open)", L.LONGER, open_wait=10)
    L.sh(f"prlimit --pid {web} --nofile={soft}:{hard}")
    follow("the window's limit was lifted")


def cgroup():
    pid = L.voco_pid(); path = L.me(f"cut -d: -f3 /proc/{pid}/cgroup")[1].strip()
    return "/sys/fs/cgroup" + path
def tasks_now():
    out = L.sh(f"cat {cgroup()}/pids.current")[1].strip()
    return int(out) if out.isdigit() else 0


def tasks(P):
    K.restart(); now = tasks_now()
    L.note("processes and threads of VOCO's unit at rest", f"{now}; {L.usage(5)}")
    for spare in P.get("spare_tasks", [0, 4]):
        now = tasks_now(); rc, out = L.me(f"systemctl --user set-property --runtime lab-voco.service TasksMax={now + spare}; systemctl --user show lab-voco.service -p TasksMax --value; cat {cgroup()}/pids.max")
        L.log("tasks limit", now + spare, "->", out)
        r = K.trial(f"VOCO's unit may start {spare} more tasks ({now} now)", L.LONGER, open_wait=10)
        L.note(f"with {spare} tasks to spare", f"{r['verdict']}; tasks now {tasks_now()}; {K.voco_said(10, '(?i)error|warn|fail|panic|Resource|spawn')}")
        if L.voco_pid(): L.me("systemctl --user set-property --runtime lab-voco.service TasksMax=infinity")
        follow(f"the limit of {spare} spare tasks was lifted")
    for n in P.get("tasks", [30, 60]):
        n0 = len(K.notes()); L.quit_voco(); time.sleep(1.5)
        K.start(props=(f"TasksMax={n}",), seconds=45); time.sleep(8); L.q.shot(f"tasks-{n}")
        L.note(f"a start with at most {n} tasks", f"runs={bool(L.voco_pid())} worker={bool(K.worker_pid())} window={bool(K.web_pid())} tasks={tasks_now() if L.voco_pid() else 0} shows={K.status()!r} said={K.said(n0)}\n"
               + K.voco_said(12, "(?i)error|warn|fail|panic|Resource|spawn"))
        if L.voco_pid(): K.trial(f"a dictation with at most {n} tasks", L.LONGER, open_wait=10)
        else: L.check(f"a VOCO that can't start with {n} tasks says why", bool(K.said(n0)), f"{K.said(n0)} | {K.voco_said(10)}")
    K.restart()
    K.trial("after the limit on tasks is gone", L.SHORT, must="whole")


def alive():
    p = L.procs(); return {v[0]: (k, v[2]) for k, v in p.items()}   # name -> (pid, MB)
def memory(P):
    """The kernel's own killer inside VOCO's unit. OOMPolicy=continue so that systemd doesn't end the rest with it."""
    K.restart(props=("OOMPolicy=continue", "MemorySwapMax=0")); time.sleep(4)
    K.trial("before any limit on memory", L.LONGER, must="whole")
    cg = cgroup(); before = alive()
    L.sh(f"cat {cg}/memory.current {cg}/memory.events; grep -E '^(anon|file|shmem) ' {cg}/memory.stat", quiet=False)
    L.note("memory of VOCO's unit at rest", f"{int(L.sh(f'cat {cg}/memory.current')[1].strip() or 0) // 1000000} MB in all; {before}")
    for mb in P.get("memory", [1200, 900, 700, 500, 350, 250]):
        n0 = len(K.notes()); rc, out = L.me(f"systemctl --user set-property --runtime lab-voco.service MemoryMax={mb}M; cat {cg}/memory.max", timeout=180)
        time.sleep(6); now = alive(); kills = L.sh(f"grep oom_kill {cg}/memory.events; dmesg | grep -iE 'oom-kill|Killed process' | tail -3 | cut -c1-200")[1]
        gone = [n for n in before if n not in now or now[n][0] != before[n][0]]
        L.note(f"VOCO's unit held to {mb} MB", f"gone or new: {gone or 'none'}; now {now}; shows {K.status()!r}; said {K.said(n0)}; {kills}")
        if not L.voco_pid():
            L.note(f"at {mb} MB VOCO itself is gone", K.voco_said(10)); break
        r = K.trial(f"a dictation with VOCO's unit held to {mb} MB", L.LONGER, open_wait=15, settle=40)
        L.note(f"after dictating at {mb} MB", f"{r['verdict']}; {alive()}; shows {K.status()!r}; {L.sh(f'grep oom_kill {cg}/memory.events')[1]}")
        if not L.voco_pid(): break
        before = alive()
    if L.voco_pid():
        L.me("systemctl --user set-property --runtime lab-voco.service MemoryMax=infinity"); time.sleep(2)
        follow("the limit on memory was lifted")
        L.note("after the limit on memory was lifted", f"{alive()}; shows {K.status()!r}")
    K.restart()
    K.trial("after a fresh start without limits", L.SHORT, must="whole")


def orphans(P):
    """VOCO itself killed with no chance to clean up, at rest and in the middle of a dictation."""
    for when in ("at rest", "while dictating"):
        # KillMode=process: as in a desktop's own scope for an app, systemd ends nothing else when the main process dies.
        K.restart(props=("KillMode=process",)); time.sleep(3); before = alive(); pid = L.voco_pid(); worker = K.worker_pid()
        if when == "while dictating":
            L.toggle(); time.sleep(1); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5)
            live = L.recording(); L.sh(f"kill -9 {pid}"); speech.wait()
        else: live = None; L.sh(f"kill -9 {pid}")
        time.sleep(5); rec = L.recording()
        left = L.me("pgrep -a -f 'stream_worker.py|WebKitWebProcess|WebKitNetworkProcess|xclip' | cut -c1-110")[1]
        L.check(f"VOCO killed {when}: its worker ends with it and the microphone is closed", not rec and "stream_worker" not in left,
                f"was recording={live}; before {before}; worker was {worker}; still recording={rec}; processes left: {left!r}")
        L.me("systemctl --user stop lab-voco 2>/dev/null; pkill -9 -f stream_worker.py; true")
    K.start(); time.sleep(8)
    K.trial("a dictation after VOCO was killed and started again", L.SHORT, must="whole")


PARTS = {"files": files, "tasks": tasks, "memory": memory, "orphans": orphans}
def run(P):
    K.watch(); K.restart()
    if not L.open_terminal(): return
    K.trial("before anything", L.SHORT, must="whole")
    for name in P.get("parts", list(PARTS)):
        L.log("part", name, "begins")
        try: PARTS[name](P)
        except Exception as e:
            traceback.print_exc(); L.check(f"the part {name} ran to its end", False, repr(e)); L.q.shot(f"limits-{name}-exception")
        if not L.voco_pid() or not K.worker_pid(): K.restart()
        if L.me("pgrep -f guest/term.py")[0] != 0: L.close_terminal(); L.open_terminal()
        else: L.q.click(640, 420); time.sleep(.5)
    L.close_terminal()
