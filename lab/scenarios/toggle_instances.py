"""VOCO started a second, third and thirtieth time while it runs, by command and by its launcher, at rest and in
the middle of a dictation, and three at once from cold; then its popover opened and closed in a storm with the
shortcut pressed while it is open. There must always be exactly one VOCO with one speech worker, a dictation that
was running must go on and arrive whole, and every extra start must end by itself."""
import json, time
import vmlib as L
from scenarios import toggle_lib as T

EXE = "snap run voco" if L.SNAP else "voco"
START = [0]   # the trace's size when this scenario began: VOCO's windows are read from there
AGAIN = r"""
import json, subprocess, sys, time
n, exe = int(sys.argv[1]), sys.argv[2:]
start = time.monotonic(); procs = [subprocess.Popen(exe, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for _ in range(n)]; out = []
for p in procs:
    try: text = p.communicate(timeout=max(1, 25 - (time.monotonic() - start)))[0].decode(errors='replace')
    except subprocess.TimeoutExpired:
        p.terminate(); text = 'STILL RUNNING AFTER 25 s'
    out.append((p.returncode, round(time.monotonic() - start, 2), text.strip()[-160:]))
print(json.dumps(out))
"""


def again(n=1):
    """Starts VOCO n more times at once, as a person's terminal would, and waits for each to end: [(status, seconds, last words)]."""
    rc, out = L.py(AGAIN, timeout=80, args=f"{n} {EXE}")
    try: return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): L.log("second start said", rc, out[-500:]); return []


def launcher():
    """A click on VOCO's launcher: the desktop runs its entry. (L.launch would first end the VOCO that runs.)"""
    return L.me(f"systemd-run --user --collect -q -p KillMode=process -- gio launch {L.ENTRY}")


def one(label, who=None):
    who = who or T.people()
    return L.check(f"{label}: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1 and who["second"] == 0, who)


def at_rest(P):
    """A second start while VOCO is idle opens the popover of the VOCO that runs and ends."""
    pid = L.voco_pid(); bad, rows = [], []
    for n in (1, 1, 3, 30):
        m = T.mark(); runs = again(n); time.sleep(2.5); ev = T.events(m); c = T.tally(ev); who = T.people()
        rows.append((n, sorted({r[0] for r in runs}), max((r[1] for r in runs), default=None), c["launch"], c["presented"], c["shown"]))
        if len(runs) != n or any(r[0] != 0 for r in runs) or who["voco"] != 1 or who["workers"] != 1 or L.voco_pid() != pid or c["presented"] < 1 or L.recording():
            bad.append((n, [r for r in runs if r[0] != 0][:3], who, T.line(c))); L.q.shot(f"second-start-{n}")
        T.hide(START[0])
    L.check("VOCO started again while it runs (1, 1, 3 and 30 at once): each ends with status 0, the same VOCO shows its popover", not bad, f"{bad}")
    L.note("second starts at rest: (how many at once, their statuses, slowest in s, requests VOCO got, presented, window shown)", rows)
    m = T.mark(); launcher(); time.sleep(3.5); c = T.tally(T.events(m)); L.q.shot("launcher-click")
    L.check("a launcher click while VOCO runs shows its popover and starts no second VOCO", c["presented"] >= 1 and L.voco_pid() == pid, T.line(c)); T.hide(START[0])
    one("after the second starts")


def mid_dictation(P):
    """Second starts and a launcher click in the middle of a dictation: it goes on, and its words arrive whole."""
    ref = L.reference(L.LONGER)
    for name, extra in (("VOCO started three more times", lambda: again(3)), ("a launcher click", launcher), ("VOCO started thirty more times at once", lambda: again(30))):
        before, m = L.terminal_text(), T.mark(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2))
        voice = L.play(L.clip(L.LONGER[0])); time.sleep(4); out = extra(); time.sleep(1.5); still = L.recording(); voice.wait(); time.sleep(.7)
        on = L.recording(); T.press(); got = L.settle(L.terminal_text, before, 30)[len(before):]; time.sleep(1.5)
        rec = L.recording(); e = L.wer(ref, got); c = T.tally(T.quiet(m, 1.5, 15)); who = T.people()
        failed = [r for r in out if r[0] != 0] if isinstance(out, list) else []
        ok = L.check(f"{name} in the middle of a dictation: it goes on, the words arrive whole, the microphone closes",
                     live and still and on and not rec and e <= .34 and not T.leak(got, True) and who["voco"] == 1 and who["workers"] == 1 and not failed,
                     f"live={live} listening-after-it={still} at-stop={on} afterwards={rec} wer={e:.2f} got={got!r} {who} failed={failed[:3]} {T.line(c)}")
        L.note(f"{name}: what VOCO did with the requests", f"requests={c['launch']} kept-dictating={c['kept-dictating']} presented={c['presented']} shown={c['shown']}")
        if not ok: L.q.shot(f"mid-{name[:20]}")
        if L.recording(): T.press(); time.sleep(3)
        if c["presented"] or c["shown"]: T.hide(START[0])
        time.sleep(2.3)


