"""Somebody talks without a pause and presses the shortcut as the mood takes them, 0.2 to 3 s apart, while phrases are being
typed: each press must reach VOCO and do its one thing, no x or escape code may land among the words, and VOCO must end as
the number of presses asks. How much of what was typed was said is counted beside it. Several blocks, each with its own seed.
Params: blocks, presses (in each), seed."""
import difflib, random, threading, time
import vmlib as L
from scenarios import toggle_lib as T

GAPS = [.2, .24, .3, .4, .55, .8, 1.2, 1.8, 2.6, 3.4]


class Voice:
    """The recorded voice, clip after clip, until it is told to stop. said: every clip it began."""
    def __init__(s): s.off, s.now, s.said = threading.Event(), None, []; s.t = threading.Thread(target=s.talk, daemon=True); s.t.start()
    def talk(s):
        while not s.off.is_set():
            for i in L.LONG:
                if s.off.is_set(): return
                s.said.append(i); s.now = L.play(L.clip(i)); s.now.wait()
    def stop(s):
        s.off.set()
        if s.now: s.now.terminate()
        s.t.join(20)


def run(P):
    if not T.trace_on() or not L.open_terminal(): return
    since = L.now(); T.notes_on(); rows, bad = [], []; n = P.get("presses", 50)
    for b in range(P.get("blocks", 3)):
        seed = P.get("seed", 1) * 100 + b; r = random.Random(seed); before, m, at = L.terminal_text(), T.mark(), T.wall(); voice = Voice(); time.sleep(.6); sent, on, t0, held = [], False, None, 0.0
        for _ in range(n):
            gap = r.choice(GAPS); a = time.monotonic(); T.press(r.choice([.013, .05, .1])); sent.append(gap)
            if on: held += a - t0
            on, t0 = not on, a
            if (w := a + gap - time.monotonic()) > 0: time.sleep(w)
        if on: held += time.monotonic() - t0
        ev = T.quiet(m, 2.5, 12); c = T.tally(ev); rec, thinks = L.recording(), T.belief(ev); voice.stop(); said = T.told(at); took = c["entered"] - c["debounced"] - c["late-stop"]
        seen = [u for e, _, u in ev if e == "eval_toggle_entered"]; near = [y - x for x, y in zip(seen, seen[1:]) if y - x < 150]
        if rec: T.press(); closed = bool(L.wait("the microphone to close", lambda: not L.recording(), 15, .4))
        else: closed = True
        got = L.settle(L.terminal_text, L.terminal_text(), 12)[len(before):]; words = L.words(got)
        # Were the words said? Letter by letter against the clips as they were spoken, in runs of four and more: two dictations run
        # together in one word, and a word cut at a dictation's edge may be heard as another.
        ref = "".join(L.words(L.reference(voice.said))); typed = "".join(words); same = sum(x.size for x in difflib.SequenceMatcher(None, ref, typed, autojunk=False).get_matching_blocks() if x.size > 3)
        # A Stop that ends in a notice refuses the start that waits, and says so: the count of presses then no longer says how VOCO ends.
        refused = [s for s in said if "hasn't started the next" in s or "already stopped" in s]; want = took % 2 == 1
        rows.append((seed, n, T.reached(c), c["debounced"], c["socket-repeat"], c["starts"], c["stops"], int(rec), len(refused), round(held), len(words), round(same / max(1, len(typed)), 2)))
        faults = [w for w, so in (("a press that never reached VOCO", T.reached(c) != n), ("a press taken and dropped", T.unhanded(c) != 0), ("the window missed a press", c["emitted"] != c["renderer"]),
                  ("the shortcut's key among the words", T.leak(got, True)), ("VOCO doesn't end as the presses ask", not refused and rec != (want if not c["socket-repeat"] else rec)), ("its view and the microphone differ", (rec and thinks == "idle") or (not rec and thinks == "recording")),
                  ("one press didn't close the microphone", not closed), ("two presses 200 ms apart taken for one", T.MOD and c["debounced"] > 0 and not near)) if so]
        if faults: bad.append((seed, faults, T.line(c), f"listening={rec} wanted={want} thought={thinks} closest={sorted(near)[:4]} told={said[:4]}")); L.q.shot(f"flow-{seed}"); L.log("the gaps:", sent); L.log("the text:", got[-900:]); L.log("VOCO traced:", [(e, u) for e, _, u in ev if e in T.SHORT][-50:])
        L.log(f"flow {seed} typed:", got[:1200])
        if L.recording(): T.restart_voco()
        time.sleep(2.5); T.one_dictation(f"flow {seed}: the next dictation is whole")
    L.check(f"{len(rows) * n} presses at random over somebody who talks on: each reaches VOCO and does one thing, none lands in the app, VOCO ends as they ask", not bad, f"{len(rows) - len(bad)} of {len(rows)} blocks; wrong: {bad}")
    L.note("flow: (seed, presses, reached, debounced, taken for a repeat, starts, stops, listening at the end, starts refused with a notice, s VOCO was asked to listen, words typed, share of their letters that were said)", rows)
    who = T.people(); L.check("flow: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1, who)
    L.check("flow: nothing crashed", not L.crashes(since), L.crashes(since)); L.close_terminal()
