"""`voco --toggle`, the command a desktop shortcut runs: thirty at once from thirty shells, a ladder of intervals,
a hundred start and stop pairs, the command mixed with the shortcut around real dictations, and the command while
VOCO isn't running. Every command must end with status 0 while VOCO runs, a burst must count as one press, and no
command may be left hanging."""
import time
import vmlib as L
from scenarios import toggle_lib as T


def statuses(runs): return sorted({(rc, text.strip()[:90]) for _, rc, text in runs if rc != 0})


def at_once(P):
    """Thirty commands in the same instant are one key's burst: one toggle. Bursts more than 2 s apart are separate presses."""
    rows, bad = [], []
    for i in range(P.get("bursts", 6)):
        m = T.mark(); took, runs = T.cli([0], 30); ev = T.quiet(m, 2.0, 25); c = T.tally(ev); rec = L.recording(); want = i % 2 == 0
        rows.append((c["socket"] + c["bus"], c["socket-repeat"] + c["bus-repeat"], c["emitted"], int(rec), round(took, 2)))
        if len(runs) != 30 or statuses(runs) or c["socket"] + c["bus"] != 30 or c["emitted"] != 1 or rec != want or T.unhanded(c):
            bad.append((i, f"commands={len(runs)} failed={statuses(runs)} {T.line(c)} listening={rec} wanted={want}"))
        time.sleep(2.6)
    if L.recording(): T.cli([0]); time.sleep(3)
    L.check(f"30 voco --toggle at once count as one press, {len(rows)} bursts in turn start and stop", not bad, f"{bad}")
    L.note("bursts: (commands VOCO received, taken for repeats, toggles, listening afterwards, seconds)", rows)


def ladder(P):
    """Twelve commands at each interval. Under 150 ms VOCO takes them for one held key; from 150 ms each is a press."""
    rows, bad = [], []
    for ms in P.get("intervals", [20, 50, 100, 140, 170, 220, 300, 450, 700, 1000, 1500, 2100, 2600]):
        n = 12 if ms < 1400 else 8
        before, m = L.terminal_text(), T.mark(); took, runs = T.cli([i * ms / 1000 for i in range(n)])
        r = T.rest(f"command every {ms} ms", before, m); c = r["counts"]; got = c["socket"] + c["bus"]
        want = 1 if ms <= 100 else n if ms >= 220 else None   # between, the computer's own timing decides which side of 150 ms a call falls
        rows.append((ms, got, c["socket-repeat"] + c["bus-repeat"], c["debounced"], c["emitted"], c["starts"], c["stops"], int(r["left_recording"])))
        if len(runs) != n or statuses(runs) or got != n or T.unhanded(c) or c["emitted"] - c["renderer"] > 0 or not r["ok"] or (want and c["emitted"] != want and not L.SNAP):
            bad.append((ms, f"commands={len(runs)} failed={statuses(runs)} wanted-toggles={want} {T.line(c)}"))
        time.sleep(2.4)
    L.check(f"voco --toggle at {len(rows)} intervals: every command is received and each press toggles", not bad, f"{bad}")
    L.note("command ladder: (ms, received, repeats, debounced, toggles, starts, stops, left listening)", rows)


def pairs(P):
    """A hundred start and stop pairs, 300 ms apart: a script's worth of presses. VOCO must end at rest and whole."""
    n = P.get("pairs", 100) * 2; before, m = L.terminal_text(), T.mark(); took, runs = T.cli([i * .3 for i in range(n)])
    r = T.rest("200 commands", before, m, canary=True); c = r["counts"]
    ok = len(runs) == n and not statuses(runs) and c["socket"] + c["bus"] == n and not T.unhanded(c) and c["emitted"] - c["renderer"] <= 0 and r["ok"]
    L.check(f"{n} voco --toggle 300 ms apart: each is received and handed on, VOCO ends at rest", ok, f"commands={len(runs)} failed={statuses(runs)} {T.line(c)} left-listening={r['left_recording']}")
    L.note("200 commands: account", f"took={took:.1f}s {T.line(c)} left-listening={r['left_recording']} thought={r['thought']}")


