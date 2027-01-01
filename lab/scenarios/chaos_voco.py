"""VOCO itself killed, crashed or frozen: while it hears, at rest, between Stop and the last words, at the instant it
holds Shift for a paste, and while it starts; then thirty kills in a row at random moments. What must hold: nothing of
it stays behind (worker, window, keyboard, an open microphone, a held Shift), the next start is clean, has the words in
Review and says so, and the state folder stays bounded."""
import random, time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def hearing(s, linger=False):
    """VOCO dies seven seconds into a sentence, with words already typed."""
    before, n, rev = L.terminal_text(), C.mark(), C.ids(); opened = C.begin()
    if opened is None: return L.check(f"voco {s} while it hears: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(7); typed = L.terminal_text()[len(before):]
    t0 = L.now(); r = C.crash(C.main(), s, 100); left = C.left_behind(2.5)
    L.check(f"voco {s} while it hears: nothing of it is left and the microphone is released", C.clean(left), f"{r} {left}")
    speech.wait(); letter = C.typed_letter(); j = C.journal()
    L.check(f"voco {s} while it hears: the keyboard still types lower case", letter == "a", repr(letter))
    L.note(f"voco {s} while it hears: what the crash looks like", f"told={C.since(n)}; journal={j.get('files')}; the system recorded={L.crashes(t0)}")
    if linger:
        L.q.shot(f"voco-dead-{s}"); time.sleep(15); back = bool(C.main()); mid = L.terminal_text(); L.toggle(); time.sleep(2.5)
        L.note("after VOCO died: does it come back by itself, and what the shortcut does", f"came back in 20 s={back}; told={C.since(n)}; microphone after the shortcut={L.recording()}; the app got {L.terminal_text()[len(mid):]!r}")
    n2 = C.mark(); C.start(); L.wait("word of the kept dictation", lambda: C.saved(n2), 8, 1); kept = C.kept_since(rev)
    L.check(f"voco {s} while it hears: the next start has the words in Review and says so once", C.covers(kept, typed, REF) and C.saved(n2) == 1, f"typed before={typed!r}; Review={kept!r}; told at the next start={C.since(n2)}")
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 20); j = C.journal()
    L.check(f"voco {s} while it hears: the next start is clean and a dictation works", opened is not None and L.good(L.reference(L.SHORT), got) and len(C.probe("vkbd") or []) <= 1 and j.get("active.json") is None,
            f"microphone after {opened}s got={got!r} keyboards={C.probe('vkbd')} journal={j.get('files')} Review entries={len(C.review())}")


def at_rest(s):
    rev, r = C.ids(), C.crash(C.main(), s, 100); left = C.left_behind(2.5)
    L.check(f"voco {s} at rest: nothing of it is left", C.clean(left), f"{r} {left}")
    C.start()
    L.check(f"voco {s} at rest: the next start is clean and Review gains nothing", bool(C.main()) and bool(C.kids("worker")) and C.ids() == rev, f"Review entries={len(C.review())} VOCO said: {L.voco_log(5)[-400:]}")


def stopping(delay):
    """VOCO dies just after Stop, before or while the last words go out."""
    before, rev = L.terminal_text(), C.ids(); opened = C.begin()
    if opened is None: return L.check(f"voco KILL {delay}s after Stop: the dictation started", False, L.voco_log(15))
    time.sleep(.4); L.say(L.LONGER); time.sleep(.4); pid = C.main()
    L.me(f"voco --toggle; sleep {delay}; kill -KILL {pid}"); t0 = time.monotonic(); left = C.left_behind(2); typed = C.arrived(before, 6)
    orphan = L.wait("the speech worker to end too", lambda: not C.others("worker"), 40, .5); took = round(time.monotonic() - t0, 1); letter = C.typed_letter(); said = C.reports()
    n = C.mark(); C.start(); L.wait("word of the kept dictation", lambda: C.saved(n), 4, 1); kept = C.kept_since(rev); a, b = L.wer(REF, typed), L.wer(REF, kept)
    L.check(f"voco KILL {delay}s after Stop: the words arrived or are in Review", min(a, b) <= .34 and C.head(REF, typed) <= .34,
            f"typed wer={a:.2f} ({len(L.words(typed))} words) Review wer={b:.2f} ({len(L.words(kept))} words) of {len(L.words(REF))}; typed={typed!r}; Review={kept!r}")
    L.check(f"voco KILL {delay}s after Stop: the next start speaks of Review if, and only if, it holds words", C.saved(n) == int(bool(kept)), f"Review={kept!r}; told={C.since(n)}")
    L.check(f"voco KILL {delay}s after Stop: lower case typing, no keyboard and no microphone left", letter == "a" and not left["voco"] and not left["keyboard"] and not left["microphone"], f"{letter!r} {left}")
    L.check(f"voco KILL {delay}s after Stop: its worker ends by itself within 5 s, without a crash report", bool(orphan) and (not left["worker"] or took <= 5) and not said, f"2 s after the kill: {left['worker']}; seen gone after {took} s at the latest; crash reports={said}")


