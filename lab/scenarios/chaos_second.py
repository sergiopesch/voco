"""Opening VOCO again while one runs: healthy, frozen, with its window frozen, killed while the second start waits, just
starting, or just asked to quit. What must hold: a healthy VOCO takes the request and the second start ends with 0; one
that doesn't answer is named within some seconds, on the desktop too, with exit status 1; when the first VOCO is gone the
second becomes VOCO; and however many starts race, one VOCO runs and dictates."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False


def works(name, wait_=15):
    got, opened, shut = C.dictate(L.SHORT, wait_); all_ = C.ps(); vocos = [p["pid"] for p in all_ if p["kind"] == "voco" and " --" not in p["args"]]; workers = [p["pid"] for p in all_ if p["kind"] == "worker"]
    L.check(f"{name}: one VOCO with one worker runs, and it dictates", len(vocos) == 1 and len(workers) == 1 and opened is not None and shut and L.good(L.reference(L.SHORT), got), f"VOCOs={vocos} workers={workers} microphone after {opened}s got={got!r}")


def healthy():
    pid, n = C.main(), C.mark(); r = C.second(); time.sleep(2); L.q.shot("second-start")
    L.check("a second start beside a healthy VOCO ends with 0 at once", r["rc"] == 0 and r["after s"] <= 2 and C.main() == pid, f"{r}; told={C.since(n)}")
    L.q.chord("esc"); time.sleep(1); C.target(); works("after a second start beside a healthy VOCO")


def unanswered(kind):
    """VOCO, or only its window's process, is frozen while the person opens VOCO again; then it goes on."""
    name = f"{'VOCO' if kind == 'voco' else 'its window'} frozen, VOCO opened again"; pid, n = C.main(), C.mark(); p = pid if kind == "voco" else C.one("web"); C.sig(p, "STOP"); time.sleep(.5)
    r = C.second(20); told = L.wait("the notice", lambda: C.said(n, "could not start"), 4, .5); L.q.shot(f"second-start-{kind}-frozen")
    cli = L.me("S=$(date +%s%N); timeout 20 voco --toggle 2>&1 | tail -2 | cut -c1-300; echo rc=${PIPESTATUS[0]} after $(( ($(date +%s%N) - S) / 1000000 )) ms")[1]
    L.check(f"{name}: the second start ends with 1 within 8 s and says that VOCO doesn't answer", r["rc"] == 1 and r["after s"] <= 8 and "doesn't answer" in r["said"], str(r))
    L.check(f"{name}: the desktop shows it too", bool(told) and C.said(n, "doesn't answer"), str(C.since(n)))
    L.note(f"{name}: what voco --toggle says meanwhile", cli); C.sig(p, "CONT"); time.sleep(4)
    if L.recording(): L.toggle(); C.closed()
    L.check(f"{name}: it is the same VOCO afterwards", C.main() == pid, str(C.ps())[:600]); L.q.chord("esc"); C.target(); works(f"{name}, then it goes on")


def killed_waiting(after_):
    """The frozen VOCO dies while the second start waits for it: that start must take over."""
    name = f"VOCO frozen, opened again, and killed {after_} s later"; pid = C.main(); C.sig(pid, "STOP"); time.sleep(.3)
    w = C.Later(C.second, 9); time.sleep(after_); C.sig(pid, "KILL"); r = w.get(40); new = C.newer(pid); L.ready(60); time.sleep(6)
    L.check(f"{name}: the second start becomes VOCO", bool(new) and (r or {}).get("rc") is None, f"new={new} {r}"); L.q.chord("esc"); C.target(); works(name)


def race(count, pause):
    """Several starts at once, as an autostart and an impatient person make them; pause seconds between them."""
    name = f"{count} starts {pause} s apart"; C.stop_all(); n = C.mark(); jobs = []
    for i in range(count): jobs.append(C.Later(C.second, 12)); time.sleep(pause)
    ends = [j.get(60) for j in jobs]; L.ready(60); time.sleep(5); rcs = [(e or {}).get("rc") for e in ends]
    L.check(f"{name}: one becomes VOCO and the others end with 0", rcs.count(None) == 1 and all(rc in (None, 0) for rc in rcs), f"{ends}; told={C.since(n)}"); L.q.chord("esc"); C.target(); works(name)


def after_quit(pause):
    """The person quits VOCO and opens it again at once."""
    name = f"opened {pause} s after it was asked to quit"; old = C.main(); n = C.mark(); L.me(f"kill -TERM {old}; sleep {pause}"); r = C.second(8); new = C.newer(old); L.ready(60); time.sleep(5)
    L.check(f"{name}: the new start becomes VOCO", bool(new) and r["rc"] is None, f"{r}; told={C.since(n)}"); L.q.chord("esc"); C.target(); works(name)


def run(P):
    since = L.now(); C.setup()
    if not L.open_terminal(): return
    C.stop_all(); C.start(); C.step("a second start beside a healthy VOCO", healthy)
    for k in ("voco", "web"): C.step(f"a second start, {k} frozen", unanswered, k)
    for d in P.get("killed", [1, 3]): C.step(f"killed while the second start waits, {d} s", killed_waiting, d)
    for count, pause in P.get("races", [[2, 0], [3, .2], [4, .05], [2, 1.0]]): C.step(f"{count} starts {pause} s apart", race, count, pause)
    for d in P.get("quits", [0, .2]): C.step(f"quit and opened again after {d} s", after_quit, d)
    C.finish("chaos_second", since)
