"""The processes of VOCO's window (WebKit's web process and network process) killed, crashed or frozen: at rest, while
VOCO hears, and with the shortcut pressed while the window loads again. What must hold: VOCO reloads its window (three
times in five minutes, then says it stopped working), the microphone closes, the words so far are in Review, the person
is told, and the next dictation works."""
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


def hearing(kind, s):
    """The process dies six seconds into a sentence."""
    before, n, rev = L.terminal_text(), C.mark(), C.ids(); opened = C.begin(); name = f"{kind} process {s} while VOCO hears"
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(6.5); typed = L.terminal_text()[len(before):]; old = C.kids(kind)
    t = time.monotonic(); C.sig(old[0], s); s == "SEGV" and (time.sleep(.05), C.sig(old[0], s)); shut = C.closed(100 if s in ("SEGV", "ABRT") else 15); took = time.monotonic() - t; speech.wait(); got = C.arrived(before, 6); notes = C.since(n)
    kept = C.kept_since(rev)
    if kind == "web":
        L.check(f"{name}: the microphone closes", shut, f"{took:.1f}s after the signal")
        L.check(f"{name}: the person is told", C.said(n, "interrupted"), notes)
        L.check(f"{name}: the words so far are in Review", bool(kept) and C.head(REF, kept) <= .34 and len(L.words(kept)) >= len(L.words(typed)) - 3, f"typed={typed!r}; Review={kept!r}")
    else:
        e = L.wer(REF, got)
        L.note(f"{name}: what happened", f"microphone closed by itself={shut} after {took:.1f}s; told={notes}; typed before={typed!r}; in the end={got!r} (wer {e:.2f}); Review={kept!r}; web={C.kids('web')} net={C.kids('net')}")
        if not shut: L.toggle(); C.closed(); got = C.arrived(before, 8); e = L.wer(REF, got)
        L.check(f"{name}: the dictation goes on whole, or ends with the person told and the words kept", e <= .34 or (bool(notes) and (bool(kept) or C.head(REF, got) <= .34)), f"wer={e:.2f} told={notes} got={got!r} Review={kept!r}")
    if L.recording(): L.toggle(); C.closed()
    L.check(f"{name}: VOCO still runs", bool(C.main()))
    time.sleep(2); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r} told={C.since(n)[len(notes):]}")
    if opened is None: L.q.shot(f"{kind}-{s}-hearing"); L.log(L.voco_log(25))


def fourth():
    """Four crashes of the window within five minutes: VOCO stops reloading it and must say so."""
    fresh(); n = C.mark(); times = []
    for i in range(4):
        old = C.kids("web")
        if not old: break
        C.sig(old[0], "KILL"); times.append(back("web", old, 12)); time.sleep(2)
    notes = C.since(n)
    L.check("the window's process killed four times in five minutes: VOCO says it stopped working", C.said(n, "stopped working"), f"new process after {times}; told={notes}")
    before = L.terminal_text(); L.toggle(); time.sleep(3); live = L.recording(); L.q.shot("window-stays-closed")
    L.note("after the fourth crash: what the person has", f"VOCO runs={bool(C.main())}; the shortcut opens the microphone={live}; told={C.since(n)}; the app got {L.terminal_text()[len(before):]!r}; worker={C.kids('worker')}")
    L.check("after the fourth crash: the microphone is not open", not live)
    if live: L.toggle(); C.closed()
    # The notification goes after some seconds; what the top bar says stays.
    time.sleep(25); L.q.shot("window-stays-closed-30s"); bar = L.screen_words()
    L.check("after the fourth crash: the top bar doesn't say that VOCO is starting", "Starting" not in bar, f"30 s later the screen reads {bar[:300]!r}")
    # The remedy VOCO names: quit it and open it again.
    L.quit_voco(); gone = not C.main(); C.start(); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check("after the fourth crash: quitting and opening VOCO again brings dictation back", gone and opened is not None and L.good(L.reference(L.SHORT), got), f"quit={gone} microphone after {opened}s got={got!r}")


def frozen(kind):
    """The window's process is stopped for ten seconds in the middle of a sentence, then continues."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin(); name = f"{kind} process frozen 10 s while VOCO hears"
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(5); typed = L.terminal_text()[len(before):]; old = C.kids(kind)
    C.sig(old[0], "STOP"); time.sleep(10); mid = L.recording(); C.sig(old[0], "CONT"); speech.wait(); time.sleep(4); live = L.recording(); notes = C.since(n)
    if live: L.toggle(); C.closed()
    got = C.arrived(before, 8); e = L.wer(REF, got)
    L.note(f"{name}: what happened", f"microphone open during the freeze={mid}, afterwards={live}; told={notes}; typed before={typed!r}; in the end={got!r} (wer {e:.2f}); same process={C.kids(kind) == old}")
    L.check(f"{name}: it ended the dictation and said so, or the words are whole", (not live and bool(notes)) or e <= .34, f"listening={live} told={notes} wer={e:.2f}")
    L.check(f"{name}: no stray or doubled words", C.head(REF, got) <= .34, repr(got))
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}")


def frozen_rest():
    """The web process is stopped while VOCO is idle; the person presses the shortcut once; seven seconds later it continues."""
    n, old, before = C.mark(), C.kids("web"), L.terminal_text(); C.sig(old[0], "STOP"); time.sleep(3); L.toggle(); time.sleep(2); early = L.recording(); time.sleep(5)
    C.sig(old[0], "CONT"); time.sleep(3.5); live = L.recording()
    L.note("web process frozen 10 s at rest, the shortcut pressed once meanwhile", f"microphone 2 s after the press={early}; once it continues={live}; told={C.since(n)}; the app got {L.terminal_text()[len(before):]!r}")
    if live: L.toggle(); C.closed()


def run(P):
    since = L.now(); C.setup(); fresh()
    if not L.open_terminal(): return
    L.note("VOCO's processes", str([(p["kind"], p["pid"], p["parent"]) for p in C.ps() if p["kind"] in ("voco", "worker", "web", "net")]))
    C.step("web KILL at rest", rest, "web", "KILL")
    for i, d in enumerate(P.get("presses", [0.02, 0.1, 0.3, 0.6, 1.0, 1.6])):
        if i % 3 == 0: fresh()
        C.step(f"web KILL at rest, shortcut {d} s later", rest, "web", "KILL", True, d)
    if P.get("signals", True): fresh(); C.step("web SEGV while VOCO hears", hearing, "web", "SEGV")
    C.step("four crashes of the window", fourth)
    fresh(); C.step("net KILL at rest", rest, "net", "KILL")
    fresh(); C.step("net KILL while VOCO hears", hearing, "net", "KILL")
    fresh(); C.step("net KILL at rest, shortcut at once", rest, "net", "KILL", True)
    fresh(); C.step("web KILL while VOCO hears", hearing, "web", "KILL")
    if P.get("frozen", True):
        fresh(); C.step("web frozen while VOCO hears", frozen, "web")
        C.step("net frozen while VOCO hears", frozen, "net")
        C.step("web frozen at rest", frozen_rest)
    L.note("window: crashes the system recorded", "\n".join(L.crashes(since))[-900:])
    C.finish("chaos_webkit", since)
