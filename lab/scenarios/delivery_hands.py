"""The person's own hands during a dictation. They type on the real keyboard while VOCO pastes; they hold Ctrl,
Alt, Shift or Super for a few seconds as words go out; they hold Ctrl through Stop. VOCO's words must all arrive
once and in order, the person's keys must arrive as typed, no escape sequence may reach the app, and what a Stop
under a held key couldn't type must be on the clipboard.

Params: parts (typing, held, stop), keys (modifiers to hold), seconds (how long)."""
import time
import vmlib as L
from scenarios import delivery_common as C

WORDS = C.LETTERS     # no digit in it: the person types 7, which Shift would make &


def typing(P, target):
    """The person types a 7 about eight times a second into the same window."""
    typed = [0]
    def during(t0, seconds):
        while time.monotonic() - t0 < seconds:
            L.q.chord("7", hold=.02); typed[0] += 1; time.sleep(.07)
    got, facts = C.dictate(WORDS, target, every=2, during=during)
    theirs = sum(got.count(c) for c in "7&"); voco = "".join(c for c in got if c not in "7&")
    C.exact(f"{target.name}: typing while VOCO pastes, VOCO's words all arrive in order", voco, C.expected(WORDS), facts)
    odd = sorted({c for c in got if c not in WORDS + "7"})
    # The guide says that a letter typed just as a phrase arrives can come out as a capital: counted, and none may be lost.
    L.check(f"{target.name}: typing while VOCO pastes, every key of the person's arrives", theirs == typed[0] and odd in ([], ["&"]), f"{typed[0]} typed, {theirs} arrived; {odd}")
    L.check(f"{target.name}: typing while VOCO pastes, the person's keys arrive as typed", True if got.count("7") == typed[0] and not odd else None,
            f"{typed[0]} sevens typed; {got.count('7')} arrived as 7, {got.count('&')} as & (under VOCO's Shift); other characters: {odd}; text {got[:300]!r}")
    return theirs


def held(P, target, key, seconds):
    """A modifier goes down as words go out and stays down longer than VOCO waits for it."""
    words = C.many(40)
    def during(t0, total):
        time.sleep(2.0); L.q.key(key, True)
        try:
            time.sleep(seconds)
            # Super let go on its own opens the desktop's overview or menu, which would take the words that follow:
            # a tap of Shift under it makes it a chord that does nothing.
            if key == "meta_l": L.q.chord("shift", hold=.05); time.sleep(.1)
        finally: L.q.key(key, False)
    try: got, facts = C.dictate(words, target, every=2, during=during, tail=4.0)
    finally: L.q.key(key, False)
    ok = C.exact(f"{target.name}: {key} held for {seconds} s as words go out, every word once and in order", got, C.expected(words), facts)
    L.check(f"{target.name}: {key} held, no escape sequence reaches the app", "\x1b" not in got and "[2" not in got, repr(got[:200]))
    if not ok: L.q.shot(f"held-{key}-{target.tag}")
    return ok


def through_stop(P, target, key="ctrl"):
    """The modifier goes down mid-dictation and stays down through Stop and eight seconds more."""
    words = C.many(36); L.me(f": > {C.WLOG}"); seconds = C.write_plan(words, every=2); before = target.read(); mark = C.perf_mark()
    C.set_clip("PERSON-COPIED-THIS")
    live = C.start_dictation(); time.sleep(seconds * .55); L.q.key(key, True)
    try:
        C.said_all(seconds + 10); time.sleep(.8); L.cli_toggle(); time.sleep(8.5)
    finally: L.q.key(key, False)
    time.sleep(2.5); L.q.shot(f"through-stop-{target.tag}")
    after = target.read(); got = after[len(before):] if after.startswith(before) else after; clip = C.get_clip(); perf = C.perf_since(mark)
    whole = got if got.rstrip(" ") == words or clip == "PERSON-COPIED-THIS" else got + clip
    L.check(f"{target.name}: {key} held through Stop, the words are in the app or on the clipboard, none twice", live and whole.rstrip(" ") == words and not L.recording(),
            f"{len(got)} characters typed, clipboard {clip[:120]!r} | {C.explain(whole.rstrip(' '), words)[:400]} | {C.pastes(perf)}")
    L.note(f"{target.name}: {key} held through Stop, what VOCO recorded", ", ".join(C.names_of(perf))[-600:])
    time.sleep(1)


def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    try:
        parts = P.get("parts", ["typing", "held", "stop"])
        for target in (C.RawTerm("h"), C.GtkLogger("h")):
            if not C.opened(target): continue
            try:
                if "typing" in parts: typing(P, target)
                if "held" in parts:
                    for key in P.get("keys", ["ctrl", "alt", "shift", "meta_l"]):
                        try: held(P, target, key, P.get("seconds", 3.5))
                        except Exception as e:
                            import traceback; traceback.print_exc(); L.q.key(key, False); L.check(f"{target.name}: {key} held: ran to its end", False, repr(e))
                    held(P, target, "ctrl", 1.0)
                if "stop" in parts: through_stop(P, target)
            finally:
                for key in ("ctrl", "alt", "shift", "meta_l"): L.q.key(key, False)
                target.close()
    finally: C.real_voco()
