"""One dictation at its limits: five minutes of silence between two sentences, and a single dictation that runs into
VOCO's ten-minute limit while the person is still speaking. Every word said before the limit must arrive, VOCO must
close the microphone itself and say that it stopped, and it must dictate again."""
import time
import vmlib as L
from scenarios import audio_common as A

SECOND = ["1673-143396-0000"]


def silence(P):
    quiet = P.get("silence", 300); ref = L.reference(L.LONGER + SECOND)
    A.rest(); n0, before = len(A.notes()), L.terminal_text()
    L.toggle(); opened = A.wait_mic(True, 8); time.sleep(.6); L.say(L.LONGER)
    first = L.settle(L.terminal_text, before, seconds=8)[len(before):]; t = time.monotonic(); gone = []
    while time.monotonic() - t < quiet:
        time.sleep(20)
        if A.mic() is not True: gone.append(round(time.monotonic() - t))
    during = L.terminal_text()[len(before) + len(first):]
    L.say(SECOND); time.sleep(.9); still = A.mic(); L.toggle(); closed = A.wait_mic(False, 9)
    got = L.settle(L.terminal_text, before, seconds=10)[len(before):]; told = A.said(n0)
    L.check(f"{quiet} s of silence inside a dictation: the microphone stays open and VOCO keeps listening", opened is not None and not gone and still is True, f"stream missing at {gone} s; open before Stop: {still}; said={told}")
    L.check(f"{quiet} s of silence inside a dictation: nothing is typed during the silence", not during.strip(), repr(during))
    L.check(f"{quiet} s of silence inside a dictation: the words before and after it arrive", L.good(ref, got), f"wer={L.wer(ref, got):.2f} first={first!r} got={got!r}")
    L.check(f"{quiet} s of silence inside a dictation: Stop closes the microphone", closed is not None, A.streams())
    if not L.good(ref, got): L.log("VOCO's log:\n" + A.log_tail(10)); L.q.shot("silence")
    A.works("after the silence")


def limit(P):
    """Speech without a pause until VOCO stops by itself (600 s of audio), and one minute past it."""
    A.rest(); n0, before, pid = len(A.notes()), L.terminal_text(), L.voco_pid()
    L.toggle(); opened = A.wait_mic(True, 8); t0 = time.monotonic(); time.sleep(.5)
    said_ids, ends, closed_at = [], [], None
    while time.monotonic() - t0 < P.get("speak", 640) and (closed_at is None or time.monotonic() - t0 < closed_at + 25):
        for i in L.LONG:
            L.play(L.clip(i)).wait(); said_ids.append(i); ends.append(time.monotonic() - t0); time.sleep(.25)
            if closed_at is None and A.mic() is not True: closed_at = round(time.monotonic() - t0)
    if closed_at is None: L.log("the stream closed only after the speech:", A.wait_mic(False, 30))
    still = A.mic(); time.sleep(3)
    got = L.settle(L.terminal_text, before, seconds=20, quiet=4)[len(before):]; told = A.said(n0)
    # The clips that had ended 20 s before VOCO stopped must all be there; the one being said then may be cut.
    stop = min(closed_at if closed_at is not None else 600, 600)
    whole = [i for i, e in zip(said_ids, ends) if e < stop - 20]
    ref, last = L.reference(whole), L.reference(whole[-4:])
    hits, tail = A.matched(L.reference(said_ids), got), A.matched(last, " ".join(L.words(got)[-len(L.words(last)) - 140:]))
    L.log("limit", {"opened": opened, "stream gone when looked at": closed_at, "clips said": len(said_ids), "clips ended 20 s before the stop": len(whole), "words arrived": len(L.words(got)),
                    "their words": len(L.words(ref)), "arrived in order": hits, "of the last four whole clips": (tail, len(L.words(last))), "said": told, "open at the end": still})
    L.check("a dictation past ten minutes: VOCO closes the microphone itself at its limit", closed_at is not None and 585 <= closed_at <= 640 and not still, f"the stream was gone when looked at {closed_at} s in (looked after each clip); open at the end: {still}")
    L.check("a dictation past ten minutes: VOCO says that it stopped", bool(told), told)
    L.check("a dictation past ten minutes: the words said before the limit arrive", len(whole) > 20 and hits >= .9 * len(L.words(ref)), f"{hits} words arrived in order; {len(L.words(ref))} were said in the {len(whole)} clips that ended 20 s or more before the stop; {len(L.words(got))} arrived in all")
    L.check("a dictation past ten minutes: the last sentences before the limit arrive", tail >= .8 * len(L.words(last)), f"{tail} of the {len(L.words(last))} words of the last four whole clips are in the text's end: {' '.join(L.words(got)[-60:])!r}")
    L.check("a dictation past ten minutes: VOCO is the same process", L.voco_pid() == pid and bool(pid), f"{pid} -> {L.voco_pid()}")
    L.log("the last 300 characters:", repr(got[-300:])); L.log("VOCO's log:\n" + A.log_tail(10)); L.q.shot("limit")
    L.log("perf:\n" + L.perf_events("limit|interrupt|stop_to|recording_duration|notification", 12))
    if still: A.rest()
    A.works("after the ten-minute dictation")


def run(P):
    if not A.begin(): return L.close_terminal()
    for part in (silence, limit):
        if P.get("only") and part.__name__ not in P["only"]: continue
        try: part(P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check(f"{part.__name__}: ran to its end", False, repr(e)); A.rest()
    L.note("use after the long dictations", L.usage(10)); L.close_terminal()
