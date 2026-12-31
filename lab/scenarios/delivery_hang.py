"""An app that takes no text for a while, or no app at all: do the words wait, and is the person told? The target app is
stopped (SIGSTOP, as an app that hangs is) for a third of a second up to half a minute, once and twice in a dictation,
through Stop, for good, and before a dictation of two words; a menu is open over the text; nothing that takes text has the
keyboard. Where VOCO can tell that an app has read a paste (C.tells()), every word must arrive once and in order, or be on
the clipboard after Stop with a notice that says so; "VOCO is waiting to type" comes once for each wait of over three
seconds. Elsewhere lost words are a documented limit: they are counted, not judged.

Params: parts (sweep, twice, often, stop, short, copied, killed, elsewhere, menu, nowhere, midway, page, app), hangs ({seconds: times}), busy
and busy_app (milliseconds of each pause of a page or an app), rounds (dictations into the busy app for each), longest (one hang of
so many seconds), often, often_for and often_rounds (hangs in a dictation, seconds of each, dictations)."""
import time
import vmlib as L
from scenarios import audio_common as A, delivery_common as C, delivery_focus as F

WAITING, COPIED = "VOCO is waiting to type", "Dictation copied to clipboard"
def heard(): return len(A.notes())
def told(since): return [s for s, _ in A.said(since)]
def pids_of(target): return " ".join(C.terminal_pids()) if isinstance(target, C.RawTerm) else target.pid()
def since_read(target, before):
    now = target.read(); return now[len(before):] if now.startswith(before) else now
def judged(name, ok, detail):
    """A check where VOCO can tell whether its paste was read; a NOTE where its guide says it can't."""
    return L.check(name, ok if C.tells() else True if ok else None, detail)


def hung(target, hangs, n=0):
    """The app hangs for each of these times during one dictation that goes on for a while after the last."""
    pids, words = pids_of(target), C.many(max(36, int((sum(hangs) + 3 * len(hangs) + 4) / .2)))
    def during(t0, total):
        time.sleep(2.0 + .15 * n)
        for i, s in enumerate(hangs):
            if i: time.sleep(3.0)
            L.me(f"kill -STOP {pids}; sleep {s}; kill -CONT {pids}", timeout=int(s) + 40)
    since = heard(); got, facts = C.dictate(words, target, every=2, during=during, tail=4.0); said = told(since)
    what = f"{target.name} hangs for {' s, then '.join(str(s) for s in hangs)} s (#{n + 1})"; miss, extra = C.losses(got, C.expected(words))
    ok = C.exact(f"{what}: every word once, in order", got, C.expected(words), facts, fail=C.tells())
    if not ok: L.log(f"hang {hangs}: {miss} of {len(words.split())} words missing, {extra} extra"); L.q.shot(f"hang-{target.name}-{hangs[0]}-{n}")
    waits, long = said.count(WAITING), sum(s > 3.7 for s in hangs)
    L.check(f"{what}: 'VOCO is waiting to type' once for each hang over three seconds, else never", waits == (long if C.tells() else 0) and COPIED not in said, f"{waits} times; VOCO said {said}")
    return ok


def through_stop(target, text, at=2.0, how="hangs, and still does at Stop", copy=False):
    """The app hangs at some time (before the start with at=0) and wakes only well after Stop; with copy, something else is copied meanwhile."""
    pids = pids_of(target); L.me(f": > {C.WLOG}"); seconds = C.write_plan(text, every=2); before = target.read(); C.set_clip("PERSON-COPIED-THIS"); since, mark = heard(), C.perf_mark()
    if not at: L.me(f"kill -STOP {pids}")
    try:
        live = C.start_dictation(); time.sleep(at)
        if at: L.me(f"kill -STOP {pids}")
        if copy: time.sleep(1.2); C.set_clip("[MINE1]"); C.set_clip("[MINE1]", True)
        C.said_all(seconds + 12); time.sleep(.6); t0 = time.monotonic(); C.stop_dictation()
        said = L.wait("the notice", lambda: COPIED in told(since), 14 if C.tells() else 5, .3); took = time.monotonic() - t0
        time.sleep(.6); typed, clip, primary = since_read(target, before), C.get_clip(), C.get_clip(True); L.q.shot(f"hung-at-stop-{target.name}")
    finally: L.me(f"kill -CONT {pids}")
    time.sleep(5); got = since_read(target, before); perf = C.perf_since(mark); what = f"{target.name} {how}"
    judged(f"{what}: once it wakes, it holds every word once, in order", live and got.rstrip(" ") == text, f"{C.explain(got.rstrip(' '), text)} | {C.pastes(perf)}")
    judged(f"{what}: what it hadn't read is on the clipboard and the primary selection", (typed + clip).rstrip(" ") == text and primary == clip, f"typed by then {typed[-60:]!r}, clipboard {clip[:300]!r}, primary {'the same' if primary == clip else repr(primary[:120])}")
    judged(f"{what}: VOCO says that the words are on the clipboard", bool(said), f"{took:.1f} s after Stop; VOCO said {told(since)}")
    return got


