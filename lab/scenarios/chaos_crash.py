"""What a real crash costs the person, by the clock: VOCO, its speech worker or its window's process ends with a signal
that writes a core dump, as a fault of its own does. The kernel keeps a dying process, its open microphone and its lock
until the dump is written. How long is the microphone open, when can VOCO start again, how many dictations are lost,
and what is the person told? The same crash again with no memory in the dump (/proc/PID/coredump_filter 0) and with a
handler that reads nothing shows whether the dump is the cause. On Ubuntu, Apport is put back in its own place too."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)
PATTERN = "/proc/sys/kernel/core_pattern"


def lean(pid, on):
    """With on, the process's core dump holds none of its memory, as it would if VOCO asked for that as it starts."""
    if on: L.me(f"echo 0 > /proc/{pid}/coredump_filter; cat /proc/{pid}/coredump_filter", quiet=False)


def voco(label, s="ABRT", small=False):
    """VOCO crashes six seconds into a sentence; the person types a letter and starts VOCO again until one comes up."""
    name = f"{label}: voco {s} while it hears"; before, ids, n = L.terminal_text(), C.ids(), C.mark(); opened = C.begin(20)
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(6); pid = C.main(); lean(pid, small); typed = L.terminal_text()[len(before):]
    t0 = time.monotonic(); watch = C.Later(C.crash, pid, s, 120); time.sleep(2.5); letter = C.typed_letter(); tries, new = [], None
    while time.monotonic() - t0 < 120 and not new:
        C.start(ready=False); time.sleep(2.4); new = C.newer(pid); tries.append(round(time.monotonic() - t0, 1)); time.sleep(0 if new else 1.5)
    r = watch.get() or {}; speech.wait(); notes = C.since(n)
    L.check(f"{name}: the microphone is released within 2 s", r.get("microphone") is not None and r["microphone"] <= 2, str(r))
    L.check(f"{name}: nothing of it is left", r.get("gone") is not None and not r.get("children left"), str(r))
    L.check(f"{name}: the first start after it, some 4 s later, brings VOCO up", bool(new) and len(tries) == 1, f"looked at {tries} s after the crash, the last one found a new VOCO={bool(new)}; the starts before it did nothing; told={notes}")
    L.check(f"{name}: the keyboard types lower case", letter == "a", repr(letter))
    L.ready(60); time.sleep(6); kept = C.kept_since(ids)
    L.check(f"{name}: the next start has the words in Review", bool(kept) and C.head(REF, kept) <= .34 and len(L.words(kept)) >= len(L.words(typed)) - 3, f"typed={typed!r}; Review={kept!r}")
    L.note(f"{name}: reports and dumps", f"{C.reports()} {L.crashes()[-1:]}")


def worker(label, s="ABRT", small=False):
    """The speech worker crashes while VOCO is idle, and the person dictates a sentence a second later, up to four times."""
    name = f"{label}: worker {s} at rest"; w = C.kids("worker"); n = C.mark()
    if not w: return L.check(f"{name}: a worker to end", False, str(C.ps()))
    lean(w[0], small); t0 = time.monotonic(); watch = C.Later(C.crash, w[0], s, 100); time.sleep(1); tries = []
    for _ in range(4):
        at, m = round(time.monotonic() - t0, 1), C.mark(); got, opened, shut = C.dictate(L.LONGER, 12); e = L.wer(REF, got)
        if L.recording(): L.toggle(); C.closed()
        tries.append({"pressed after s": at, "microphone after s": opened, "wer": round(e, 2), "told": C.since(m)})
        if e <= .34: break
    r = watch.get() or {}
    L.check(f"{name}: the first dictation after it arrives", len(tries) == 1 and tries[0]["wer"] <= .34, f"{len(tries)} dictations: {tries}; the worker: {r}; told={C.since(n)}")
    L.log(L.perf_events("speech_worker_failed|\"op\":\"start\"|dictation_interrupted", 8))


