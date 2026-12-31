"""Stops at awkward moments: a shortcut held down, Super let go late, and a stop in each part of the second in
which the last words go out, when VOCO holds its own Shift for the paste."""
import time
import vmlib as L


def held_key():
    if not L.open_terminal(): return
    before = L.terminal_text(); L.q.chord("meta_l+x", hold=1.6); time.sleep(.6); live = L.recording()
    L.say(L.SHORT, gap=0); time.sleep(.6)
    # Stop with Super let go late, as many people do.
    L.q.key("meta_l", True); time.sleep(.03); L.q.key("x", True); time.sleep(.06); L.q.key("x", False); time.sleep(.7); L.q.key("meta_l", False)
    got = L.settle(L.terminal_text, before)[len(before):]
    L.check("a held shortcut starts one dictation, Super let go late loses no words", live and L.good(L.reference(L.SHORT), got), f"live={live} got={got!r}"); L.close_terminal()


def busy_stops(n=14):
    if not L.open_terminal(): return
    bad = []
    for i in range(n):
        before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording()
        L.say(L.SHORT, gap=0); time.sleep(.25 + i * .8 / n); L.toggle(); time.sleep(1.1)
        still = L.recording()
        if still: L.toggle(); time.sleep(1.5)
        got = L.settle(L.terminal_text, before)[len(before):]
        if not live or still or "x" in got.lower() or not L.good(L.reference(L.SHORT), got): bad.append((i, live, still, got))
        time.sleep(.6)
    L.check("a stop is never lost while words go out", not bad, f"{n - len(bad)} of {n}; (moment, started, still recording, text): {bad}"); L.close_terminal()


def run(P):
    if L.OWN_KEY: held_key()
    busy_stops(P.get("stops", 14))