def at_shift(action):
    """VOCO is killed, or frozen for ten seconds, at the instant it holds Shift for a paste."""
    mode = C.shift_mode(); before, rev = L.terminal_text(), C.ids(); opened = C.begin(); name = f"voco {action} at the instant of a paste ({mode})"
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    pid = C.main(); speech = L.play(L.clip(L.LONGER[0])); r = C.strike(mode, pid, action, 25)
    if not r.get("hit"): speech.wait(); return L.check(f"{name}: the instant was found", None, str(r))
    if action == "STOP":
        time.sleep(.6); during = C.typed_letter(); time.sleep(8.5); C.sig(pid, "CONT"); time.sleep(1.5); after = C.typed_letter(); speech.wait(); time.sleep(2)
        live = L.recording()
        if live: L.toggle(); C.closed()
        got = C.arrived(before, 8)
        L.note(f"{name}: while it was frozen the person's own letter a arrived as", f"{during!r} (probe: {r})")
        L.check(f"{name}: once it continues the keyboard types lower case", after == "a", f"{after!r}; still listening afterwards={live}; text={got!r}")
        return
    left = C.left_behind(1.5); letter = C.typed_letter(); stuck = letter != "a"
    L.check(f"{name}: the keyboard still types lower case", not stuck, f"the person's letter a arrived as {letter!r}; probe: {r}; left: {left}")
    speech.wait()
    if stuck:
        # How long does it last, does a new VOCO cure it, can a new VOCO work under it, and what ends it?
        L.q.shot("shift-stuck"); time.sleep(4); later = C.typed_letter(); C.start(); time.sleep(1); restarted = C.typed_letter()
        b2, n2 = L.terminal_text(), C.mark(); opened = C.begin(6); got = ""
        if opened is not None: L.say(L.SHORT); time.sleep(.7); L.toggle(); got = C.arrived(b2, 8)
        if L.recording(): L.me("voco --toggle"); C.closed()
        L.q.chord("shift"); time.sleep(.4); tapped = C.typed_letter()
        L.note(f"{name}: how long Shift stays held", f"4 s later the letter a arrives as {later!r}; after VOCO was started again: {restarted!r}; the new VOCO's shortcut "
               f"opened the microphone={opened is not None} and a dictation gave {got!r}, told={C.since(n2)}; after the person tapped Shift: {tapped!r}")
    if not C.main(): C.start()
    kept = C.kept_since(rev); typed = L.terminal_text()[len(before):]
    L.note(f"{name}: where the words are", f"typed={typed!r}; Review={kept!r}")


def starting(s, delay):
    """VOCO dies while it starts: before its window, while the model loads, or just as it is ready."""
    C.stop_all(); rev = C.ids(); C.start(ready=False); L.me(f"sleep {delay}; pkill -{s} -x voco; sleep 0.05; pkill -{s} -x voco"); left = C.left_behind(12)
    L.check(f"voco {s} {delay}s into start-up: nothing of it is left 12 s later", C.clean(left), left)
    C.start(); got, opened, shut = C.dictate(L.SHORT, 20)
    L.check(f"voco {s} {delay}s into start-up: the next start is clean and dictates", opened is not None and L.good(L.reference(L.SHORT), got) and C.ids() == rev,
            f"microphone after {opened}s got={got!r} VOCO said: {L.voco_log(4)[-300:]}")


