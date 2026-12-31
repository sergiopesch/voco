"""The shortcut pressed again between Stop and the last words: a person who stops and starts again at once.
The first dictation's words must stay whole whatever the second press does; where the second press starts a new
dictation its words must arrive too; and VOCO must never think it is at rest with the microphone open."""
import time
import vmlib as L
from scenarios import toggle_lib as T

PRESS = .052 if T.MOD else .013   # how long T.press() itself takes


def stop_then_press(P):
    """Stop, then one more press from 130 ms to 3.5 s later, with nothing said after it."""
    rows, bad = [], []; ref = L.reference(L.LONGER)
    for d in P.get("delays", [130, 200, 300, 450, 650, 900, 1300, 1800, 2500, 3500]):
        before, m = L.terminal_text(), T.mark(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2))
        L.say(L.LONGER, gap=0); time.sleep(.15); T.press(); time.sleep(max(0, d / 1000 - PRESS)); T.press()
        got = L.settle(L.terminal_text, before, 30)[len(before):]; ev = T.quiet(m, 2.0, 25); c = T.tally(ev); time.sleep(.5)
        rec, thinks, e = L.recording(), T.belief(ev), L.wer(ref, got)
        stop_at = next((t for x, _, t in ev if x == "dictation_recording_stopped"), None); idle_at = next((t for x, _, t in ev if x == "dictation_stop_to_idle"), None)
        rows.append(dict(ms=d, reached=T.reached(c), emitted=c["emitted"], renderer=c["renderer"], starts=c["starts"], stops=c["stops"], listening=rec, thought=thinks,
                         wer=round(e, 2), stop_to_idle=(idle_at - stop_at) if stop_at is not None and idle_at is not None else None))
        wrong = not live or e > .34 or T.leak(got, True) or T.reached(c) != 3 or T.unhanded(c) or (rec and thinks == "idle") or (not rec and thinks == "recording")
        if wrong: bad.append((d, f"live={live} listening={rec} thought={thinks} wer={e:.2f} got={got!r} {T.line(c)}")); L.q.shot(f"stop-then-press-{d}")
        if rec:
            T.press(); closed = bool(L.wait("the microphone to close", lambda: not L.recording(), 15, .5))
            if not closed: bad.append((d, "one more press did not close the microphone")); T.restart_voco()
        time.sleep(2.4)
    L.check(f"a press after Stop ({len(rows)} moments): the stopped dictation's words stay whole and VOCO's view matches the microphone", not bad, f"{len(bad)} wrong: {bad[:5]}")
    L.note("press after Stop: (ms after Stop, toggles, starts, listening afterwards, ms from Stop to idle, wer)",
           [(r["ms"], r["emitted"], r["starts"], int(r["listening"]), r["stop_to_idle"], r["wer"]) for r in rows])
    ignored = [r["ms"] for r in rows if r["starts"] < 2]
    L.note("a press after Stop that started nothing (VOCO was still finishing the stop)", f"{len(ignored)} of {len(rows)}, at ms: {ignored}")


def stop_start_speak(P):
    """Stop, start again at once and speak: what a person does who paused to think. Both dictations must arrive."""
    rows, bad = [], []; ref1, ref2 = L.reference(L.LONGER), L.reference(L.SHORT)
    for d in P.get("restart_delays", [200, 400, 700, 1100, 1600, 2400]):
        before, m = L.terminal_text(), T.mark(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2))
        L.say(L.LONGER, gap=0); time.sleep(.15); T.press(); time.sleep(max(0, d / 1000 - PRESS)); T.press()
        time.sleep(.9); again = L.recording(); L.say(L.SHORT, gap=0); time.sleep(.7); T.press()
        got = L.settle(L.terminal_text, before, 30)[len(before):]; ev = T.quiet(m, 2.0, 25); c = T.tally(ev); time.sleep(.5)
        rec = L.recording(); e1 = L.wer(ref1 + " " + ref2, got); has_second = L.wer(ref2, " ".join(L.words(got)[-len(L.words(ref2)):])) <= .5
        rows.append((d, c["emitted"], c["starts"], c["stops"], int(again), int(rec), int(has_second), round(e1, 2)))
        if not live or rec or not has_second or e1 > .34 or T.leak(got, True):
            bad.append((d, f"second-dictation-started={again} left-listening={rec} second-words-arrived={has_second} wer={e1:.2f} got={got[-160:]!r} {T.line(c)}"))
        if rec:
            T.press(); L.wait("the microphone to close", lambda: not L.recording(), 15, .5)
        time.sleep(2.4)
    L.check(f"stop, start again and speak ({len(rows)} pauses from 0.2 to 2.4 s): both dictations arrive and VOCO ends at rest", not bad, f"{len(bad)} of {len(rows)} wrong: {bad[:6]}")
    L.note("stop-start-speak: (ms between Stop and Start, toggles, starts, stops, second microphone opened, left listening, second words arrived, wer of both)", rows)


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now()
    for part in (stop_then_press, stop_start_speak):
        if part.__name__ in P.get("skip", []): continue
        L.log("part", part.__name__); part(P)
        who = T.people()
        if who["voco"] != 1 or who["workers"] != 1: L.check(f"{part.__name__}: one VOCO and one speech worker", False, who)
    L.check("stopping: nothing crashed", not L.crashes(since), L.crashes(since))
    T.one_dictation("stopping: the next dictation is whole")
    L.close_terminal()
