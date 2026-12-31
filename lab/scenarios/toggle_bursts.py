"""Double and triple presses, the shortcut held for five seconds, and the modifier let go early or late, with and
without speech: a held key toggles once, a double press ends with the microphone closed, no key leaks into the
app, and a dictation the key was held through still arrives whole."""
import time
import vmlib as L
from scenarios import toggle_lib as T


def settle(label, before, m):
    """Reads what a burst did, brings VOCO to rest, and returns (counts, it was left listening, the microphone ever opened)."""
    ev = T.quiet(m, 2.0, 30); c = T.tally(ev); rec, thinks, closed = T.bring_to_rest(label, ev)
    new = T.new_text(before)
    return c, rec, thinks, closed, new


def doubles(P):
    """Two presses, from 60 ms to 1.5 s apart. From 120 ms on (VOCO's debounce) the second undoes the first."""
    rows, bad = [], []
    for gap in P.get("double_gaps", [60, 100, 135, 170, 220, 300, 400, 550, 750, 1000, 1500]):
        for i in range(P.get("double_reps", 4)):
            before, m = L.terminal_text(), T.mark()
            T.press(); time.sleep(max(0, gap / 1000 - .052 if T.MOD else gap / 1000 - .013)); T.press()
            c, rec, thinks, closed, new = settle(f"double {gap} ms", before, m)
            rows.append((gap, T.reached(c), c["debounced"], c["starts"], c["live"], c["stops"], int(rec)))
            # Past the debounce both presses count, so VOCO must end at rest whatever the first one had reached.
            wrong = T.reached(c) != 2 or T.leak(new) or not closed or T.unhanded(c) or (rec and c["debounced"] == 0 and c["socket-repeat"] == 0 and gap >= 170)
            if wrong: bad.append((gap, i, T.line(c), f"left-listening={rec} thought={thinks} closed={closed} text={new!r}"))
            time.sleep(2.3)
    L.check(f"double presses: both reach VOCO, nothing leaks, and from 170 ms apart VOCO ends at rest ({len(rows)} doubles)", not bad, f"{len(bad)} wrong: {bad[:8]}")
    L.note("double presses: (gap ms, reached, debounced, starts, live, stops, left listening)", rows)


def triples(P):
    """Three presses: start, stop, start. Counted, not judged: the third lands while the first two are still being carried out."""
    rows = []
    for gap in P.get("triple_gaps", [150, 250, 400, 700, 1100]):
        for i in range(P.get("triple_reps", 3)):
            before, m = L.terminal_text(), T.mark()
            for k in range(3):
                T.press()
                if k < 2: time.sleep(max(0, gap / 1000 - (.052 if T.MOD else .013)))
            c, rec, thinks, closed, new = settle(f"triple {gap} ms", before, m)
            rows.append((gap, T.reached(c), c["debounced"], c["starts"], c["live"], c["stops"], int(rec)))
            if T.reached(c) != 3 or T.leak(new) or not closed or T.unhanded(c):
                L.check(f"triple press {gap} ms: three presses reach VOCO and nothing leaks", False, f"{T.line(c)} left-listening={rec} thought={thinks} closed={closed} text={new!r}")
            time.sleep(2.3)
    listening = sum(r[-1] for r in rows)
    L.note("triple presses: (gap ms, reached, debounced, starts, live, stops, left listening)", rows)
    L.note("triple presses that ended with VOCO listening, as three presses ask", f"{listening} of {len(rows)}")


def hold(seconds, modifier_first_up=False):
    """The shortcut held down, as a person leaning on it does: the keyboard repeats the letter all the while."""
    if T.MOD: L.q.key(T.MOD, True); time.sleep(T.GAP)
    L.q.key(T.KEY, True); time.sleep(seconds)
    if T.MOD and modifier_first_up: L.q.key(T.MOD, False); time.sleep(.15)
    L.q.key(T.KEY, False)
    if T.MOD and not modifier_first_up: time.sleep(T.GAP); L.q.key(T.MOD, False)