def frozen_hearing():
    """VOCO is stopped for ten seconds in the middle of a sentence, then continues."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin()
    if opened is None: return L.check("voco frozen while it hears: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(5); typed = L.terminal_text()[len(before):]; pid = C.main()
    C.sig(pid, "STOP"); time.sleep(10); C.sig(pid, "CONT"); speech.wait(); time.sleep(4); live = L.recording(); notes = C.since(n)
    if live: L.toggle(); C.closed()
    got = C.arrived(before, 8); e = L.wer(REF, got)
    L.note("voco frozen 10 s while it hears: what happened", f"still listening afterwards={live}; told={notes}; typed before={typed!r}; in the end={got!r} (wer {e:.2f})")
    L.check("voco frozen 10 s while it hears: it ended the dictation and said so, or the words are whole", (not live and bool(notes)) or e <= .34, f"listening={live} told={notes} wer={e:.2f}")
    L.check("voco frozen 10 s while it hears: no stray or doubled words", C.head(REF, got) <= .34, repr(got))
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 20)
    L.check("voco frozen 10 s while it hears: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s, got={got!r}")


def frozen_rest():
    """VOCO is stopped while idle, the person presses the shortcut once, and seven seconds later VOCO continues."""
    n, pid, before = C.mark(), C.main(), L.terminal_text(); C.sig(pid, "STOP"); time.sleep(3); L.toggle(); time.sleep(7)
    C.sig(pid, "CONT"); time.sleep(3.5); live = L.recording()
    L.note("voco frozen 10 s at rest, the shortcut pressed once meanwhile", f"7 s after the press, once VOCO continues, the microphone is open={live}; told={C.since(n)}; the app got {L.terminal_text()[len(before):]!r}")
    if live: L.toggle(); C.closed()


def thirty(count):
    """Kill after kill at random moments: starting, loading, at rest, hearing, just after Stop."""
    C.stop_all(); s0, rev, since = C.probe("state"), C.review(), L.now(); random.seed(7); moments = []
    for i in range(count):
        C.start(ready=False); pause = random.choice([.2, .6, 1.2, 2.5, 4, 6, 9, 11]); time.sleep(pause); what = "starting" if pause < 6 else "at rest"
        if pause >= 9:
            L.toggle(); time.sleep(1.2)
            if L.recording():
                L.play(L.clip(L.SHORT[0])); time.sleep(random.choice([.4, 1.5, 2.6])); what = "hearing"
                if i % 2: L.toggle(); time.sleep(random.choice([.05, .2, .5])); what = "after Stop"
        s = "TERM" if i % 9 == 4 else "KILL"   # a crash that writes a dump is chaos_crash's subject
        L.me(f"pkill -{s} -x voco"); moments.append((i, pause, what, s)); time.sleep(.5)
    L.log("the moments:", moments); left = C.left_behind(10)
    L.check(f"{count} kills in a row: nothing of VOCO is left running", C.clean(left), left)
    letter = C.typed_letter(); L.check(f"{count} kills in a row: the keyboard still types lower case", letter == "a", repr(letter))
    C.start(); s1 = C.probe("state"); texts = C.review(); mb = lambda s, k: round(s[k]["bytes"] / 1e6, 2)
    sizes = {k: f"{mb(s0, k)} -> {mb(s1, k)} MB, {s0[k]['files']} -> {s1[k]['files']} files" for k in ("state", "config", "runtime", "webdata", "webcache", "tray")}
    L.check(f"{count} kills in a row: what VOCO keeps stays bounded", len(texts) <= 5 and s1["state"]["bytes"] < 64e6 and s1["runtime"]["files"] <= s0["runtime"]["files"] + 80 and s1["tray"]["files"] <= s0["tray"]["files"] + 4,
            f"{sizes}; Review entries={len(texts)} (was {len(rev)}); runtime names={s1['runtime_names']}; crash-recovery={C.journal().get('files')}; helpers={left['clipboard helpers']}")
    L.note(f"{count} kills in a row: the state folder", str(s1["state"]["list"])[:1200])
    found = C.dumps(since); L.check(f"{count} kills in a row: no crash report names VOCO or its worker", not found, str(found)[:900])
    got, opened, shut = C.dictate(L.SHORT, 20)
    L.check(f"{count} kills in a row: the next start is clean and dictates", opened is not None and L.good(L.reference(L.SHORT), got) and len(C.probe("vkbd") or []) <= 1 and len(C.kids("worker")) == 1,
            f"microphone after {opened}s got={got!r} keyboards={C.probe('vkbd')} workers={C.kids('worker')}")


def run(P):
    since = L.now(); C.setup()
    if not L.open_terminal(): return
    if P.get("uinput"):
        # Without GNOME's panel companion VOCO types with its own keyboard, which a kill takes from the compositor.
        # Nothing then takes the shortcut on GNOME Wayland, so voco --toggle starts and stops, as a desktop shortcut would.
        L.me(f"gnome-extensions disable {C.UUID}"); time.sleep(4); L.log("the companion is off, so VOCO holds Shift itself:", C.shift_mode()); key, L.toggle = L.toggle, L.cli_toggle
    L.note("how VOCO was started here", L.me("p=$(pgrep -x voco | head -1); cat /proc/$p/cgroup | cut -c1-200; ps -o pid,ppid,pgid,sid,args -p $p | cut -c1-160")[1])
    # Ubuntu 24.04's Wayland login start has an open fault of its own (nothing typed until VOCO starts again): not this scenario's subject.
    if P.get("fresh", L.D == "ubuntu2404" and L.SESSION == "wayland"): C.stop_all(); C.start()
    C.step("voco KILL while it hears", hearing, "KILL", True)
    for s in P.get("signals", ["KILL", "SEGV"]): C.step(f"voco {s} while it hears", hearing, s)
    C.step("voco KILL at rest", at_rest, "KILL")
    for d in P.get("stops", [0, 0.15, 0.4, 0.8]): C.step(f"voco KILL {d}s after Stop", stopping, d)
    for a in P.get("shift", ["KILL", "KILL", "STOP"]): C.step(f"voco {a} at a paste", at_shift, a)
    for s, d in P.get("startup", [["KILL", 0.3], ["KILL", 1.5], ["SEGV", 3.5], ["KILL", 6]]): C.step(f"voco {s} in start-up", starting, s, d)
    if P.get("frozen", True):
        C.step("voco frozen while it hears", frozen_hearing)
        C.step("voco frozen at rest", frozen_rest)
    if P.get("thirty", 30): C.step("thirty kills", thirty, P.get("thirty", 30))
    if P.get("uinput"): L.toggle = key; L.me(f"gnome-extensions enable {C.UUID}"); time.sleep(5)
    C.finish("chaos_voco", since)
