"""The speech worker killed, crashed or frozen: at rest, while it hears, between Stop and the last words, while it starts,
and while its replacement loads the model with speech already waiting for it. What must hold: VOCO itself keeps running,
the dictation ends with the microphone closed and the person told, or its words arrive whole however late the model is, no
worker is left over, no crash report is kept, and the next dictation works."""
import re, time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def worker(): w = C.kids("worker"); return w[0] if w else None


def at_rest(s):
    """The worker dies while VOCO is idle; the person notices nothing until they dictate."""
    w, n = worker(), C.mark()
    if not w: return L.check(f"worker {s} at rest: a worker to end", False, str(C.ps()))
    r = C.crash(w, s, 100); time.sleep(1.5)
    L.note(f"worker {s} at rest: what VOCO does by itself", f"VOCO runs={bool(C.main())} worker now={C.kids('worker')} told={C.since(n)} {r}")
    got, opened, shut = C.dictate(L.LONGER, 20); e = L.wer(REF, got)
    L.check(f"worker {s} at rest: the next dictation arrives whole", opened is not None and e <= .34 and shut,
            f"microphone after {opened}s, closed={shut}, wer={e:.2f}, told={C.since(n)}, got={got!r}")
    if e > .34: L.q.shot(f"worker-rest-{s}"); L.log(L.perf_events("speech_worker|speech_exchange|dictation_interrupted|stream_failed", 25))


def hearing(s):
    """The worker dies six seconds into a sentence."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin()
    if opened is None: return L.check(f"worker {s} while it hears: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(6.5); typed = L.terminal_text()[len(before):]
    w = worker()
    if not w: return L.check(f"worker {s} while it hears: a worker to end", False, str(C.ps()))
    t = time.monotonic(); C.sig(w, s); shut = C.closed(15); took = time.monotonic() - t; L.log("workers", [(p["pid"], p["state"]) for p in C.ps() if p["kind"] == "worker"])
    speech.wait(); got = C.arrived(before, 8); notes = C.since(n)
    L.check(f"worker {s} while it hears: VOCO ends the dictation and closes the microphone", shut, f"{took:.1f}s after the signal")
    L.check(f"worker {s} while it hears: VOCO still runs", bool(C.main()))
    L.check(f"worker {s} while it hears: the words recognised before it arrive, and none after", len(L.words(got)) >= max(3, len(L.words(typed))) and C.head(REF, got) <= .34,
            f"typed before the signal={typed!r}; in the end={got!r}")
    L.check(f"worker {s} while it hears: the person is told", bool(notes), notes)
    if not shut: L.q.shot(f"worker-hearing-{s}"); L.toggle(); C.closed()
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 20)
    L.check(f"worker {s} while it hears: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s, got={got!r}, told={C.since(n)[len(notes):]}")


def stopping(s, delay):
    """The worker dies just after Stop, before or while the last words go out."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin()
    if opened is None: return L.check(f"worker {s} {delay}s after Stop: the dictation started", False, L.voco_log(15))
    time.sleep(.4); L.say(L.SHORT, gap=0); time.sleep(.5); w = worker()
    L.me(f"voco --toggle; sleep {delay}; kill -{s} {w}"); shut = C.closed(12); got = C.arrived(before, 8); notes = C.since(n)
    whole = "go do you hear" in got.lower()   # to the last letter: a cut word is a lost one
    L.check(f"worker {s} {delay}s after Stop: the words arrive, or VOCO says they didn't", shut and (whole or bool(notes)), f"closed={shut} got={got!r} told={notes}")
    if not shut: L.toggle(); C.closed()


