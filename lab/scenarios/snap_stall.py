"""What the snap needs from others, not answering: snapd frozen (VOCO asks snapctl for its microphone permission at
each start and waits up to two seconds), snapd stopped, and snapd restarting at the moment of the press, as whenever it
updates itself, which must go unnoticed; none of it may be reported as a missing permission; and VOCO itself frozen for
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


MIC = "snap connect voco:audio-record"


def snapd(P):
    L.me("cat > ~/lab-watch.sh", stdin=WATCH)
    base = [opens("snapd as always") for _ in range(3)]
    # It restarts just before the press, as snapd does each time it updates itself.
    t = S.clock(); r = []
    for lead in (0, .5, 1, 2) * int(P.get("restarts", 2)):
        S.rest(); time.sleep(1); L.sh("systemctl restart --no-block snapd.service"); time.sleep(lead); r.append((lead, *opens(f"snapd restarted {lead} s before")))
    L.check("snapd restarting around the press: the dictation starts and its words arrive", all(ok for *_, ok in r), f"(seconds before, seconds until the microphone, words right) {r}; with snapd as always {base}; notifications={S.notes(t)}")
    # Stopped: whether a dictation starts may be the sound server's to say, but the permission is there and VOCO mustn't deny it.
    L.sh("systemctl start snapd.socket snapd.service", timeout=120); time.sleep(3); t = S.clock()
    L.sh("systemctl stop snapd.socket snapd.service; systemctl is-active snapd.service", quiet=False)
    L.me("snap run --shell voco -c 'snapctl is-connected audio-record; echo snapctl=$?' 2>&1 | tail -3", quiet=False)
    r = [opens("snapd stopped") for _ in range(3)]; n = S.notes(t); L.q.shot("snapd-stopped"); L.sh("systemctl start snapd.socket snapd.service", timeout=120); time.sleep(3)
    L.check("snapd stopped: VOCO doesn't say that its microphone permission is missing", not any(MIC in a + b for _, a, b in n), f"notifications={n}")
    L.check("snapd stopped: a dictation starts, or VOCO says why without blaming the microphone that is there", all(ok for _, ok in r) or bool(n) and not any("Connect a microphone" in a + b for _, a, b in n), f"{r}; with snapd as always {base}; notifications={n}")
    # Frozen: who else waits for it? The sound server asks snapd what a snap may record.
    t = S.clock(); L.sh("systemctl kill -s STOP snapd.service"); time.sleep(.5); L.toggle(); time.sleep(3)
    L.sh("ss -xpn 2>/dev/null | grep -E 'snapd' | head -8; for p in $(pgrep -f 'pipewire-pulse|pipewire|wireplumber'); do echo \"$p $(cat /proc/$p/comm) $(cat /proc/$p/wchan 2>/dev/null)\"; done", quiet=False)
    other = L.me("timeout 8 parecord -r --raw --format=s16le --rate=16000 --channels=1 /dev/stdout 2>&1 | head -c 32000 | wc -c")[1]; t0 = time.monotonic()
    while time.monotonic() - t0 < 15 and not S.notes(t): time.sleep(1)
    n, live = S.notes(t), L.recording(); L.sh("systemctl kill -s CONT snapd.service"); time.sleep(4); S.rest()
    L.note("snapd frozen: what a press did, and whether a program outside the snap records meanwhile", f"dictating 15 s later={live}; bytes another program recorded in 8 s={other}; notifications={n}")
    L.check("snapd frozen: VOCO doesn't say that its microphone permission is missing, and no microphone stays open", not any(MIC in a + b for _, a, b in n) and not L.recording(), f"{n}")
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
    snapd(P)
    for seconds in P.get("frozen", [1.0, 3.5]): frozen(int(P.get("times", 4)), seconds)
    L.close_terminal()
    if P.get("gone", True): gone()
    L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