def web(label, s="ABRT", small=False):
    """The window's process crashes while VOCO is idle, and the person presses the shortcut a second later, every four seconds."""
    name = f"{label}: web process {s} at rest"; C.stop_all(); C.start(); old, n, before = C.kids("web"), C.mark(), L.terminal_text()
    if not old: return L.check(f"{name}: a process to end", False, str(C.ps()))
    lean(old[0], small); t0 = time.monotonic(); watch = C.Later(C.crash, old[0], s, 100); time.sleep(1); presses, live = 0, False
    while time.monotonic() - t0 < 100 and not live:
        L.toggle(); presses += 1; live = bool(L.wait("the microphone", L.recording, 4, .3))
    took = round(time.monotonic() - t0, 1); r = watch.get() or {}; got = ""
    if live: time.sleep(.5); L.say(L.SHORT); time.sleep(.7); L.toggle(); got = C.arrived(before); C.closed()
    L.check(f"{name}: the shortcut starts a dictation within 5 s", live and took <= 5, f"{presses} presses, the microphone opened after {took if live else None} s; the process: {r}; told={C.since(n)}; got={got!r}")
    C.stop_all(); C.start()


def look():
    """What the desktop shows the person after a crash of VOCO, and whether that takes the keyboard from their app."""
    C.dialogs(True); C.dismiss(); time.sleep(1); n, pid = C.mark(), C.main(); before = L.terminal_text(); r = C.crash(pid, "ABRT", 120)
    shown = L.wait("a crash window", lambda: L.me("pgrep -af '[a]pport-gtk|[g]nome-abrt'")[1].strip(), 60, 2); time.sleep(5); L.q.shot("crash-as-the-person-sees-it")
    L.q.chord("a"); time.sleep(.7); after = L.terminal_text()[len(before):]
    L.note("what the desktop shows after a crash of VOCO", f"processes={shown!r}; words on the screen={L.screen_words()[:500]!r}; notifications={C.since(n)}; a letter typed then arrived in the app as {after!r}; reports={C.reports()}; {r}")
    C.dialogs(False); C.dismiss(); C.stop_all(); C.start()


def run(P):
    since = L.now(); C.setup(); shipped = L.sh(f"cat {PATTERN}; sysctl kernel.core_pipe_limit", quiet=False)[1].splitlines()[0]
    if not L.open_terminal(): return
    C.stop_all(); C.start(); times = P.get("times", 3); label = "systemd-coredump"
    for i in range(times):
        C.step(f"{label}: voco #{i + 1}", voco, label, ["ABRT", "SEGV"][i % 2])
        C.step(f"{label}: worker #{i + 1}", worker, label, ["ABRT", "SEGV"][i % 2])
        if i < 2: C.step(f"{label}: web #{i + 1}", web, label, ["ABRT", "SEGV"][i % 2])
    label = "no memory in the dump"
    for f in (voco, worker, web): C.step(f"{label}: {f.__name__}", f, label, "ABRT", True)
    L.sh(f"echo '|/bin/false' > {PATTERN}; cat {PATTERN}", quiet=False); label = "a handler that reads nothing"
    for f in (voco, worker): C.step(f"{label}: {f.__name__}", f, label)
    L.sh(f"echo '{shipped}' > {PATTERN}; cat {PATTERN}", quiet=False)
    if L.FAMILY == "ubuntu" and P.get("apport", True):
        # The lab replaced Ubuntu's own handler with systemd-coredump; a person's Ubuntu has Apport.
        L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get install -y apport-core-dump-handler 2>&1 | tail -4; systemctl enable apport 2>/dev/null; systemctl restart apport; sleep 1", timeout=400, quiet=False)
        if "apport" in L.sh(f"cat {PATTERN}", quiet=False)[1]:
            label = "Apport"
            for i in range(2): C.step(f"{label}: voco #{i + 1}", voco, label, ["ABRT", "SEGV"][i]); C.step(f"{label}: worker #{i + 1}", worker, label, ["ABRT", "SEGV"][i])
            C.step(f"{label}: web", web, label)
        else: L.note("Apport", "it could not be put back, so only systemd-coredump was measured")
    C.step("what the person sees", look)
    if L.FAMILY == "ubuntu": L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get install -y systemd-coredump 2>&1 | tail -2; systemctl disable --now apport 2>/dev/null; sysctl --system >/dev/null 2>&1; cat " + PATTERN, timeout=400, quiet=False)
    C.finish("chaos_crash", since)