def frozen_hearing():
    """The worker is stopped for ten seconds in the middle of a sentence, then continues."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin()
    if opened is None: return L.check("worker frozen while it hears: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(5); typed = L.terminal_text()[len(before):]; w = worker()
    t = time.monotonic(); C.sig(w, "STOP"); line = []
    while time.monotonic() - t < 10: line.append((round(time.monotonic() - t, 1), L.recording())); time.sleep(.8)
    C.sig(w, "CONT"); speech.wait(); got = C.arrived(before, 10); notes = C.since(n); ended = next((at for at, live in line if not live), None)
    L.note("worker frozen 10 s while it hears: when VOCO gave up", f"microphone closed after {ended}s (never, if None); told={notes}; workers={[(p['pid'], p['state']) for p in C.ps() if p['kind'] == 'worker']}")
    L.check("worker frozen 10 s while it hears: VOCO never shows that it listens while nothing is recognised for long", ended is not None and ended <= 8, f"{line}")
    L.check("worker frozen 10 s while it hears: the words recognised before it arrive", len(L.words(got)) >= max(3, len(L.words(typed))) and C.head(REF, got) <= .34, f"before={typed!r} in the end={got!r}")
    L.check("worker frozen 10 s while it hears: the person is told", bool(notes), notes)
    if L.recording(): L.toggle(); C.closed()
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 20)
    L.check("worker frozen 10 s while it hears: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s, got={got!r}")


def frozen_start():
    """The worker is stopped while VOCO is idle, and the person presses the shortcut."""
    before, n, w = L.terminal_text(), C.mark(), worker(); C.sig(w, "STOP"); time.sleep(.5)
    t = time.monotonic(); L.toggle(); line = []
    while time.monotonic() - t < 13: line.append((round(time.monotonic() - t, 1), L.recording())); time.sleep(.8)
    notes = C.since(n); C.sig(w, "CONT"); time.sleep(1); live = L.recording()
    L.note("worker frozen at rest, then the shortcut: what the person gets", f"microphone over 13 s={line}; told={notes}; still listening={live}; workers={[(p['pid'], p['state']) for p in C.ps() if p['kind'] == 'worker']}")
    L.check("worker frozen at rest, then the shortcut: VOCO doesn't listen for long with nothing recognised, or says so", not live or bool(notes), f"{line} told={notes}")
    if live:
        L.say(L.SHORT); time.sleep(.7); L.toggle(); got = C.arrived(before); C.closed()
        L.note("worker frozen at rest, then the shortcut: words spoken once it continued", repr(got))
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 20)
    L.check("worker frozen at rest, then the shortcut: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s, got={got!r}, told={C.since(n)}")


def reload_rate(times):
    """How often the first dictation after the worker died at rest arrives: the model loads while the person speaks."""
    good, lines = 0, []
    for i in range(times):
        w, m = worker(), C.mark()
        if not w: lines.append("no worker"); C.restore("no worker"); continue
        C.crash(w, "KILL", 20); time.sleep(.5 + i % 3); got, opened, shut = C.dictate(L.LONGER, 15); e = L.wer(REF, got); good += e <= .34; lines.append((round(e, 2), C.since(m)))
        if not shut and L.recording(): L.toggle(); C.closed()
        time.sleep(1)
    starts = re.findall(r'"ipc_total_us":(\d+),"op":"start"', L.perf_events('"op":"start"', times))
    L.check(f"worker killed at rest, {times} times: the first dictation after it arrives each time", good == times, f"{good} of {times}: {lines}; the session starts, which load the model, took {[round(int(x) / 1e6, 2) for x in starts]} s")


def loading(where, hold_, speak=L.LONGER):
    """The model takes hold_ seconds longer to load, after the worker died or as VOCO starts, and the person dictates at once.
    Up to a minute VOCO keeps what is said and types it then; after that it must give up and say so."""
    name = f"the model loads {hold_} s late {'after the worker died' if where == 'rest' else 'as VOCO starts'}, with speech waiting"; m = C.mark(); before = L.terminal_text(); late = hold_ > 60
    if where == "rest": C.hold(hold_); time.sleep(.6)
    else: C.stop_all(); C.hold(hold_, kill=False); C.start(ready=False); L.ready(30); time.sleep(4)
    t = time.monotonic(); opened = C.begin(12)
    if opened is None: return L.check(f"{name}: the dictation started", False, f"{L.voco_log(12)} told={C.since(m)}")
    time.sleep(.4); L.say(speak); time.sleep(.6); ended = None
    if late: ended = L.wait("VOCO to give up", lambda: not L.recording(), 70, 1) and round(time.monotonic() - t)
    else: L.toggle(); C.closed()
    L.wait("the words", lambda: len(L.terminal_text()) > len(before) + 8, max(5, hold_ + 15 - (time.monotonic() - t)) if not late else 5, 1)
    got = C.arrived(before, 30); e = L.wer(L.reference(speak), got); notes = C.since(m); shown = C.said(m, "model is loading")
    if late: L.check(f"{name}: VOCO gives up after a minute, closes the microphone and says so", ended is not None and 50 <= ended <= 75 and C.said(m, "loading", "start again"), f"microphone closed after {ended} s; told={notes} got={got!r}"); time.sleep(max(0, hold_ + 8 - (time.monotonic() - t)))
    else: L.check(f"{name}: every word arrives, and the person was told why it takes long", e <= .34 and shown, f"wer={e:.2f} told={notes} got={got!r}")
    if L.recording(): L.toggle(); C.closed()
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 20)
    L.check(f"{name}: the next dictation works", opened is not None and shut and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s, got={got!r}, told={C.since(m)[len(notes):]}")


def killed_loading():
    """The replacement worker dies too, in the middle of its load, while the person speaks."""
    n, before = C.mark(), L.terminal_text(); C.hold(40); time.sleep(.6); opened = C.begin(12)
    if opened is None: return L.check("the replacement worker killed while it loads: the dictation started", False, L.voco_log(12))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(7); w = worker(); C.sig(w, "KILL"); shut = C.closed(8); speech.wait(); notes = C.since(n); got = C.arrived(before, 5)
    L.check("the replacement worker killed while it loads: the dictation ends and the person is told, or its words arrive", (shut and C.said(n, "interrupted")) or L.wer(REF, got) <= .34, f"closed={shut} told={notes} got={got!r}")
    if L.recording(): L.toggle(); C.closed()
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 20)
    L.check("the replacement worker killed while it loads: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s, got={got!r}, told={C.since(n)[len(notes):]}")


def starting(s, delay):
    """The worker dies while VOCO starts and the model loads."""
    C.stop_all(); n = C.mark(); t = time.monotonic(); C.start(ready=False)
    w = L.wait("the worker to appear", worker, 30, .2); born = time.monotonic() - t
    if not w: return L.check(f"worker {s} {delay}s into start-up: a worker to end", False, L.voco_log(20))
    time.sleep(delay); C.sig(w, s); time.sleep(8)
    state = [(p["pid"], p["state"]) for p in C.ps() if p["kind"] == "worker"]
    L.note(f"worker {s} {delay}s into start-up: what VOCO does", f"worker appeared {born:.1f}s after launch; VOCO runs={bool(C.main())}; workers now={state}; told={C.since(n)}; VOCO said: {L.voco_log(6)[-500:]}")
    got, opened, shut = C.dictate(L.SHORT, 40)
    L.check(f"worker {s} {delay}s into start-up: dictation works afterwards", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s, got={got!r}, told={C.since(n)}")


def run(P):
    since = L.now(); C.setup(); C.restore("before the worker scenario")
    if not L.open_terminal(): return
    if P.get("rate", 8): C.step("worker killed at rest, again and again", reload_rate, P.get("rate", 8))
    for where, d in P.get("loading", [["rest", 8], ["rest", 35], ["start", 20], ["rest", 75]]): C.step(f"the model loads {d} s late ({where})", loading, where, d)
    C.step("the replacement killed while it loads", killed_loading)
    for s in P.get("signals", ["KILL", "SEGV"]):
        C.step(f"worker {s} at rest", at_rest, s)
        C.step(f"worker {s} while it hears", hearing, s)
    for s, d in P.get("stops", [["KILL", 0], ["KILL", 0.15], ["KILL", 0.4], ["SEGV", 0.1], ["ABRT", 0.3]]):
        C.step(f"worker {s} {d}s after Stop", stopping, s, d)
    if P.get("frozen", True):
        C.step("worker frozen while it hears", frozen_hearing)
        C.step("worker frozen at rest", frozen_start)
    for s, d in P.get("startup", [["KILL", 0.5], ["SEGV", 2.5]]):
        C.step(f"worker {s} in start-up", starting, s, d)
    found = C.dumps(since); L.check("worker: the system keeps no dump and no report of it", not found, str(found))
    L.note("worker: VOCO's own record of its worker", L.perf_events("speech_worker_failed", 40)[-1400:])
    C.finish("chaos_worker", since)