def in_both(fn):
    for target in (C.RawTerm("s"), C.GtkLogger("s")):
        if not C.opened(target): continue
        try: fn(target)
        finally: L.me(f"kill -CONT {pids_of(target) or 0} 2>/dev/null; true"); target.close()


def sweep(P):
    plan = P.get("hangs", {"0.45": 2, "1.0": 2, "2.5": 2, "4.5": 2, "8.0": 1})
    def each(target): [hung(target, [float(s)], n) for s, times in plan.items() for n in range(times)]
    in_both(each)
def twice(P):
    in_both(lambda t: (hung(t, [1.0, 4.5]), hung(t, [4.5, 5.0])))
    if P.get("longest"):
        t = C.RawTerm("l")
        if C.opened(t):
            try: hung(t, [float(P["longest"])])
            finally: t.close()
def often(P):
    """Many short hangs at random moments of long dictations: a rate for the moments that a few single hangs miss, such as
    between the two questions a GTK app asks for one paste."""
    def each(t):
        pids, n, hang, total, lost, more, hangs = pids_of(t), P.get("often", 24), P.get("often_for", 0.6), 0, 0, 0, 0; whole = 0; rounds = P.get("often_rounds", 2)
        for r in range(rounds):
            words = C.many(int(n * (hang + 2.0) / .2) + 15)
            def during(t0, seconds):
                time.sleep(1.5); L.me(f"for i in $(seq {n}); do sleep $(python3 -c 'import random; print(random.uniform(1.0, 2.0))'); kill -STOP {pids}; sleep {hang}; kill -CONT {pids}; done", timeout=int(seconds) + 60)
            got, facts = C.dictate(words, t, every=2, during=during, tail=5.0); miss, extra = C.losses(got, C.expected(words)); lost += miss; more += extra; total += len(words.split()); hangs += n; whole += got == C.expected(words)
            if got != C.expected(words): L.log(f"{n} hangs of {hang} s: {C.explain(got, C.expected(words))} | {facts['summary']}"); L.log("\n    ".join(["pastes that never arrived:", *C.lost_pastes(got, C.expected(words), facts["perf"])[:4]]))
        # Ubuntu's and Debian's xclip counts both questions alike, so a hang between the two can still cost one phrase: a NOTE while it is that rare.
        L.check(f"{t.name} hangs for {hang} s at {hangs} random moments of {rounds} long dictations: every word once, in order", True if whole == rounds else None if lost <= hangs // 16 or not C.tells() else False, f"{whole} of {rounds} dictations exact; {lost} of {total} words missing, {more} extra")
    in_both(each)
def stop(P): in_both(lambda t: (through_stop(t, C.many(40)), through_stop(t, C.PLAIN, how="hangs, and still does at Stop after a whole sentence,")))
def short(P):
    def each(t):
        through_stop(t, "Yes, please.", at=0, how="hangs before a dictation of two words begins, and still does at Stop")
        # The same two words, but the app wakes before VOCO gives up on it: nothing to say, and the closing space comes too.
        pids = pids_of(t); before, since = t.read(), heard(); L.me(f": > {C.WLOG}"); C.write_plan("Yes, please.", every=2)
        C.start_dictation(); L.me(f"kill -STOP {pids}"); C.said_all(12); time.sleep(.3); L.app(f"sh -c 'sleep 1.6; kill -CONT {pids}'", C.unit("wake")); C.stop_dictation(); time.sleep(5)
        got = since_read(t, before)
        judged(f"{t.name} wakes a moment after Stop from a hang in a dictation of two words: they are there once, with the space after the sentence", got == "Yes, please. " and COPIED not in told(since), f"{got!r}; VOCO said {told(since)}")
    in_both(each)


def copied(P):
    """While the app hangs, the person copies something else in another window."""
    def each(t):
        through_stop(t, C.many(40), how="hangs through Stop, and something else is copied meanwhile", copy=True)
        # The app wakes while VOCO still listens: the keys it has yet to handle paste the person's copy, and VOCO's words wait for Stop.
        pids, words, since = pids_of(t), C.many(60), heard()
        def during(t0, total):
            time.sleep(2.0); L.me(f"kill -STOP {pids}"); time.sleep(1.2); C.set_clip("[MINE1]"); C.set_clip("[MINE1]", True); time.sleep(2.5); L.me(f"kill -CONT {pids}")
        got, facts = C.dictate(words, t, every=2, during=during, tail=4.0); L.wait("the notice", lambda: COPIED in told(since), 6 if C.tells() else 1, .3); clip = C.get_clip(); mine = got.replace("[MINE1]", "")
        whole = mine.rstrip(" ") if mine.rstrip(" ") == words else (mine + clip).rstrip(" ")
        judged(f"{t.name} hangs, something else is copied and it wakes before Stop: every word is in the app or on the clipboard, none twice", whole == words, f"{len(mine)} of {len(words)} characters typed, the person's copy landed {got.count('[MINE1]')} times, clipboard {clip[:200]!r} | {C.explain(whole, words)[:400]} | VOCO said {told(since)} | {facts['summary']}")
    in_both(each)


def killed(P):
    """The app hangs mid-dictation and is ended by force, as a person does who has waited enough."""
    t, words = C.GtkLogger("k"), C.many(50)
    if not C.opened(t): return
    try:
        before = t.read(); since = heard()
        def during(t0, total): time.sleep(2.5); L.me(f"kill -STOP {t.pid()}; sleep 1.5; kill -KILL {t.pid()}")
        class Gone(C.Target):     # what it held at its end is still in its file
            def read(s): return t.read()
        got, facts = C.dictate(words, Gone(), every=2, during=during, tail=4.0); L.wait("the notice", lambda: COPIED in told(since), 6, .3); clip = C.get_clip()
        judged("an app that hangs and is ended by force: the words it had, then the clipboard, are every word once", (got + clip).rstrip(" ") == words, f"{C.explain((got + clip).rstrip(' '), words)} | clipboard {clip[:160]!r} | VOCO said {told(since)} | {facts['summary']}")
    finally: t.close()


def elsewhere(P):
    """The app hangs through Stop; the person goes on in another window; then the first app wakes."""
    a, b = C.GtkLogger("a"), C.RawTerm("b")
    if not C.opened(a): return
    try:
        pid = a.pid(); first, second = C.many(25), "And this goes to the other window."; before = a.read(); L.me(f": > {C.WLOG}"); seconds = C.write_plan(first, every=2)
        C.start_dictation(); time.sleep(2.0); L.me(f"kill -STOP {pid}"); C.said_all(seconds + 12); time.sleep(.6); C.stop_dictation(); time.sleep(4); typed = since_read(a, before)
        if C.opened(b):
            got, facts = C.dictate(second, b, every=2)
            C.exact("one app hung through Stop, the next dictation in another window: it arrives exactly", got, C.expected(second), facts)
        L.me(f"kill -CONT {pid}"); time.sleep(5); got = since_read(a, before); miss, extra = C.losses(got, first)
        L.note("one app hung through Stop and a second dictation elsewhere: what the first app holds once it wakes", f"typed before {typed[-30:]!r}, then {got[len(typed):][:160]!r}: {miss} of 25 words missing, {extra} extra")
    finally:
        L.me(f"kill -CONT {a.pid()} 2>/dev/null; true"); a.close()
        if hasattr(b, "unit"): b.close()


def menu(P):
    """The person opens the text's own menu with the right button as words go out, and closes it with Escape."""
    t = C.GtkLogger("m")
    if not C.opened(t): return
    try:
        for seconds in P.get("menus", (0.8, 2.5)):
            words = C.many(45); since = heard(); C.set_clip("PERSON-COPIED-THIS")
            def during(t0, total):
                time.sleep(2.2); L.q.click(640, 420, "right"); time.sleep(seconds); L.q.shot(f"menu-{seconds}"); L.q.chord("esc")
            got, facts = C.dictate(words, t, every=2, during=during, tail=4.0); clip = C.get_clip(); said = told(since)
            whole = got.rstrip(" ") if got.rstrip(" ") == words else (got + clip).rstrip(" ")
            judged(f"a menu open over the text for {seconds} s: every word is in the app or on the clipboard, none twice", whole == words, f"{len(got)} characters typed, clipboard {clip[:200]!r} | {C.explain(whole, words)[:400]} | VOCO said {said} | {facts['summary']}")
            if got.rstrip(" ") != words: L.note(f"a menu open over the text for {seconds} s: the words waited for the person", f"{len(got)} of {len(words)} characters typed; VOCO said {said}")
            time.sleep(1)
    finally: L.q.chord("esc"); t.close()


def nowhere(P):
    """Nothing that takes text has the keyboard: no window at all, then a window with only a button."""
    for where in ("no window has the keyboard", "the window in front has nothing that takes text"):
        L.close_targets(); time.sleep(1); b = C.GtkLogger("b", "button")
        if "nothing" in where:
            if not b.open(): b.close(); continue
        else: C.click_window((640, 300))
        try:
            mine = sum("clicked" in e for e in b.events())      # by the lab's own click into the window
            words = C.many(30) + "."; since = heard(); C.set_clip("PERSON-COPIED-THIS"); got, facts = C.dictate(words, F.Nowhere(), every=2); L.wait("the notice", lambda: COPIED in told(since), 6 if C.tells() else 1, .3)
            clip, primary, said = C.get_clip(), C.get_clip(True), told(since); L.q.shot(f"nowhere-{'window' if 'nothing' in where else 'none'}")
            L.check(f"{where}: the dictation runs and ends cleanly", facts["live"] and facts["closed"] and bool(L.voco_pid()), facts["summary"])
            judged(f"{where}: every word is on the clipboard and the primary selection after Stop", clip.rstrip(" ") == words and primary.rstrip(" ") == words, f"clipboard {clip[:260]!r}, primary {'the same' if primary == clip else repr(primary[:120])}")
            judged(f"{where}: VOCO says once that it waits, and at Stop that the words are on the clipboard", said.count(WAITING) == 1 and said.count(COPIED) == 1, f"VOCO said {said}")
            if "nothing" in where: L.check(f"{where}: its button isn't pressed", sum("clicked" in e for e in b.events()) == mine, str([e for e in b.events() if "clicked" in e][:4]))
        finally:
            L.q.chord("esc")
            if hasattr(b, "unit"): b.close()
        t = C.RawTerm("n")
        if C.opened(t):
            try:
                before = t.read(); L.q.chord("shift+insert"); time.sleep(1.5); got = since_read(t, before)
                judged(f"{where}: Shift+Insert in a terminal afterwards, as the notice says, brings every word once", got.rstrip(" ") == words, repr(got[:260]))
                got, facts = C.dictate(C.PLAIN, t, every=2); C.exact(f"{where}: the next dictation arrives exactly", got, C.expected(C.PLAIN), facts)
            finally: t.close()


def midway(P):
    """No text field at the start; then the person opens a terminal and pastes there, as the notice says."""
    L.close_targets(); time.sleep(1); C.click_window((640, 300)); t, words = C.RawTerm("w"), C.many(75); since = heard(); L.me(f"rm -f {t.log}")
    def during(t0, total): time.sleep(2.5); t.open(); time.sleep(.5); L.q.chord("shift+insert"); L.q.shot("midway")
    try:
        got, facts = C.dictate(words, t, every=2, during=during, tail=4.0)
        miss, extra = C.losses(got, words); judged("a terminal opened mid-dictation and Shift+Insert pressed there: every word from the first is in it, once and in order", got.rstrip(" ") == words, f"{C.explain(got.rstrip(' '), words)} | {miss} missing, {extra} extra | VOCO said {told(since)} | {facts['summary']}")
    finally:
        if hasattr(t, "unit"): t.close()


def app(P):
    """An app that is busy again and again between its own events. A GTK app asks for a paste twice, first what there is and
    then the text, so a pause can fall between the two: VOCO sees the first and may take the paste for read."""
    t = C.GtkLogger("y")
    if not C.opened(t): return
    try:
        for ms in P.get("busy_app", [300, 1200]):
            bad = lost = words_said = 0; pauses = 0; exact = 0; rounds = P.get("rounds", 3); lines = []
            for n in range(rounds):
                words = C.many(100); t.busy(ms, ms + 700); before = sum("busy" in e for e in t.events()); got, facts = C.dictate(words, t, every=2, tail=5.0); pauses += sum("busy" in e for e in t.events()) - before; t.busy(); time.sleep(1)
                miss, extra = C.losses(got, C.expected(words)); lost += miss; words_said += 100; exact += got == C.expected(words); lines.append(C.explain(got, C.expected(words))[:260]); L.log(f"busy app {ms} ms, #{n + 1}: {miss} missing, {extra} extra | {facts['summary']}")
            judged(f"a GTK app busy for {ms} ms again and again: every word once, in order", exact == rounds, f"{exact} of {rounds} dictations exact, {lost} of {words_said} words missing, {pauses} pauses | {lines}")
    finally: t.busy(); t.close()


def page(P): F.busy_page({"busy": P.get("busy", [200, 600, 1200, 4000]), "browser": P.get("browser", "firefox")})


PARTS = {"sweep": sweep, "twice": twice, "often": often, "stop": stop, "short": short, "copied": copied, "killed": killed, "elsewhere": elsewhere, "menu": menu, "nowhere": nowhere, "midway": midway, "page": page, "app": app}
def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    try:
        A.watch()
        for part in P.get("parts", list(PARTS)):
            L.log("part", part)
            try: PARTS[part](P)
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"hang, {part}: ran to its end", False, repr(e)); L.q.shot(f"hang-{part}-exception")
            L.close_targets()
    finally: C.real_voco()
