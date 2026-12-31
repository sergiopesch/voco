"""The shortcut held down for 0.3 to 5 s, at rest and with the computer busy. docs/install.md says of a key bound to
`voco --toggle`: "Holding the key down toggles once, like a tap: your desktop runs the command again for each repeat,
and VOCO ignores those." VOCO tells a repeat by its distance from the last command (150 ms), and a busy computer starts
programs unevenly: at which load does a held key toggle twice? The same holds where VOCO takes the key itself."""
import time
import vmlib as L
from scenarios import toggle_lib as T
from scenarios import toggle_bursts as B


def series(label, holds, reps):
    """Each hold is one press: VOCO must toggle once, whatever the desktop repeats."""
    rows, bad = [], []
    for _ in range(reps):
        for s in holds:
            was = L.recording(); before, m = L.terminal_text(), T.mark(); B.hold(s); ev = T.quiet(m, 2.0, 20); c = T.tally(ev); now = L.recording(); new = T.new_text(before)
            at = [t for e, _, t in ev if e in ("socket_toggle_received", "bus_toggle_received")]; gaps = [b - a for a, b in zip(at, at[1:])]
            rows.append((s, T.reached(c), c["emitted"], int(now), gaps[0] if gaps else None, max(gaps[1:], default=None)))
            if c["emitted"] != 1 or now == was or T.leak(new, True) or T.unhanded(c): bad.append((s, f"toggles={c['emitted']} listening {was}->{now} text={new[-40:]!r} gaps={gaps[:3]}..max {max(gaps[1:], default=None)} {T.line(c)}"))
            time.sleep(2.4)
    if L.recording(): T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .5); time.sleep(2.4)
    L.check(f"{label}: the shortcut held {holds[0]} to {holds[-1]} s toggles once each time ({len(rows)} holds)", not bad, f"{len(bad)} wrong: {bad[:6]}")
    L.note(f"{label}: (held s, presses and repeats VOCO got, toggles, listening afterwards, ms to the first repeat, longest ms between later repeats)", rows)
    return len(bad)


def speaking(P):
    """A dictation started by a hold of 1.2 s and stopped by another: its words arrive whole."""
    bad = []
    for i in range(P.get("spoken", 3)):
        before = L.terminal_text(); B.hold(1.2); live = bool(L.wait("the microphone", L.recording, 3, .1)); L.say(L.LONGER); time.sleep(.5); B.hold(1.2); got = L.settle(L.terminal_text, before, 30)[len(before):]; time.sleep(1.5); rec = L.recording(); e = L.wer(L.reference(L.LONGER), got)
        if not live or rec or e > .34 or T.leak(got, True): bad.append((i, f"live={live} still-listening={rec} wer={e:.2f} got={got[-120:]!r}"))
        if rec: T.press(); time.sleep(3)
        time.sleep(2.4)
    L.check("a dictation started and stopped by holding the shortcut 1.2 s arrives whole", not bad, f"{bad}")


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now(); holds = P.get("holds", [.3, .5, .62, .75, 1.0, 1.6, 3.0, 5.0])
    series("at rest", holds, P.get("reps", 2)); speaking(P)
    for hogs in P.get("loads", [4, 12, 32]):
        L.app(f"bash -c 'for i in $(seq {hogs}); do timeout 240 python3 -c \"while True: pass\" & done; wait'", "lab-hogs"); time.sleep(3)
        series(f"with {hogs} busy programs on {L.LAB.get('cpus', 4)} processors", P.get("busy_holds", [.62, 1.0, 1.6, 3.0, 5.0]), P.get("busy_reps", 2))
        L.me("systemctl --user stop lab-hogs; pkill -f 'while True: pas[s]'; true"); time.sleep(3)
    who = T.people(); L.check("held: one VOCO and one speech worker, no command left running", who["voco"] == 1 and who["workers"] == 1 and not who["toggles"], who)
    L.check("held: nothing crashed", not L.crashes(since), L.crashes(since))
    T.one_dictation("held: the next dictation is whole"); L.close_terminal()
