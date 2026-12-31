"""What the snap needs from others, not answering: snapd frozen (VOCO asks snapctl for its microphone permission at
each start and waits up to two seconds) and snapd stopped, as while snapd updates itself; and VOCO itself frozen for
longer than the two seconds GNOME's shortcut waits for its answer before it also runs `voco --toggle`: one press must
still be one toggle, never a stop followed by a start."""
import time
import vmlib as L
from scenarios import snap_lib as S

WATCH = """#!/bin/sh
# Prints the time each second or so that a microphone stream first appears.
end=$(( $(date +%s) + 9 ))
while [ $(date +%s) -lt $end ]; do if pactl list source-outputs short 2>/dev/null | grep -q .; then date +%s.%N; exit; fi; sleep .04; done; echo never
"""


def opens(label):
    """One dictation: how long after the press the microphone opened, and the words of a person who speaks at once."""
    S.rest(); time.sleep(2.5); before = L.terminal_text(); L.me("rm -f /tmp/lab-open; (sh ~/lab-watch.sh > /tmp/lab-open 2>&1 &)"); time.sleep(.5)
    t = S.clock(); L.toggle(); time.sleep(.8); L.say(L.SHORT); time.sleep(1.2); L.toggle()
    got = L.settle(L.terminal_text, before)[len(before):]; out = L.me("cat /tmp/lab-open")[1].strip()
    try: late = round(float(out.splitlines()[-1]) - t, 2)
    except (ValueError, IndexError): late = None
    ok = L.good(L.reference(L.SHORT), got); L.log(f"{label}: the microphone opened {late} s after the press; words {'right' if ok else 'WRONG'} {got!r}"); S.rest(); return late, ok


def snapd():
    L.me("cat > ~/lab-watch.sh", stdin=WATCH)
    base = [opens("snapd as always") for _ in range(4)]
    cases = [("snapd frozen", "systemctl kill -s STOP snapd.service", "systemctl kill -s CONT snapd.service"),
             ("snapd stopped", "systemctl stop snapd.socket snapd.service", "systemctl start snapd.socket snapd.service")]
    for label, off, on in cases:
        t = S.clock(); L.sh(off + "; systemctl is-active snapd.service", quiet=False); r = [opens(label) for _ in range(3)]; L.sh(on, timeout=120); time.sleep(3)
        L.note(f"{label}: seconds from the press to an open microphone, and whether the words arrived", f"{r}; with snapd as always {base}; notifications={S.notes(t)}")
        L.check(f"{label}: a dictation still starts and its words arrive", all(ok for _, ok in r), f"{r}")
        slow = [l for l, _ in r if l is None or l > max((b for b, _ in base if b), default=1) + 1]
        L.check(f"{label}: the microphone opens as soon as always", not slow, f"{r}; always {base}")
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("snapd back: VOCO dictates", live and L.good(ref, got), repr(got)); S.rest()


def frozen(times, seconds):
    """VOCO doesn't run for some seconds while the person presses the shortcut once."""
    wrong = []
    for i in range(times):
        for want in (True, False):
            time.sleep(1.5); pid = L.voco_pid(); L.sh(f"kill -STOP {pid}"); time.sleep(.2); L.toggle(); time.sleep(seconds); L.sh(f"kill -CONT {pid}"); time.sleep(4)
            on = L.recording(); heard = S.toggles(4)
            if on != want: wrong.append((i, "start" if want else "stop")); L.log(f"frozen, press {i} to {'start' if want else 'stop'}: recording={on}; toggles heard {heard}\n" + S.trace("received|ignored|entered|debounced|emitted", 14)); S.rest(); break
        S.rest()
    L.check(f"VOCO frozen for {seconds} s: one press is one toggle", not wrong, f"{times} rounds of start and stop; wrong: {wrong}")


def gone():
    """The shortcut held down with no VOCO running: each repeat may launch the snap."""
    L.quit_voco(); time.sleep(2); t = S.clock(); L.q.chord("meta_l+x", hold=3); n = L.me("pgrep -fc 'voco --toggle'")[1].strip(); load = L.sh("cat /proc/loadavg")[1]
    for _ in range(30):
        if L.me("pgrep -f 'voco --toggle' | wc -l")[1].strip() == "0": break
        time.sleep(1)
    L.note("the shortcut held for 3 s with no VOCO running", f"launches of voco --toggle still alive at its end: {n}, load {load}, all gone {S.clock() - t - 3:.1f} s later; notifications={S.notes(t)}")
    L.check("the shortcut held with no VOCO running starts nothing and leaves nothing", not L.voco_pid() and not L.recording(), S.scope()[-300:])


def run(P):
    if not L.SNAP: return L.note("snap_stall", "for the snap")
    S.notes_start(); S.start_traced()
    if not L.open_terminal(): return
    snapd()
    for seconds in P.get("frozen", [1.0, 3.5]): frozen(int(P.get("times", 4)), seconds)
    L.close_terminal(); gone(); L.start_voco(); L.ready(90); time.sleep(6)
