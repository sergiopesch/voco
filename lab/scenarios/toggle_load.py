"""The computer is busy for real, where round 2 only froze VOCO by hand: every processor taken by other programs, then all
but one processor switched off with four programs on the last, then a disk that is written without a pause. GNOME's
companion gives VOCO 1.5 s for an answer; after one that came later it lets the shortcut go and takes it again two seconds
later, and a press in between goes to the app. Does VOCO ever answer that late under load? Each call between the two is
timed, and presses and dictations go on meanwhile: none may be lost, none may land in the app, and the words must arrive."""
import time
import vmlib as L
from scenarios import toggle_lib as T


def hogs(n): L.app(f"bash -c 'for i in $(seq {n}); do timeout 400 python3 -c \"while True: pass\" & done; wait'", f"lab-load-{time.time_ns() // 10**6}")
def writes(): L.app("bash -c 'for i in $(seq 200); do dd if=/dev/zero of=/home/tester/lab-fill bs=1M count=400 conv=fsync status=none; done'", f"lab-load-{time.time_ns() // 10**6}")
def processors(n):
    """Leaves n processors on, or all of them. Returns how many run."""
    return L.sh(f"i=0; for c in /sys/devices/system/cpu/cpu[1-9]*/online; do i=$((i+1)); [ $i -lt {n} ] && echo 1 > $c || echo 0 > $c; done; nproc")[1].strip()
def over(): L.me("systemctl --user stop 'lab-load-*'; pkill -f 'while True: pas[s]'; rm -f ~/lab-fill; true"); processors(64); time.sleep(4)


def under(label, P):
    """Presses and dictations while the load lasts, with the companion's calls timed."""
    L.sh("uptime", quiet=False); zero, before, m = T.wall(), L.terminal_text(), T.mark(); n = P.get("presses", 14)
    for _ in range(n): T.press(.05); time.sleep(1.3)
    time.sleep(2); c = T.tally(T.quiet(m, 3.0, 40)); letters = T.new_text(before).lower().count("x") if T.MOD else 0; rec = L.recording()
    L.check(f"{label}: {n} presses 1.3 s apart all reach VOCO, none reaches the app", T.reached(c) == n and not letters and not T.unhanded(c), f"letters={letters} {T.line(c)}")
    if rec: T.press(); L.wait("the microphone to close", lambda: not L.recording(), 25, .5)
    time.sleep(3); rows, told = [], []
    for i in range(P.get("dictations", 3)):
        before, m, t = L.terminal_text(), T.mark(), T.wall(); T.press(); live = bool(L.wait("the microphone", L.recording, 15, .2)); L.say(L.LONGER, gap=0); time.sleep(.5); T.press(); closed = bool(L.wait("the microphone to close", lambda: not L.recording(), 20, .3))
        got = L.settle(L.terminal_text, before, 60, 4)[len(before):]; c = T.tally(T.quiet(m, 2.0, 40)); rows.append((live, closed, T.reached(c), round(L.wer(L.reference(L.LONGER), got), 2), T.leak(got, True))); told.append([s[:120] for s in T.told(t)])
        if L.recording(): T.press(); time.sleep(4)
        time.sleep(2.5)
    L.check(f"{label}: dictations start, stop and arrive, or VOCO says why not", all(a and b and k == 2 and (e <= .34 or said) and not x for (a, b, k, e, x), said in zip(rows, told)), f"(started, stopped, presses that reached VOCO, wer, a key among the words): {rows}; told: {told}")
    if T.companion():
        calls, grabs = T.bus_calls(zero); late = sum(v[2] + v[3] for v in calls.values() if isinstance(v, list))
        L.note(f"{label}: the companion's calls: {{call: [how many, slowest ms, later than 1.5 s, unanswered]}}", calls); return {"label": label, "late": late, "grabs": grabs, "slowest": max((v[1] for v in calls.values() if isinstance(v, list)), default=0)}


def run(P):
    if not T.trace_on() or not L.open_terminal(): return
    since = L.now(); cpus = L.LAB.get("cpus", 4); seen = []; T.notes_on()
    if T.companion(): T.bus_on()
    loads = {"every processor busy twice over": (lambda: hogs(cpus * 2)), "one processor left, and four busy programs": (lambda: (processors(1), hogs(4))),
             "the disk written without a pause": writes}
    try:
        for label, begin in loads.items():
            if label in P.get("skip", []): continue
            begin(); time.sleep(6)
            try: seen.append(under(label, P))
            finally: over()
    finally: over(); T.companion() and T.bus_off()
    seen = [s for s in seen if s]
    if seen:
        L.check("under load VOCO always answers GNOME's companion within its 1.5 s, so the shortcut is never let go", not any(s["late"] or s["grabs"] for s in seen), seen)
    who = T.people(); L.check("load: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1, who)
    L.check("load: nothing crashed", not L.crashes(since), L.crashes(since)); T.one_dictation("load: the next dictation is whole"); L.close_terminal()