def cold(P):
    """Three VOCOs started in the same instant with none running: one stays, the others hand over and end."""
    rows, bad = [], []
    for i in range(P.get("cold_starts", 4)):
        L.quit_voco(); time.sleep(1.5); m = T.mark()
        L.me("for i in 1 2 3; do systemd-run --user --collect -q -E VOCO_PERFORMANCE_LOG=1 -E VOCO_HOTKEY_TRACE=1 -- " + EXE + " & done; wait")
        pid = L.ready(90); time.sleep(6); who = T.people(); c = T.tally(T.events(m))
        left = L.me("systemctl --user list-units --type=service --state=failed --no-legend 'run-*' 2>/dev/null | head -5")[1]
        rows.append((who["voco"], who["workers"], c["app-start"], c["launch"], c["presented"], left.count("failed")))
        if not pid or who["voco"] != 1 or who["workers"] != 1 or "failed" in left: bad.append((i, who, T.line(c), left[-300:])); L.q.shot(f"cold-{i}")
        L.me("systemctl --user reset-failed 2>/dev/null; true"); T.hide(START[0])
    L.check(f"three VOCOs started at once from cold ({len(rows)} times): one runs with one worker, the others end cleanly", not bad, f"{bad}")
    L.note("cold starts: (VOCOs, workers, starts traced, requests handed over, presented, starts that failed)", rows)
    T.restart_voco(); L.q.click(640, 420); time.sleep(.5)


def popover_storm(P):
    """The popover opened and closed twenty times, then the shortcut pressed while it is open."""
    m = T.mark(); n = P.get("popovers", 20)
    for i in range(n):
        L.me(f"timeout 20 {EXE} >/dev/null 2>&1"); time.sleep(.25 + (i % 4) * .15); L.q.chord("esc"); time.sleep(.2 + (i % 3) * .15)
    time.sleep(2); c = T.tally(T.events(m)); who = T.people()
    L.check(f"the popover opened and closed {n} times: VOCO stays one, at rest", who["voco"] == 1 and who["workers"] == 1 and not L.recording() and c["presented"] >= n - 2, f"{who} {T.line(c)}")
    L.q.shot("after-popovers"); T.hide(START[0])
    # The shortcut while the popover is open hides it and says so; the press after that dictates.
    rows, bad = [], []
    for i in range(P.get("open_presses", 5)):
        m = T.mark(); L.me(f"timeout 20 {EXE} >/dev/null 2>&1"); time.sleep(1.2 + .3 * i); T.press(); time.sleep(2.5)
        c = T.tally(T.events(m)); rec = L.recording(); rows.append((c["presented"], c["emitted"], c["dismissed"], c["starts"], int(rec)))
        if T.reached(c) != 1 or T.unhanded(c) or (rec and not c["starts"]): bad.append((i, T.line(c), f"listening={rec}"))
        if rec: T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .5)
        T.hide(START[0]); time.sleep(2.2)
    L.check("the shortcut pressed while the popover is open reaches VOCO, and VOCO's view matches the microphone", not bad, f"{bad}")
    L.note("shortcut with the popover open: (presented, toggles, popover closed, dictation starts, listening)", rows)
    L.q.click(640, 420); time.sleep(.5)


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now(); START[0] = T.mark()
    for part in (at_rest, mid_dictation, popover_storm, cold):
        if part.__name__ in P.get("skip", []): continue
        L.log("part", part.__name__); part(P)
        if L.recording(): L.check(f"{part.__name__}: the microphone is closed afterwards", False, T.people()); T.press(); time.sleep(3)
    one("instances: at the end")
    L.check("instances: nothing crashed", not L.crashes(since), L.crashes(since))
    L.q.click(640, 420); time.sleep(.5)
    T.one_dictation("instances: the next dictation is whole")
    L.close_terminal()