def mixed(P):
    """Real dictations started one way and stopped another: shortcut then command, command then shortcut, and a
    stop by both at the same moment."""
    key, cmd = T.press, lambda: T.cli([0])
    plans = [("shortcut starts, command stops", key, cmd), ("command starts, shortcut stops", cmd, key),
             ("command starts, command stops", cmd, cmd)]
    for name, start, stop in plans:
        bad = []
        for i in range(P.get("mixed_reps", 4)):
            before = L.terminal_text(); start(); time.sleep(1.0); live = L.recording(); L.say(L.SHORT, gap=0); time.sleep(.3 + .25 * i); stop()
            got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(1.0); still = L.recording()
            if not live or still or not L.good(L.reference(L.SHORT), got): bad.append((i, live, still, got))
            if still: T.press(); time.sleep(3)
            time.sleep(2.3)
        L.check(f"{name}: the words arrive whole and the microphone closes", not bad, f"(try, started, still listening, text): {bad}")
    # The shortcut and the command at about the same moment, to stop. Under 120 ms apart they are one press (VOCO's
    # debounce): the dictation stops. Further apart they are two, a stop and a new start, and that is counted, not judged.
    bad, rows = [], []
    for i in range(P.get("both_reps", 6)):
        before = L.terminal_text(); T.press(); time.sleep(1.0); live = L.recording(); L.say(L.SHORT, gap=0); time.sleep(.5)
        m = T.mark(); L.me("(sleep 0.3; voco --toggle) >/dev/null 2>&1 &"); time.sleep(.2 + .02 * i); T.press()
        got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(2.5); still = L.recording(); ev = T.events(m); c = T.tally(ev)
        at = [t for e, _, t in ev if e == "eval_toggle_entered"]; apart = at[-1] - at[0] if len(at) > 1 else None
        rows.append((i, apart, c["debounced"], c["emitted"], int(still), round(L.wer(L.reference(L.SHORT), got), 2)))
        one = c["emitted"] == 1
        if not live or T.reached(c) != 2 or T.unhanded(c) or not L.good(L.reference(L.SHORT), got) or (one and still) or T.leak(got, True): bad.append((i, live, still, got, T.line(c)))
        if still: T.press(); time.sleep(3)
        time.sleep(2.3)
    L.check("the shortcut and the command at the same moment: both reach VOCO, the words arrive whole, and one toggle leaves it at rest", not bad, f"(try, started, still listening, text, trace): {bad}")
    L.note("same moment: (try, ms apart in VOCO, debounced, toggles, listening afterwards, wer)", rows)


def not_running(P):
    """Without VOCO the command must fail at once, saying so, and leave nothing behind for the next VOCO."""
    L.quit_voco(); time.sleep(1.5)
    rc, out = L.me("for i in 1 2 3; do timeout 10 voco --toggle; echo rc=$?; done 2>&1 | tail -6")
    L.check("voco --toggle without VOCO fails with status 1 and names the reason", out.count("rc=1") == 3 and "control socket" in out, out[-400:])
    L.me("ls -la $XDG_RUNTIME_DIR/voco* $XDG_RUNTIME_DIR/voco/ 2>&1 | head -20", quiet=False)
    m = T.mark(); L.start_voco()
    # The command from the moment VOCO starts: each one either fails cleanly or is kept for the window, never lost in between.
    took, runs = T.cli([i * .15 for i in range(40)])
    pid = L.ready(90); time.sleep(8); ev = T.events(m); c = T.tally(ev); rec = L.recording()
    okd = sum(1 for _, rc, _ in runs if rc == 0)
    L.note("the command every 150 ms while VOCO starts", f"{okd} of {len(runs)} accepted; first accepted at {next((at for at, rc, _ in runs if rc == 0), None)} s; {T.line(c)} listening={rec}")
    L.check("commands sent while VOCO starts leave it running, with every accepted one received", bool(pid) and c["socket"] + c["bus"] == okd and not T.unhanded(c), f"accepted={okd} {T.line(c)}")
    if rec: T.cli([0]); time.sleep(3)
    if L.recording(): T.press(); time.sleep(3)


def run(P):
    if L.SNAP and L.SESSION != "wayland": return L.note("toggle_cli", "not tried here")
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now()
    for part in (at_once, ladder, pairs, mixed, not_running):
        if part.__name__ in P.get("skip", []): continue
        L.log("part", part.__name__); part(P)
        who = T.people()
        if who["voco"] != 1 or who["workers"] != 1 or who["toggles"]: L.check(f"{part.__name__}: one VOCO, one speech worker, no command left running", False, who)
    L.check("command: nothing crashed", not L.crashes(since), L.crashes(since))
    L.close_terminal()
