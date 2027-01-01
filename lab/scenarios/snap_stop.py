"""The press that stops a dictation, held a little too long. GNOME runs the snap's shortcut again once a key has been
held for its repeat delay, half a second by default. From GNOME 50 its keyboard connection tells VOCO whether the keys
came up, so a press to stop let go just after that first repeat "starts no other dictation" (AGENTS.md). Round 3: 2 of 2
did, after a dictation of silence, whose typing session, and with it that connection, had closed before the repeat came.
Here the same press after silence and after words that still have to be typed, each often enough for a rate; the moment
the session closes stands beside it. And a press to start on a busy computer: one of a few in round 3 had begun nothing
after three seconds. Does it start late, or never?"""
import time
import vmlib as L
from scenarios import snap_lib as S, snap_timing, snap_twice

WATCH = """#!/bin/sh
# When GNOME's typing session ends, seen twenty times a second.
end=$(( $(date +%s) + 6 )); while [ $(date +%s) -lt $end ]; do
  gdbus introspect --session --dest org.gnome.Mutter.RemoteDesktop --object-path /org/gnome/Mutter/RemoteDesktop --recurse 2>/dev/null | grep -q 'RemoteDesktop/Session/' || { date +%s.%N; exit; }; done; echo open
"""


def stop(hold, words):
    """A dictation of words or of silence, stopped by a press held that long. Returns (right, times GNOME ran the shortcut, seconds from the press until the session was seen closed)."""
    if not S.rest(2.5): L.log("not at rest before a press")
    time.sleep(1.8); S.tap(); time.sleep(1)
    if not L.recording(): L.log("the dictation to stop didn't begin"); return None, 0, None
    L.say(L.SHORT) if words else time.sleep(2.5)
    L.me("rm -f /tmp/lab-session; (sh ~/lab-session.sh > /tmp/lab-session 2>&1 &)"); t = S.clock(); L.q.chord("meta_l+x", hold=hold); time.sleep(2.6); on = L.recording(); n = snap_twice.calls()
    try: closed = round(float(L.me("cat /tmp/lab-session")[1].split()[0]) - t, 2)
    except (ValueError, IndexError): closed = None
    return not on, n, closed


def presses(times):
    L.me("cat > ~/lab-session.sh", stdin=WATCH)
    for words in (False, True):
        what = "after words that still have to be typed" if words else "after silence"; rows = [(h, *stop(h, words)) for h in (.50, .512, .525) * times]
        two = [r for r in rows if r[2] == 2]; wrong = [r for r in two if not r[1]]
        L.note(f"a press to stop let go right after GNOME's first repeat, {what}", f"GNOME ran the shortcut twice in {len(two)} of {len(rows)}, of those another dictation began in {len(wrong)}; (seconds held, right, times GNOME ran it, seconds until the typing session was closed): {rows}")
        if L.D in ("ubuntu2604", "fedora44"): L.check(f"GNOME 50: a press to stop held just past GNOME's first repeat starts no other dictation, {what}", bool(two) and not wrong, f"{len(wrong)} of {len(two)} started one")
        L.check(f"a press to stop of half a second that GNOME ran once stops, {what}", all(r[1] for r in rows if r[2] == 1), str([r for r in rows if r[2] == 1 and not r[1]]))


def busy(times):
    """Every processor at work: how long after the press the microphone opens, watched for 15 s."""
    rows = []
    for i in range(times):
        S.rest(2.5); time.sleep(1.5); snap_timing.hog(True); time.sleep(1)
        try:
            t = time.monotonic(); S.tap(); late = None
            while time.monotonic() - t < 15:
                if L.recording(): late = round(time.monotonic() - t, 1); break
                time.sleep(.3)
            if late is None: L.q.shot(f"busy-start-{i}"); L.log("no microphone 15 s after the press:\n" + S.trace(".", 14))
            rows.append(late)
            if late is not None: S.tap(); time.sleep(3); rows[-1] = (late, not L.recording())
            else: rows[-1] = (None, True)
        finally: snap_timing.hog(False)
    L.check("with every processor busy a press starts a dictation and the next one stops it", all(a is not None and b for a, b in rows), f"(seconds until the microphone was seen open, stopped again) {rows}")


def run(P):
    if not S.gnome_wayland(): return L.note("snap_stop", "only the snap on GNOME Wayland keeps its shortcut in GNOME's keyboard shortcuts")
    S.notes_start(); S.start_traced()
    if not L.open_terminal(): return
    presses(int(P.get("times", 4)))
    if P.get("busy", 15): busy(int(P.get("busy", 15)))
    S.rest(); L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