def held(P):
    """Held for five seconds to start, and again to stop: one toggle each, and no letter in the app."""
    bad, rows = [], []
    for i in range(P.get("held_reps", 4)):
        before, m = L.terminal_text(), T.mark()
        hold(5); ev = T.quiet(m, 2.0, 20); c = T.tally(ev); rec1 = L.recording()
        m2 = T.mark(); hold(5); ev2 = T.quiet(m2, 2.0, 20); c2 = T.tally(ev2); rec2 = L.recording()
        new = T.new_text(before); rows.append((c["emitted"], int(rec1), c2["emitted"], int(rec2)))
        if c["emitted"] != 1 or not rec1 or c2["emitted"] != 1 or rec2 or T.leak(new):
            bad.append((i, f"first hold: {T.line(c)} listening={rec1}", f"second hold: {T.line(c2)} listening={rec2}", repr(new[-80:])))
            if L.recording(): T.press(); time.sleep(3)
        time.sleep(2.3)
    L.check("the shortcut held 5 s toggles once: one hold starts, the next stops, no letter reaches the app", not bad, f"{bad}")
    L.note("held: (toggles of the first hold, listening after it, toggles of the second, listening after it)", rows)
    # The modifier let go before the letter, and long after it.
    bad = []
    for name, send in (("Super up before the letter", lambda: hold(.25, True)), ("Super up 0.7 s after the letter", lambda: T.press(late_modifier=.7))):
        if not T.MOD: continue
        for i in range(P.get("order_reps", 4)):
            before, m = L.terminal_text(), T.mark(); send(); c, rec, thinks, closed, new = settle(name, before, m)
            if c["emitted"] != 1 or not rec or not closed or T.leak(new): bad.append((name, i, T.line(c), f"listening={rec} closed={closed} text={new!r}"))
            time.sleep(2.3)
    if T.MOD: L.check("the modifier let go early or late still makes one toggle and leaks nothing", not bad, f"{bad}")


def held_through_speech(P):
    """A dictation whose stop is a five-second hold, and one with the shortcut's modifier leaned on in the middle."""
    for i in range(P.get("held_speech_reps", 2)):
        before = L.terminal_text(); T.press(); time.sleep(.9); live = L.recording()
        L.say(L.LONGER); time.sleep(.4); hold(5); got = L.settle(L.terminal_text, before, 30)[len(before):]; time.sleep(1); rec = L.recording()
        e = L.wer(L.reference(L.LONGER), got)
        # While the person leans on the shortcut VOCO can't paste; what it then keeps for them (clipboard) counts as not lost.
        clip = L.me("timeout 3 wl-paste -n 2>/dev/null | head -c 400; timeout 3 xclip -o -selection clipboard 2>/dev/null | head -c 400")[1] if e > .34 else ""
        whole = e <= .34 or L.wer(L.reference(L.LONGER), got + " " + clip) <= .34
        ok = L.check(f"a dictation stopped by a 5 s hold loses no words #{i + 1}", live and not rec and whole and not T.leak(got, True),
                     f"live={live} still-listening={rec} wer={e:.2f} got={got!r} clipboard-words={len(L.words(clip))}")
        if e > .34 and whole: L.note(f"stopped by a 5 s hold #{i + 1}: the last words were copied, not typed", f"typed wer={e:.2f}")
        if not ok:
            L.log(L.voco_log(30)); L.q.shot(f"held-stop-{i}")
            if L.recording(): T.press(); time.sleep(3)
        time.sleep(2.3)


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now()
    for part in (doubles, triples, held, held_through_speech):
        if part.__name__ in P.get("skip", []): continue
        L.log("part", part.__name__); part(P)
        who = T.people()
        if who["voco"] != 1 or who["workers"] != 1: L.check(f"{part.__name__}: one VOCO and one speech worker", False, who)
    L.check("bursts: nothing crashed", not L.crashes(since), L.crashes(since))
    T.one_dictation("bursts: the next dictation is whole")
    L.close_terminal()
