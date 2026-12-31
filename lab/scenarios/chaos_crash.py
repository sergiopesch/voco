"""What a real crash costs the person, by the clock: VOCO, its speech worker or its window's process ends with a signal
that writes a core dump, as a fault of its own does. The kernel keeps a dying process, its open microphone and its lock
until the dump is read, 9 to 38 s in the rounds before; VOCO now asks for no dump. What must hold, every time: no dump
of any VOCO process, the microphone released at once, the first start after it works and says where the words are, no
dictation lost to a dead worker, the shortcut back within seconds, and no crash window over the person's app. Tried with
systemd-coredump, on Ubuntu with Apport in its own place, and with a plain core file, which is Debian's default."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)
PATTERN = "/proc/sys/kernel/core_pattern"


def limits(label):
    """VOCO and every process of its own must run with the limit that stops a dump, also one without memory limits of its own."""
    C.dictate(L.SHORT); found = C.probe("limits") or {}   # just after a paste, so that a clipboard helper is there too
    L.check(f"{label}: VOCO and each process of its own allow no core dump", bool(found) and all(soft == "1" for soft, _ in found.values()) and {"voco", "worker", "web"} <= {k.split()[0] for k in found}, str(found))


def voco(label, s="ABRT"):
    """VOCO crashes six seconds into a sentence; the person types a letter, opens VOCO again and dictates."""
    name = f"{label}: voco {s} while it hears"; before, ids, n, t = L.terminal_text(), C.ids(), C.mark(), L.now(); opened = C.begin(20)
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(6); pid = C.main(); typed = L.terminal_text()[len(before):]
    t0 = time.monotonic(); watch = C.Later(C.crash, pid, s, 120); time.sleep(1.2); letter = C.typed_letter(); tries, new = [], None
    while time.monotonic() - t0 < 120 and not new:
        C.start(ready=False); time.sleep(2.4); new = C.newer(pid); tries.append(round(time.monotonic() - t0, 1)); time.sleep(0 if new else 1.5)
    r = watch.get() or {}; speech.wait(); L.ready(60); L.wait("word of the kept dictation", lambda: C.saved(n), 12, 1); time.sleep(2)
    L.check(f"{name}: the microphone is released within 2 s", r.get("microphone") is not None and r["microphone"] <= 2, str(r))
    L.check(f"{name}: nothing of it is left", r.get("gone") is not None and not r.get("children left"), str(r))
    L.check(f"{name}: the first start after it, some 2 s later, brings VOCO up", bool(new) and len(tries) == 1, f"looked at {tries} s after the crash, the last one found a new VOCO={bool(new)}; told={C.since(n)}")
    L.check(f"{name}: the keyboard types lower case", letter == "a", repr(letter))
    kept = C.kept_since(ids)
    L.check(f"{name}: the next start has the words in Review and says so once", C.covers(kept, typed, REF) and C.saved(n) == 1, f"typed={typed!r}; Review={kept!r}; told={C.since(n)}")
    got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: the first dictation after it arrives", opened is not None and shut and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}")
    left = C.dumps(t); L.check(f"{name}: the system keeps no dump and no report", not left, str(left))


def worker(label, s="ABRT"):
    """The speech worker crashes while VOCO is idle, and the person dictates a sentence a second later, up to four times."""
    name = f"{label}: worker {s} at rest"; w, n, t = C.kids("worker"), C.mark(), L.now()
    if not w: return L.check(f"{name}: a worker to end", False, str(C.ps()))
    t0 = time.monotonic(); watch = C.Later(C.crash, w[0], s, 100); time.sleep(1); tries = []
    for _ in range(4):
        at, m = round(time.monotonic() - t0, 1), C.mark(); got, opened, shut = C.dictate(L.LONGER, 12); e = L.wer(REF, got)
        if L.recording(): L.toggle(); C.closed()
        tries.append({"pressed after s": at, "microphone after s": opened, "wer": round(e, 2), "told": C.since(m)})
        if e <= .34: break
    r = watch.get() or {}; left = C.dumps(t)
    L.check(f"{name}: the first dictation after it arrives", len(tries) == 1 and tries[0]["wer"] <= .34, f"{len(tries)} dictations: {tries}; the worker: {r}; told={C.since(n)}")
    L.check(f"{name}: the system keeps no dump and no report", not left, str(left))


def web(label, s="ABRT"):
    """The window's process crashes while VOCO is idle, and the person presses the shortcut a second later, every four seconds."""
    name = f"{label}: web process {s} at rest"; C.stop_all(); C.start(); old, n, before, t = C.kids("web"), C.mark(), L.terminal_text(), L.now()
    if not old: return L.check(f"{name}: a process to end", False, str(C.ps()))
    t0 = time.monotonic(); watch = C.Later(C.crash, old[0], s, 100); time.sleep(1); presses, live = 0, False
    while time.monotonic() - t0 < 100 and not live:
        L.toggle(); presses += 1; live = bool(L.wait("the microphone", L.recording, 4, .3))
    took = round(time.monotonic() - t0, 1); r = watch.get() or {}; got = ""
    if live: time.sleep(.5); L.say(L.SHORT); time.sleep(.7); L.toggle(); got = C.arrived(before); C.closed()
    L.check(f"{name}: the shortcut starts a dictation within 7 s", live and took <= 7, f"{presses} presses, the microphone opened after {took if live else None} s; the process: {r}; told={C.since(n)}; got={got!r}")
    L.note(f"{name}: did the first press do it", f"{live and presses == 1}")
    left = C.dumps(t); L.check(f"{name}: the system keeps no dump and no report", not left, str(left))


