"""The shortcut pressed while VOCO is still starting: once, twice (start, then stop) and with speech right behind
it. A press VOCO took must not vanish, a pair must leave the microphone closed, and a dictation begun in VOCO's
first seconds must arrive whole. Presses VOCO never saw (it had not taken the key yet) are counted, not judged."""
import time
import vmlib as L
from scenarios import toggle_lib as T


def moment(ev, name, backend=None):
    """Milliseconds after VOCO's start at which it first traced this event, or None."""
    return next((t for e, b, t in ev if e == name and (backend is None or b == backend)), None)


def fresh_start(delay, k, gap=.35):
    """Ends VOCO, starts it as at login, and presses the shortcut k times from `delay` seconds after the start."""
    L.quit_voco(); time.sleep(1.2); before, m = L.terminal_text(), T.mark()
    L.start_voco(); t = time.monotonic(); time.sleep(delay)
    for i in range(k):
        if (w := t + delay + i * gap - time.monotonic()) > 0: time.sleep(w)
        T.press()
    return before, m


def measured(before, m, k, delay):
    pid = L.ready(90); ev = T.quiet(m, 3.0, 45); c = T.tally(ev); rec = L.recording(); new = T.new_text(before)
    first = next((t for e, _, t in ev if e in ("hotkey_event_received_global_shortcut", "hotkey_event_received_evdev", "socket_toggle_received", "bus_toggle_received", "eval_toggle_entered")), None)
    handed = c["entered"] - c["debounced"] - c["locked"] - c["panel-muted"] - c["ibus-muted"]
    return dict(delay=delay, k=k, pid=bool(pid), reached=T.reached(c), handed=handed, in_app=new.lower().count("x") if T.MOD else 0, other_text=T.leak(new.replace("x", "").replace("X", "")),
                first_ms=first, ready_ms=moment(ev, "frontend_hotkey_handler_ready"), buffered=c["buffered"], replayed=c["replayed"], emitted=c["emitted"],
                renderer=c["renderer"], starts=c["starts"], live=c["live"], stops=c["stops"], listening=rec, thought=T.belief(ev), unhanded=T.unhanded(c), trace=T.line(c))


def presses(P):
    """One press and two presses at each moment of VOCO's start."""
    rows, lost, open_mic, never = [], [], [], []
    for k in (1, 2):
        for delay in P.get("delays", [0.2, 0.6, 1.0, 1.5, 2.2, 3.2, 4.5]):
            before, m = fresh_start(delay, k); r = measured(before, m, k, delay); rows.append(r)
            if not r["pid"]: never.append(r)
            # Every press VOCO took in must be acted on: an odd number leaves it listening, an even number at rest.
            want = r["handed"] % 2 == 1
            if r["unhanded"] or r["emitted"] > r["renderer"] or (want and not r["listening"]): lost.append(r)
            if r["listening"] and not want: open_mic.append(r)
            if r["listening"]:
                T.press(); closed = bool(L.wait("the microphone to close", lambda: not L.recording(), 15, .5))
                if not closed: lost.append({**r, "next_press": "did not stop it"})
    L.check(f"VOCO starts again after each of {len(rows)} starts with the shortcut pressed", not never, f"{never[:3]}")
    L.check("a press VOCO took while it was starting is acted on, never dropped", not lost, f"{len(lost)} of {len(rows)}: {lost[:5]}")
    L.check("two presses while VOCO starts (start, stop) leave the microphone closed", not open_mic, f"{len(open_mic)} of {sum(r['k'] == 2 for r in rows)}: {open_mic[:5]}")
    unseen = [(r["delay"], r["k"], r["reached"], r["in_app"]) for r in rows if r["reached"] < r["k"]]
    L.note("presses VOCO never saw: (seconds after start, pressed, reached VOCO, letters in the app)", unseen)
    L.note("start-up presses: (s after start, pressed, reached, first press at ms, window ready at ms, kept for the window, replayed, toggles, starts, listening)",
           [(r["delay"], r["k"], r["reached"], r["first_ms"], r["ready_ms"], r["buffered"], r["replayed"], r["emitted"], r["starts"], int(r["listening"])) for r in rows])
    gone = [(r["delay"], r["k"], r["reached"], r["in_app"]) for r in rows if T.MOD and r["reached"] + r["in_app"] < r["k"]]
    L.note("presses that reached neither VOCO nor the app", gone)


def first_words(P):
    """A dictation begun in VOCO's first seconds: by someone who waits for the microphone, and by someone who doesn't."""
    ref = L.reference(L.LONGER)
    for patient in (True, False):
        for delay in P.get("speak_delays", [1.0, 2.5, 4.5]):
            before, m = fresh_start(delay, 1); t = time.monotonic()
            opened = L.wait("the microphone", L.recording, 25 if patient else .8, .15); took = time.monotonic() - t
            name = f"{'waits for the microphone' if patient else 'speaks 0.8 s after the press'}, pressed {delay} s after VOCO's start"
            if patient and not opened:
                ev = T.events(m); c = T.tally(ev)
                L.check(f"{name}: the press starts a dictation", False if T.reached(c) else None, f"reached={T.reached(c)} letters-in-the-app={T.new_text(before).lower().count('x')} {T.line(c)}"); L.ready(90); time.sleep(4); continue
            L.say(L.LONGER); time.sleep(.7); live = L.recording(); T.press()
            got = L.settle(L.terminal_text, before, 30)[len(before):]; time.sleep(1.5); still = L.recording(); e = L.wer(ref, got)
            ev = T.quiet(m, 2.0, 20); c = T.tally(ev)
            detail = f"microphone open after {took:.1f}s live-at-stop={live} still-listening={still} wer={e:.2f} got={got!r} {T.line(c)}"
            if patient: L.check(f"{name}: the words arrive whole", live and not still and e <= .34 and not T.leak(got, True), detail)
            else:
                # Words spoken before the microphone was open can't arrive; what must hold is that VOCO ends at rest.
                L.note(f"{name}", detail)
                if T.reached(c) >= 2 and c["debounced"] == 0: L.check(f"{name}: both presses reached VOCO and it ends at rest", not still, detail)
            if L.recording(): T.press(); time.sleep(4)
            L.ready(90); time.sleep(3)


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now()
    for part in (presses, first_words):
        if part.__name__ in P.get("skip", []): continue
        L.log("part", part.__name__); part(P)
    L.ready(90); time.sleep(5)
    who = T.people()
    L.check("start-up: one VOCO and one speech worker afterwards", who["voco"] == 1 and who["workers"] == 1, who)
    L.check("start-up: nothing crashed", not L.crashes(since), L.crashes(since))
    T.one_dictation("start-up: the next dictation is whole")
    L.close_terminal()
