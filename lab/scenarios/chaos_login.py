"""A dictation that VOCO ended in the middle of, and then a real login: the desktop starts VOCO itself, perhaps before
its notification service is there. What must hold: the words are in Review and the person is told so once, on the screen,
at that login; the login after it says nothing."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def login(n):
    """A restart, the person's automatic login, and up to 60 s for VOCO and what it has to say."""
    L.restart(); L.ready(120); L.wait("word of the kept dictation", lambda: C.saved(n), 25, 1); L.q.shot(f"login-{n}"); time.sleep(8); C.setup()


def run(P):
    since = L.now(); C.setup()
    for i, s in enumerate(P.get("signals", ["KILL", "TERM"])):
        if not L.open_terminal(): return
        name = f"voco {s} in mid-sentence, then a new login"; C.restore(name); before, ids, n = L.terminal_text(), C.ids(), C.mark()
        if C.begin(15) is None: L.check(f"{name}: the dictation started", False, L.voco_log(15)); continue
        L.play(L.clip(L.LONGER[0])); time.sleep(6.5); typed = L.terminal_text()[len(before):]; C.crash(C.main(), s, 20)
        login(n); kept = C.kept_since(ids); order = L.me("journalctl --user -b --no-pager -o short-monotonic | grep -iE 'org.freedesktop.Notifications|app-VOCO|plasmashell.*start|notif' | tail -4 | cut -c1-200")[1]
        L.check(f"{name}: the words are in Review", C.covers(kept, typed, REF), f"typed={typed!r}; Review={kept!r}")
        L.check(f"{name}: the person is told once that they are there", C.saved(n) == 1, f"told={C.since(n)}; {order}")
        L.open_terminal(); got, opened, shut = C.dictate(L.SHORT, 20)
        L.check(f"{name}: the first dictation of that login arrives", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}")
    m = C.mark(); login(m); L.check("the login after that says nothing of it", not C.saved(m), str(C.since(m)))
    C.finish("chaos_login", since)
