"""What a press means around the end of a dictation, as docs/everyday-use.md promises it: pressed again while the last words
still go out, it starts the next dictation; the third of three presses starts one too; after a Stop that took over ten
seconds or ended in an interruption it starts nothing and the person is told; within a second and a half after VOCO ended
a dictation by itself it counts as the stop, and later it starts one; Start dictation in the tray starts one at once; and
after minutes of rest the first press works like any other. Each is tried several times and must hold every time.
Params: parts (names of the parts, all by default), and each part's repetitions."""
import time
import vmlib as L
from scenarios import toggle_lib as T

MID = ["251-118436-0000"]   # six seconds, 14 words
PRESS = .052 if T.MOD else .013
WORKER = "'stream_worke[r].py'"


def grown(m, name, n, seconds):
    """Waits until VOCO's trace since m counts this event n times. Returns whether it did."""
    return bool(L.wait(f"{name} {n} times", lambda: T.tally(T.events(m))[name] >= n, seconds, .15))


def rest_now():
    """Back to rest, whatever a try left."""
    if L.recording(): T.press(); L.wait("the microphone to close", lambda: not L.recording(), 15, .4)
    if L.recording(): L.log("VOCO is started afresh, it kept the microphone"); T.restart_voco()
    time.sleep(2.3)


AFTERWARDS = []
def recover():
    """A worker that died is replaced by the next start, not before: an ordinary dictation brings it back, and must arrive."""
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); AFTERWARDS.append(bool(live and L.good(ref, got)))
    if L.recording(): rest_now()
    time.sleep(2.3)
    return AFTERWARDS[-1]


def again(P):
    """Stop, and at once the next dictation: the press is kept until the last words are in, then VOCO listens."""
    rows, bad = [], []; ref = L.reference(L.SHORT)
    for d in P.get("again", [200, 250, 320, 450, 700, 1100]):
        for i in range(P.get("again_reps", 3)):
            before, m = L.terminal_text(), T.mark(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2)); L.say(L.SHORT, gap=0); time.sleep(.2)
            a = time.monotonic(); T.press()
            if (w := a + d / 1000 - time.monotonic()) > 0: time.sleep(w)
            T.press(); second = grown(m, "live", 2, 8); time.sleep(.3); L.say(L.SHORT, gap=0); time.sleep(.7); T.press()
            got = L.settle(L.terminal_text, before, 20)[len(before):]; c = T.tally(T.quiet(m, 1.5, 20)); rec = L.recording(); e = L.wer(ref + " " + ref, got)
            at = [t for x, _, t in T.events(m) if x == "eval_toggle_entered"]; rows.append((d, at[2] - at[1] if len(at) > 2 else None, int(second), c["starts"], int(rec), round(e, 2)))
            if not live or not second or rec or e > .34 or T.leak(got, True) or T.unhanded(c): bad.append((d, f"first={live} second={second} left-listening={rec} wer={e:.2f} got={got!r} {T.line(c)}"))
            rest_now()
    L.check(f"a press 0.2 to 1.1 s after Stop starts the next dictation, and both arrive whole ({len(rows)} times)", not bad, f"{len(rows) - len(bad)} of {len(rows)}; wrong: {bad[:5]}")
    L.note("stop and start again: (ms sent between, ms VOCO saw, second dictation listened, starts, left listening, wer of both)", rows)


def three(P):
    """Start, stop, start, as somebody presses who sees nothing happen yet: three presses ask VOCO to listen."""
    rows, bad = [], []
    for gap in P.get("three", [200, 260, 350, 500, 900]):
        for i in range(P.get("three_reps", 3)):
            before, m = L.terminal_text(), T.mark(); a = time.monotonic()
            for k in range(3):
                if (w := a + k * gap / 1000 - time.monotonic()) > 0: time.sleep(w)
                T.press()
            c = T.tally(T.quiet(m, 2.5, 20)); rec = L.recording(); new = T.new_text(before); rows.append((gap, c["emitted"], c["starts"], c["stops"], int(rec)))
            if not rec or T.reached(c) != 3 or T.leak(new) or T.unhanded(c): bad.append((gap, f"listening={rec} {T.line(c)} text={new!r}"))
            rest_now()
    L.check(f"three presses 0.2 to 0.9 s apart end with VOCO listening ({len(rows)} times)", not bad, f"{len(rows) - len(bad)} of {len(rows)}; wrong: {bad[:5]}")
    L.note("three presses: (ms between, toggles, starts, stops, listening at the end)", rows)