def look(label):
    """What the desktop shows the person after a crash of VOCO, and whether that takes the keyboard from their app."""
    C.dialogs(True); C.dismiss(); time.sleep(1); n, pid, t = C.mark(), C.main(), L.now(); before = L.terminal_text(); r = C.crash(pid, "ABRT", 120)
    shown = L.wait("a crash window", lambda: L.me("pgrep -af '[a]pport-gtk|[g]nome-abrt|[d]rkonqi --'")[1].strip(), 25, 2); time.sleep(2); L.q.shot("crash-as-the-person-sees-it")
    L.q.chord("a"); time.sleep(.7); after = L.terminal_text()[len(before):]
    L.check(f"{label}: after a crash of VOCO no window takes the keyboard from the person's app", after == "a" and not shown, f"processes={shown!r}; a letter typed then arrived in the app as {after!r}; the screen={L.screen_words()[:400]!r}; told={C.since(n)}; kept by the system={C.dumps(t)}; {r}")
    C.dialogs(False); C.dismiss(); C.stop_all(); C.start()


def plain():
    """Debian without a crash collector writes a file named core where the program runs: none may appear in the person's home."""
    shipped = L.sh(f"cat {PATTERN}")[1]; L.sh(f"echo core > {PATTERN}", quiet=False); t = L.now(); C.stop_all(); C.start()
    try:
        for kind in ("worker", "voco"):
            pid = C.main() if kind == "voco" else (C.kids("worker") or [None])[0]; r = C.crash(pid, "ABRT", 60); time.sleep(1); left = C.dumps(t)
            L.check(f"a plain core file: {kind} ABRT leaves none", not left and r.get("gone") is not None, f"{left} {r}")
    finally: L.sh(f"echo '{shipped}' > {PATTERN}"); L.me("rm -f ~/core ~/core.*"); C.stop_all(); C.start()


def developer():
    """VOCO_DEV_CORE_DUMPS=1 keeps dumps for a developer, and a hard limit of 0 set by an administrator can't be raised: VOCO must still start."""
    C.stop_all(); C.start(env="-E VOCO_DEV_CORE_DUMPS=1"); t = L.now(); before = C.probe("limits"); r = C.crash(C.main(), "ABRT", 120); L.wait("the dump", lambda: C.dumps(t), 60, 2)
    L.note("VOCO_DEV_CORE_DUMPS=1: a crash is kept", f"{C.dumps(t)}; limits={before}; {r}")
    C.stop_all(); n = C.mark(); C.start(more="-p LimitCORE=0"); found = C.probe("limits"); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check("a hard core limit of 0: VOCO starts and dictates", opened is not None and L.good(L.reference(L.SHORT), got), f"limits={found} got={got!r} told={C.since(n)}")
    r = C.crash(C.main(), "ABRT", 120); L.note("a hard core limit of 0: a crash at rest", f"{r}; kept by the system={C.dumps(t)[-2:]}"); C.stop_all(); C.start()


def rounds(label, times, webs):
    for i in range(times):
        C.step(f"{label}: voco #{i + 1}", voco, label, ["ABRT", "SEGV"][i % 2])
        C.step(f"{label}: worker #{i + 1}", worker, label, ["ABRT", "SEGV"][i % 2])
        if i < webs: C.step(f"{label}: web #{i + 1}", web, label, ["ABRT", "SEGV"][i % 2])


def run(P):
    since = L.now(); C.setup(); L.sh(f"cat {PATTERN}; sysctl kernel.core_pipe_limit", quiet=False)
    if not L.open_terminal(): return
    C.stop_all(); C.start(); C.step("the core limits", limits, "systemd-coredump"); rounds("systemd-coredump", P.get("times", 3), P.get("webs", 2))
    if P.get("developer"): C.step("a developer's dumps and a hard limit", developer)
    if P.get("plain"): C.step("a plain core file", plain)
    if L.FAMILY == "ubuntu" and P.get("apport", True):
        # The lab replaced Ubuntu's own handler with systemd-coredump; a person's Ubuntu has Apport.
        L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get install -y apport-core-dump-handler 2>&1 | tail -4; systemctl enable apport 2>/dev/null; systemctl restart apport; sleep 1", timeout=400, quiet=False)
        if "apport" in L.sh(f"cat {PATTERN}", quiet=False)[1]: rounds("Apport", 2, 1); C.step("what the person sees", look, "Apport")
        else: L.note("Apport", "it could not be put back, so only systemd-coredump was measured")
        L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get install -y systemd-coredump 2>&1 | tail -2; systemctl disable --now apport 2>/dev/null; sysctl --system >/dev/null 2>&1; cat " + PATTERN, timeout=400, quiet=False)
    else: C.step("what the person sees", look, "systemd-coredump")
    C.finish("chaos_crash", since)
