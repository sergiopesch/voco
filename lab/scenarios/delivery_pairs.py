"""Two dictations back to back. With VOCO's own recognizer: a dictation stopped in the middle of a sentence, then
another, to see what stands between them. With the scripted worker: a fragment and then a sentence (is there a
space?), and dictations that follow each other within a fraction of a second (does each start, and does every
word arrive once, in order?).

Params: cuts (seconds into the long clip at which the first dictation stops), gaps (seconds between a stop and
the next start)."""
import time
import vmlib as L
from scenarios import delivery_common as C


def real_pairs(P):
    """VOCO's own recognizer and the person's shortcut: stop mid-sentence, then dictate again."""
    t = C.RawTerm("r")
    if not C.opened(t): return
    try:
        for cut in P.get("cuts", [3.5, 6.0, 9.0]):
            before = t.read(); L.toggle(); time.sleep(.9); live = L.recording()
            speech = L.play(L.clip(L.LONGER[0])); time.sleep(cut); L.toggle(); speech.kill(); speech.wait()
            first = L.settle(t.read, before, 15, 2.0)[len(before):]
            time.sleep(1.0); mid = t.read(); L.toggle(); time.sleep(.9); L.say(L.SHORT); time.sleep(.6); L.toggle()
            second = L.settle(t.read, mid, 15, 2.0)[len(mid):]
            joined = first + second; at = len(first)
            glued = bool(first.strip()) and bool(second.strip()) and not first.endswith(" ") and not second.startswith(" ")
            L.check(f"a dictation stopped {cut} s into a sentence, then another: a space stands between them", (not glued) if first.strip() and second.strip() else None,
                    f"live={live} first={first!r} second={second!r} joined at {joined[max(0, at - 12):at + 12]!r}")
            time.sleep(1.5)
    finally: t.close()


def scripted_pairs(P):
    t = C.RawTerm("q")
    if not C.opened(t): return
    try:
        got1, f1 = C.dictate(C.FRAGMENT, t, every=2); got2, f2 = C.dictate(C.PLAIN, t, every=2)
        C.exact("a fragment arrives exactly", got1, C.FRAGMENT, f1)
        C.exact("the sentence after it arrives exactly", got2, C.expected(C.PLAIN), f2)
        L.note("a fragment, then a sentence: what stands between the two dictations (the guide: no space after words that end no sentence)", repr((got1 + got2)[len(C.FRAGMENT) - 10:len(C.FRAGMENT) + 10]))
        # Dictations that follow each other closely: each says eight numbered words.
        for gap in P.get("gaps", [1.0, 0.5, 0.25]):
            rounds = 5; texts = [" ".join(f"g{int(gap * 100)}r{i}w{j}" for j in range(8)) + "." for i in range(rounds)]
            before = t.read(); L.me(f": > {C.WLOG}"); C.write_plan(texts[0], every=1); missed = 0
            starts = lambda n: L.wait("a session", lambda: C.worker_count('"op": "start"') >= n, 4, .15)
            L.cli_toggle(); starts(1)
            for i in range(rounds):
                L.wait("its last words", lambda: C.worker_count('"last": true') >= i + 1, 8, .2)
                if i + 1 == rounds: time.sleep(.4); L.cli_toggle(); break
                C.write_plan(texts[i + 1], every=1); time.sleep(.3)
                # Stop, and the next start, as two presses: of the person's shortcut where VOCO takes it itself.
                if L.OWN_KEY: L.toggle(); time.sleep(gap); L.toggle()
                else: L.me(f"voco --toggle; sleep {gap}; voco --toggle")
                if not starts(i + 2):
                    missed += 1; L.log(f"gap {gap}: the press after dictation {i} started nothing; recording={L.recording()}")
                    if L.recording(): L.cli_toggle(); time.sleep(2)
                    L.cli_toggle(); starts(i + 2)
            L.wait("the microphone to close", lambda: not L.recording(), 10, .3)
            after = L.settle(t.read, before, 15, 2.5); got = after[len(before):]
            L.check(f"five dictations, each started {gap} s after the last one's Stop: every press starts one", missed == 0, f"{missed} of {rounds - 1} presses started nothing")
            C.exact(f"five dictations {gap} s apart: every word once, in order, a space after each sentence", got, "".join(C.expected(x) for x in texts))
            time.sleep(2)
    finally: t.close()


def run(P):
    parts = P.get("parts", ["real", "scripted"])
    if "real" in parts:
        try: real_pairs(P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check("pairs with the recognizer: ran to its end", False, repr(e))
        if L.recording(): L.toggle(); time.sleep(3)
    if "scripted" in parts:
        if not C.scripted_voco(): C.real_voco(); return
        try: scripted_pairs(P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check("pairs with the scripted worker: ran to its end", False, repr(e))
        finally: C.real_voco()