def slow_stop(P):
    """The speech worker stands still for three seconds just as the person stops: a slow Stop, and the next press waits for it."""
    bad, rows = [], []; ref = L.reference(MID); tail = L.reference(L.SHORT)
    for i in range(P.get("slow_reps", 3)):
        before, m = L.terminal_text(), T.mark(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2)); L.say(MID, gap=0)
        L.me(f"pkill -STOP -f {WORKER}"); T.press(); a = time.monotonic(); time.sleep(.6); T.press(); time.sleep(1.5); early = T.tally(T.events(m))["starts"]
        if (w := a + 3 - time.monotonic()) > 0: time.sleep(w)
        L.me(f"pkill -CONT -f {WORKER}"); second = grown(m, "live", 2, 9); time.sleep(.3); L.say(L.SHORT, gap=0); time.sleep(.7); T.press()
        got = L.settle(L.terminal_text, before, 25)[len(before):]; c = T.tally(T.quiet(m, 1.5, 20)); rec = L.recording(); e = L.wer(ref + " " + tail, got); rows.append((int(second), early, c["starts"], int(rec), round(e, 2)))
        if not live or not second or rec or e > .34: bad.append((i, f"first={live} second={second} left-listening={rec} wer={e:.2f} got={got!r} {T.line(c)}"))
        rest_now()
    L.check(f"a Stop that takes three seconds: the press made meanwhile starts the next dictation, and both arrive ({len(rows)} times)", not bad, f"{len(rows) - len(bad)} of {len(rows)}; wrong: {bad[:4]}")
    L.note("slow Stop: (second dictation listened, starts while the worker stood still, starts in all, left listening, wer of both)", rows)


def stuck_stop(P):
    """The worker stands still for good: VOCO gives the Stop up after a while. The press that waited must not open the
    microphone then, the person must be told, and the next press must dictate."""
    bad, rows = [], []; tells = T.tells()
    for i in range(P.get("stuck_reps", 2)):
        before, m, t = L.terminal_text(), T.mark(), T.wall(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2)); L.say(MID, gap=0)
        L.me(f"pkill -STOP -f {WORKER}"); T.press(); a = time.monotonic(); time.sleep(.6); T.press()
        ended = bool(L.wait("VOCO to give the Stop up", lambda: T.belief(T.events(m)) == "idle", 30, .4)); took = round(time.monotonic() - a, 1); time.sleep(2.5)
        rec = L.recording(); c = T.tally(T.events(m)); L.me(f"pkill -CONT -f {WORKER}"); time.sleep(2); later = L.recording(); said = T.told(t); got = T.new_text(before)
        refused = any("hasn't started the next dictation" in s for s in said); rows.append((took, c["starts"], int(rec or later), [s[:160] for s in said], len(L.words(got))))
        if not live or not ended or rec or later or c["starts"] != 1 or (tells and not refused): bad.append((i, f"ended={ended} after {took} s listening={rec}/{later} told={said} {T.line(c)}"))
        rest_now(); recover()
    L.check(f"a Stop that VOCO gives up: the press made meanwhile starts nothing{', and the person is told' if tells else ''} ({len(rows)} times)", not bad, f"{len(rows) - len(bad)} of {len(rows)}; wrong: {bad[:4]}")
    L.note("given-up Stop: (s until VOCO was at rest, starts, listening afterwards, notifications, words typed)", rows)


