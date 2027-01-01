"""The processes of VOCO's window (WebKit's web process and network process) killed, crashed or frozen: at rest, while
VOCO hears, and with the shortcut pressed while the window loads again. What must hold: VOCO reloads its window (three
times in five minutes, then says it stopped working and how to go on, again at each press and each start), the microphone
closes, the words so far are in Review at once and the notice names it, and the next dictation works. On GNOME Wayland
the bus is recorded, to see whether VOCO refuses a press that the panel companion hands it while the window loads."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def fresh():
    """A new VOCO, so that the three reloads it allows in five minutes are all unused."""
    C.stop_all(); C.start()


def back(kind, old, seconds=20):
    """Seconds until VOCO has a new process of that kind, or None."""
    t = time.monotonic()
    ok = L.wait(f"a new {kind} process", lambda: [p for p in C.kids(kind) if p not in old], seconds, .4)
    return round(time.monotonic() - t, 1) if ok else None


def rest(kind, s, press=False, wait_=.3):
    """The process dies while VOCO is idle. With press, the person presses the shortcut wait_ seconds later, while the window loads."""
    old, n, before = C.kids(kind), C.mark(), L.terminal_text(); name = f"{kind} process {s} at rest" + (f", shortcut {wait_} s later" if press else "")
    if not old: return L.check(f"{name}: a process to end", False, str(C.ps()))
    if s == "KILL": C.sig(old[0], s)
    else: C.crash(old[0], s, 100)   # chaos_crash measures how long the dump of a crash keeps it
    if press:
        time.sleep(wait_); L.toggle(); live = L.wait("the microphone", L.recording, 15, .3); took = back(kind, old, 5)
        L.note(f"{name}: what the press did", f"microphone open={bool(live)}; told={C.since(n)}")
        if live:
            time.sleep(.5); L.say(L.SHORT); time.sleep(.7); L.toggle(); got = C.arrived(before); C.closed()
            L.check(f"{name}: the dictation that press started arrives", L.good(L.reference(L.SHORT), got), repr(got))
    else:
        took = back(kind, old); time.sleep(2)
    L.check(f"{name}: VOCO runs and has its window's process again", bool(C.main()) and bool(C.kids("web")), f"new process after {took}s; web={C.kids('web')} net={C.kids('net')}; told={C.since(n)}")
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r} told={C.since(n)}")
    if opened is None: L.q.shot(f"{kind}-{s}-rest"); L.log(L.voco_log(25))


def swallowed(delays, starts):
    """Presses while the window loads again after a crash, and while VOCO starts: each must reach VOCO or, before VOCO has
    the shortcut, the app. A press that opens no microphone and leaves no x in the app went nowhere, and nobody was told."""
    rows, lost, refused, wayland = [], 0, 0, C.companion_types()
    for i, (what, d) in enumerate([("window", d) for d in delays] + [("start", d) for d in starts]):
        C.target()
        if what == "start": C.stop_all()
        elif i % 3 == 0: fresh()
        if wayland: C.watch_bus()
        before, n = L.terminal_text(), C.mark()
        if what == "start": C.start(ready=False); L.wait("VOCO", L.voco_pid, 10, .1)
        else: C.sig(C.one("web"), "KILL")
        time.sleep(d); L.toggle(); live = bool(L.wait("the microphone", L.recording, 6, .3)); app = L.terminal_text()[len(before):]
        asked = C.probe("actions") or [] if wayland else []; no = [a for a in asked if a[1] == "Action" and a[2] == "false"]
        again = [a for a in asked if a[1] == "ReserveShortcut" and a[2] == "true" and no and a[0] > no[0][0]]
        gone = not live and "x" not in app.lower() and not C.since(n); lost += gone; refused += bool(no)
        rows.append({"after": what, "pressed s later": d, "microphone": live, "the app got": app, "told": C.since(n), "VOCO refused the press": bool(no), "and took the shortcut back s later": round(again[0][0] - no[0][0], 2) if again else None})
        if live: L.toggle(); C.closed()
        if what == "start": L.ready(60); time.sleep(5)
    if wayland: C.watch_bus(False)
    for r in rows: L.log(r)
    windows = [r for r in rows if r["after"] == "window"]
    L.check(f"{len(rows)} presses while VOCO's window loads: none is lost without a word", not lost, f"{lost} of {len(rows)} went nowhere, VOCO refused {refused} on the bus: {rows}")
    L.note("presses while the window loads again after a crash: how many started a dictation", f"{sum(r['microphone'] for r in windows)} of {len(windows)}")


def hearing(kind, s):
    """The process dies six seconds into a sentence."""
    before, n, rev = L.terminal_text(), C.mark(), C.ids(); opened = C.begin(); name = f"{kind} process {s} while VOCO hears"
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(6.5); typed = L.terminal_text()[len(before):]; old = C.one(kind)
    t = time.monotonic(); C.sig(old, s); s == "SEGV" and (time.sleep(.05), C.sig(old, s)); shut = C.closed(60 if s in ("SEGV", "ABRT") else 15); took = time.monotonic() - t
    if kind == "web":
        # Before the clip ends and before any new start: the words must be safe and named at once.
        L.wait("the notice", lambda: C.said(n, "interrupted"), 8, .5); told = time.monotonic() - t; notes, kept = C.since(n), C.kept_since(rev)
        L.check(f"{name}: the microphone closes within 3 s", shut and took <= 3, f"{took:.1f}s after the signal")
        L.check(f"{name}: the person is told within 8 s, and that the words are in Review", C.said(n, "interrupted") and C.said(n, "Review") and told <= 8, f"looked {told:.1f}s after the signal: {notes}")
        L.check(f"{name}: the words so far are in Review by then", C.covers(kept, typed, REF), f"typed={typed!r}; Review={kept!r}")
        speech.wait()
    else:
        speech.wait(); got = C.arrived(before, 6); notes = C.since(n); kept = C.kept_since(rev); e = L.wer(REF, got)
        L.note(f"{name}: what happened", f"microphone closed by itself={shut} after {took:.1f}s; told={notes}; typed before={typed!r}; in the end={got!r} (wer {e:.2f}); Review={kept!r}; web={C.kids('web')} net={C.kids('net')}")
        if not shut: L.toggle(); C.closed(); got = C.arrived(before, 8); e = L.wer(REF, got)
        L.check(f"{name}: the dictation goes on whole, or ends with the person told and the words kept", e <= .34 or (bool(notes) and (bool(kept) or C.head(REF, got) <= .34)), f"wer={e:.2f} told={notes} got={got!r} Review={kept!r}")
    if L.recording(): L.toggle(); C.closed()
    L.check(f"{name}: VOCO still runs", bool(C.main()))
    time.sleep(2); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r} told={C.since(n)[len(notes):]}")
    if opened is None: L.q.shot(f"{kind}-{s}-hearing"); L.log(L.voco_log(25))
    if kind == "web":
        m = C.mark(); fresh(); L.check(f"{name}: a later start doesn't tell of the same words again", not C.saved(m), C.since(m))


def fourth():
    """Four crashes of the window within five minutes: VOCO stops reloading it and must say so, and say it again when asked."""
    fresh(); n = C.mark(); times = []
    for i in range(4):
        old = C.kids("web")
        if not old: break
        C.sig(old[0], "KILL"); times.append(back("web", old, 12)); time.sleep(2)
    L.check("the window's process killed four times in five minutes: VOCO says it stopped working", C.said(n, "stopped working"), f"new process after {times}; told={C.since(n)}")
    m = C.mark(); before = L.terminal_text(); L.toggle(); time.sleep(3); live = L.recording(); L.q.shot("window-stays-closed")
    L.check("after the fourth crash: the shortcut opens no microphone and says what to do", not live and C.said(m, "stopped working", "open it again"), f"VOCO runs={bool(C.main())}; microphone={live}; told={C.since(m)}; the app got {L.terminal_text()[len(before):]!r}")
    if live: L.toggle(); C.closed()
    m = C.mark(); r = C.second(); time.sleep(1); L.check("after the fourth crash: opening VOCO again says what to do", C.said(m, "stopped working", "open it again"), f"the second start: {r}; told={C.since(m)}")
    # The notification goes after some seconds; what the top bar says stays.
    time.sleep(22); L.q.shot("window-stays-closed-30s"); bar = L.screen_words()
    L.check("after the fourth crash: the top bar doesn't say that VOCO is starting", "Starting" not in bar, f"30 s later the screen reads {bar[:300]!r}")
    if L.DE == "gnome": L.check("after the fourth crash: the top bar says Quit and reopen VOCO, uncut", "Quit and reopen VOCO" in bar, f"the screen reads {bar[:300]!r}")
    # The remedy VOCO names: quit it and open it again.
    L.quit_voco(); gone = not C.main(); C.start(); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check("after the fourth crash: quitting and opening VOCO again brings dictation back", gone and opened is not None and L.good(L.reference(L.SHORT), got), f"quit={gone} microphone after {opened}s got={got!r}")


def frozen(kind):
    """The window's process is stopped for ten seconds in the middle of a sentence, then continues."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin(); name = f"{kind} process frozen 10 s while VOCO hears"
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(5); typed = L.terminal_text()[len(before):]; old = C.one(kind)
    C.sig(old, "STOP"); time.sleep(10); mid = L.recording(); C.sig(old, "CONT"); speech.wait(); time.sleep(4); live = L.recording(); notes = C.since(n)
    if live: L.toggle(); C.closed()
    got = C.arrived(before, 8); e = L.wer(REF, got)
    L.note(f"{name}: what happened", f"microphone open during the freeze={mid}, afterwards={live}; told={notes}; typed before={typed!r}; in the end={got!r} (wer {e:.2f}); same process={old in C.kids(kind)}")
    L.check(f"{name}: it ended the dictation and said so, or the words are whole", (not live and bool(notes)) or e <= .34, f"listening={live} told={notes} wer={e:.2f}")
    L.check(f"{name}: no stray or doubled words", C.head(REF, got) <= .34, repr(got))
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}")


def run(P):
    since = L.now(); C.setup(); fresh()
    if not L.open_terminal(): return
    if P.get("swallowed", True): C.step("presses while the window loads", swallowed, P.get("delays", [.1, .3, .45, .6, .75, .9, 1.05, 1.2, 1.5]), P.get("starts", [1.0, 1.3, 1.6]))
    for i, d in enumerate(P.get("presses", [])):
        if i % 3 == 0: fresh()
        C.step(f"web KILL at rest, shortcut {d} s later", rest, "web", "KILL", True, d)
    for i, s in enumerate(P.get("hearing", ["SEGV", "KILL", "SEGV"])): fresh(); C.step(f"web {s} while VOCO hears #{i + 1}", hearing, "web", s)
    C.step("four crashes of the window", fourth)
    if P.get("net", True):
        fresh(); C.step("net KILL at rest", rest, "net", "KILL")
        fresh(); C.step("net KILL while VOCO hears", hearing, "net", "KILL")
    if P.get("frozen", True):
        fresh(); C.step("web frozen while VOCO hears", frozen, "web")
        C.step("net frozen while VOCO hears", frozen, "net")
    L.note("window: crashes the system recorded", "\n".join(L.crashes(since))[-900:])
    C.finish("chaos_webkit", since)
