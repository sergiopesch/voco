"""Repetition at the worst timing: dozens of dictations while devices come and go and volumes change underneath,
hundreds of starts and stops in a row, and the shortcut pressed blindly faster than a microphone opens. Whatever
happens, VOCO's microphone stream must be open only while a dictation runs and closed after it, and VOCO must go on."""
import random, time
import vmlib as L
from scenarios import audio_common as A

CHURN = r"""#!/bin/bash
# Devices come and go and the default microphone's volume moves, ten times a second: each is an event VOCO's capture hears.
while true; do
  m=$(pactl load-module module-null-sink sink_name=churn_$RANDOM 2>/dev/null)
  pactl set-source-volume @DEFAULT_SOURCE@ 95% 2>/dev/null; pactl set-source-volume @DEFAULT_SOURCE@ 100% 2>/dev/null
  [ -n "$m" ] && pactl unload-module "$m" 2>/dev/null
  sleep 0.05
done
"""


def churn(on):
    if on:
        L.me("cat > ~/audio-churn.sh; chmod +x ~/audio-churn.sh", stdin=CHURN); L.app("/home/tester/audio-churn.sh", "audio-churn"); time.sleep(1)
    else:
        L.me("systemctl --user stop audio-churn 2>/dev/null; sleep 1; for m in $(pactl list short modules | awk '/churn_/{print $1}'); do pactl unload-module $m; done; pactl set-source-volume @DEFAULT_SOURCE@ 100%")


def dictations(P):
    """Dictations of a short sentence while unrelated devices appear and vanish and the microphone's volume changes."""
    n = P.get("dictations", 40); bad = []; churn(True); n0 = len(A.notes()); ref = L.reference(L.SHORT)
    for i in range(n):
        before = L.terminal_text(); L.toggle(); opened = A.wait_voco(True, 8); L.say(L.SHORT, gap=0); time.sleep(.6); L.toggle(); closed = A.wait_voco(False, 9)
        got = L.settle(L.terminal_text, before, seconds=8, quiet=1.0)[len(before):]
        if opened is None or closed is None or not L.good(ref, got):
            bad.append((i, opened, closed, got, A.said(n0)[-2:])); L.log("bad", bad[-1]); L.log("VOCO's log:\n" + A.log_tail(6)); A.rest(); time.sleep(2)
    churn(False)
    L.check(f"{n} dictations while devices come and go: each arrives and closes the microphone", not bad, f"{n - len(bad)} of {n}; said in all: {sorted(set(A.said(n0)))}; bad: {bad}")


def starts(P):
    """Start, a moment, stop, with nothing said: the stream must open each time and be gone each time."""
    n = P.get("starts", 150); never, stuck, slow = [], [], []; n0 = len(A.notes()); rng = random.Random(7)
    if P.get("churn", True): churn(True)
    for i in range(n):
        L.toggle(); opened = A.wait_voco(True, 6, .1)
        if opened is None: never.append(i); A.rest(); continue
        time.sleep(rng.choice([0, 0, .05, .15, .3, .6])); L.toggle(); closed = A.wait_voco(False, 8, .1)
        if closed is None: stuck.append(i); L.log("stuck", i, A.streams()); L.log("VOCO's log:\n" + A.log_tail(6)); A.rest(); time.sleep(2)
        elif closed > 3 or opened > 3: slow.append((i, opened, closed))
    churn(False); told = A.said(n0)
    L.check(f"{n} starts and stops in a row: the microphone opens every time", not never, f"never opened at {never}; said: {sorted(set(told))}")
    L.check(f"{n} starts and stops in a row: the microphone closes every time", not stuck, f"still open 8 s after Stop at {stuck}")
    L.note(f"{n} starts and stops in a row: slow ones (opened after, closed after)", slow)
    A.works("after the starts and stops")


def blind(P):
    """The shortcut pressed at a fixed pace, faster than a start completes, without looking."""
    bad = []
    for pace in P.get("paces", [.15, .25, .4, .6, .9, 1.3]):
        presses = P.get("presses", 30); n0 = len(A.notes()); pid = L.voco_pid()
        for _ in range(presses): L.toggle(); time.sleep(pace)
        time.sleep(6); live = A.voco_mic(); told = A.said(n0)
        # An even number of presses a person expects to end at rest; whichever state it is in, one more press must leave it.
        if live: L.toggle(); gone = A.wait_voco(False, 9)
        else: gone = 0
        time.sleep(1.5); after = A.voco_mic(); same = L.voco_pid() == pid
        L.log("blind", {"pace": pace, "recording after the presses": live, "closed by one more press": gone, "open after that": after, "said": sorted(set(told)), "same process": same})
        if after or gone is None or not same: bad.append((pace, live, gone, after)); L.log("VOCO's log:\n" + A.log_tail(8)); A.rest(); time.sleep(3)
    L.check("the shortcut pressed 30 times at each of six paces: VOCO ends at rest or stops at the next press, with no stream left", not bad, f"bad (pace, recording, closed, open after): {bad}")
    time.sleep(2); A.works("after the blind presses")


def run(P):
    if not A.begin(): return L.close_terminal()
    for part in (dictations, starts, blind):
        if P.get("only") and part.__name__ not in P["only"]: continue
        A.safe(part, P); churn(False)
    L.note("streams at the end", A.streams()); L.note("use after the storm", L.usage(10)); L.close_terminal()