def by_itself(P):
    """The speech worker dies in the middle of a dictation, which ends it. A press just after that was meant as the stop."""
    bad, rows = [], []; tells = T.tells()
    for late in P.get("itself", [.3, .8, 1.2, 2.2, 3.0]):
        for i in range(P.get("itself_reps", 2)):
            before, m, t = L.terminal_text(), T.mark(), T.wall(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2)); L.say(L.SHORT, gap=0)
            L.me(f"pkill -KILL -f {WORKER}"); a = time.monotonic()
            if (w := a + late - time.monotonic()) > 0: time.sleep(w)
            T.press(); time.sleep(2.5); ev = T.quiet(m, 1.5, 20); c = T.tally(ev); rec = L.recording(); said = T.told(t)
            ends = [x for x, _, _ in ev if x in ("dictation_interrupted", "dictation_stop_to_idle")]
            end = next((u for x, _, u in ev if x in ("dictation_interrupted", "dictation_stop_to_idle")), None); at = [u for x, _, u in ev if x == "eval_toggle_entered"]
            after = at[1] - end if end is not None and len(at) > 1 else None; answered = any(s.startswith("Dictation had already stopped") for s in said)
            rows.append((late, after, c["starts"], int(rec), int(answered), ends[:1]))
            # The rule's own border, 1.5 s, is left out by a tenth on each side: the trace's clock isn't the page's.
            if after is None: wrong = True
            elif after < 1400: wrong = rec or c["starts"] > 1 or (tells and after > 0 and not answered)
            elif after > 1700: wrong = not rec or c["starts"] < 2
            else: wrong = False
            if not live or wrong or T.unhanded(c): bad.append((late, f"{after} ms after the end: listening={rec} starts={c['starts']} told={said} {T.line(c)}"))
            rest_now(); recover()
    early = [r for r in rows if r[1] is not None and r[1] < 1400]; later = [r for r in rows if r[1] is not None and r[1] > 1700]
    L.check(f"the speech worker dies while dictating: a press within 1.4 s starts nothing{' and is answered' if tells else ''} ({len(early)} times), one after 1.7 s starts ({len(later)} times)", not bad and bool(early) and bool(later), f"wrong: {bad[:5]}")
    L.note("VOCO ended the dictation by itself: (press sent s after the worker died, ms after the end VOCO took it, starts, listening, answered with a notice, how it ended)", rows)


def tray_start(P):
    """Start dictation in the tray menu right after such an end: the menu says Start, so it starts."""
    if not T.tray("dictation")[0]: return L.note("Start dictation in the tray just after VOCO ended a dictation", "no tray menu of VOCO's here")
    bad, rows = [], []
    for i in range(P.get("tray_reps", 3)):
        m = T.mark(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2)); L.say(L.SHORT, gap=0); L.me(f"pkill -KILL -f {WORKER}"); ended = grown(m, "interrupted", 1, 8)
        did = T.tray("Start dictation", True)[0]; time.sleep(3); ev = T.quiet(m, 1.5, 20); c = T.tally(ev); rec = L.recording()
        end = next((u for x, _, u in ev if x == "dictation_interrupted"), 0); at = [u for x, _, u in ev if x == "eval_toggle_entered"]; rows.append((at[-1] - end if at else None, c["starts"], int(rec)))
        if not live or not ended or not did or not rec: bad.append((i, f"ended={ended} clicked={did} listening={rec} {T.line(c)}"))
        rest_now(); recover()
    L.check(f"Start dictation in the tray just after VOCO ended a dictation by itself starts one ({len(rows)} times)", not bad, f"{len(rows) - len(bad)} of {len(rows)}; wrong: {bad}")
    L.note("tray Start after an end: (ms after the end, starts, listening)", rows)


def after_rest(P):
    """VOCO's own timers slow down when nothing happens for a while: the first press after that must dictate as any other."""
    for s in P.get("rests", [35, 70, 110]):
        time.sleep(s); m = T.mark(); ok = T.one_dictation(f"the first press after {s} s of rest dictates"); ev = T.events(m)
        got = next((t for e, _, t in ev if e == "eval_toggle_entered"), None); live = next((t for e, _, t in ev if e == "recording_state_active"), None)
        if ok and got is not None and live is not None: L.note(f"after {s} s of rest: ms from VOCO's taking the press to listening", live - got)


PARTS = (again, three, slow_stop, stuck_stop, by_itself, tray_start, after_rest)


def run(P):
    if not T.trace_on() or not L.open_terminal(): return
    since = L.now(); T.notes_on()
    for part in PARTS:
        if part.__name__ not in P.get("parts", [f.__name__ for f in PARTS]): continue
        L.log("part", part.__name__)
        try: part(P)
        finally: L.me(f"pkill -CONT -f {WORKER}; true")
        who = T.people()
        if who["voco"] != 1 or who["workers"] != 1: L.check(f"{part.__name__}: one VOCO and one speech worker", False, who)
    if AFTERWARDS: L.check(f"the dictation after each time the speech worker died or stood still arrives whole ({len(AFTERWARDS)} times)", all(AFTERWARDS), f"{sum(AFTERWARDS)} of {len(AFTERWARDS)}"); AFTERWARDS.clear()
    new = [c for c in L.crashes(since) if "SIGKILL" not in c]
    L.check("next: nothing crashed", not new, new); L.close_terminal()
