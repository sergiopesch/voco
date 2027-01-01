"""What tells a person's second press from GNOME's repeat of a held key? Round 1 showed that VOCO takes a second press
0.42 to 0.6 s after the first for a repeat (gnome_shortcut.rs classifies by time alone) and does nothing. Here: the
exact edges as VOCO hears them, and, from a shortcut of the lab's own on other keys, everything GNOME gives a command
that could settle it: when a held key's first and next repeats really come, at rest and on a busy computer; how often a
hold gives one repeat only; GNOME's own idle time at each call; and the start-up identifiers GNOME hands the command."""
import statistics, time
import vmlib as L
from scenarios import snap_lib as S

MK = "org.gnome.settings-daemon.plugins.media-keys"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"
IDLE = "--dest=org.gnome.Mutter.IdleMonitor /org/gnome/Mutter/IdleMonitor/Core org.gnome.Mutter.IdleMonitor.GetIdletime"
PROBE = f"""#!/bin/sh
t=$(date +%s%N)
i=$(dbus-send --session --print-reply=literal --reply-timeout=1000 {IDLE} 2>&1 | grep -oE '[0-9]+$')
echo "$t|$i|$DESKTOP_STARTUP_ID|$XDG_ACTIVATION_TOKEN" >> /tmp/lab-press.log
"""


def edges(gaps, times, how="at rest"):
    """Two presses, start then stop, and stop then start: the distance VOCO heard and whether the second counted."""
    rows, wrong = [], []
    for gap in gaps:
        for kind in ("start-stop", "stop-start"):
            for _ in range(times):
                if not S.rest(2.4): L.log("not at rest before a trial")
                time.sleep(1.2)
                if kind == "stop-start":
                    S.tap(); time.sleep(3)
                    if not L.recording(): L.log("the dictation for stop-start didn't begin"); continue
                t1 = S.tap(); time.sleep(max(0, gap - (time.monotonic() - t1))); t2 = S.tap(); time.sleep(2.3)
                on = L.recording(); right = on == (kind == "stop-start"); heard = S.toggles(2); ms = heard[-1][0] - heard[-2][0] if len(heard) == 2 else -1
                rows.append((kind, round(t2 - t1, 3), ms, heard[-1][1] if heard else None, on, right))
                if not right: wrong.append(ms)
    L.group(f"two presses {how}: kind, seconds between them, ms between them as VOCO heard, second counted, microphone open afterwards, right")
    for r in sorted(rows, key=lambda r: (r[0], r[2])): print(*r)
    L.end()
    for kind, want in (("start-stop", "closed"), ("stop-start", "open")):
        k = [r for r in rows if r[0] == kind]; lost = sorted(r[2] for r in k if not r[5]); kept = sorted(r[2] for r in k if r[5])
        L.check(f"two presses, {kind}, {how}: the microphone is {want} afterwards at every distance", bool(k) and not lost, f"{len(kept)} of {len(k)} right; the second press did nothing at {lost} ms; it counted at {kept} ms, as VOCO heard them")


def impatient(times):
    """A dictation that a second press half a second later should have stopped, and a person who presses again each
    0.3 s until the microphone closes. VOCO takes a press within 0.4 s of a "repeat" for the next repeat."""
    rows = []
    for _ in range(times):
        S.rest(2.4); time.sleep(1.5); t0 = S.tap(); time.sleep(max(0, .53 - (time.monotonic() - t0))); n = 1
        while n < 12:
            S.tap(); n += 1; time.sleep(.17)
            if not L.recording(): break
        rows.append((n - 1, round(time.monotonic() - t0, 1))); time.sleep(2); L.log("impatient: presses heard", S.toggles(n), "microphone open 2 s later:", L.recording())
    L.note("one press starts, then a press each 0.3 s from half a second on until the microphone closes: (presses it took, seconds)", str(rows))


def lines():
    """The probe's log: [(ms, GNOME's idle time in ms, start-up id, activation token)]."""
    got = []
    for l in L.me("cat /tmp/lab-press.log 2>/dev/null", keep=200000)[1].splitlines():
        f = l.split("|")
        if len(f) == 4 and f[0].isdigit(): got.append((int(f[0]) / 1e6, int(f[1]) if f[1].isdigit() else -1, f[2], f[3]))
    return sorted(got)


def held(seconds):
    """One press of the probe's keys held for some seconds. Returns the calls it made."""
    L.me("rm -f /tmp/lab-press.log"); L.q.key("meta_l", True); time.sleep(.05); L.q.key("j", True); time.sleep(seconds)
    L.q.key("j", False); time.sleep(.03); L.q.key("meta_l", False); time.sleep(1.0); return lines()


def twice(gap):
    """Two short presses of the probe's keys."""
    L.me("rm -f /tmp/lab-press.log"); t1 = None
    for _ in range(2):
        if t1: time.sleep(max(0, gap - (time.monotonic() - t1)))
        L.q.key("meta_l", True); time.sleep(.03); t1 = time.monotonic(); L.q.key("j", True); time.sleep(.06); L.q.key("j", False); time.sleep(.03); L.q.key("meta_l", False)
    time.sleep(1.0); return lines()


def spread(v): return f"{len(v)} values, {min(v):.0f} to {max(v):.0f}, middle {statistics.median(v):.0f}" if v else "none"


def evidence(times):
    L.me(f"cat > ~/lab-press.sh; chmod +x ~/lab-press.sh; P={BASE}/lab-probe/; S={MK}.custom-keybinding:$P; gsettings set $S name 'lab probe'; gsettings set $S command /home/tester/lab-press.sh; gsettings set $S binding '<Super>j'; "
         f"gsettings set {MK} custom-keybindings \"['{BASE}/voco/', '$P']\"", stdin=PROBE); time.sleep(2)
    one = held(.06)
    if not L.check("the lab's own shortcut runs its command once for one press", len(one) == 1, f"{one}\n{S.shortcuts()}"): return
    L.note("what GNOME hands a shortcut's command for one press", f"idle time {one[0][1]} ms; DESKTOP_STARTUP_ID={one[0][2]!r}; XDG_ACTIVATION_TOKEN={one[0][3]!r}")
    for busy in (False, True):
        how = "every processor busy" if busy else "at rest"; first, second, train, single, idle_press, idle_repeat, counts = [], [], [], 0, [], [], []
        if busy: L.app("sh -c 'for i in 1 2 3 4 5 6 7 8; do (while :; do :; done) & done; sleep 900'", "lab-hog"); time.sleep(2)
        for hold in (.44, .47, .49, .50, .51, .52, .53, .54, .56, .60, .70, 1.2) * (max(1, times // 2) if busy else times):
            c = held(hold); counts.append((hold, len(c)))
            if not c: continue
            idle_press.append(c[0][1]); idle_repeat += [x[1] for x in c[1:]]
            if len(c) > 1: first.append(c[1][0] - c[0][0])
            if len(c) == 2: single += 1
            if len(c) > 2: second.append(c[2][0] - c[1][0]); train += [b[0] - a[0] for a, b in zip(c[2:], c[3:])]
        gaps, idle_second = [], []
        for gap in (.40, .45, .50, .55, .60) * (max(1, times // 2) if busy else times):
            c = twice(gap)
            if len(c) == 2: gaps.append(c[1][0] - c[0][0]); idle_second.append(c[1][1])
        if busy: L.me("systemctl --user stop lab-hog 2>/dev/null; true"); time.sleep(1)
        L.log(f"{how}: (seconds held, calls):", sorted(counts))
        L.note(f"{how}: ms from a held press to its first repeat", spread(first)); L.note(f"{how}: ms from the first repeat to the next", spread(second)); L.note(f"{how}: ms between later repeats", spread(train))
        L.note(f"{how}: holds of 0.44 to 1.2 s that gave one repeat and no more", f"{single} of {len(counts)}")
        L.note(f"{how}: GNOME's idle time in ms, asked by the command itself", f"at a press {spread(idle_press)}; at repeats {spread(idle_repeat)}; at a real second press 0.4 to 0.6 s after the first {spread(idle_second)}")
        L.note(f"{how}: ms between two real presses as the command saw them", spread(gaps))
    c = held(.8); L.log("one held press, every call:", "\n".join(map(str, c[:14])))
    # May the snap ask GNOME for its idle time itself?
    L.me(f"for c in \"dbus-send --session --print-reply=literal {IDLE}\" \"gdbus call --session --dest org.gnome.Mutter.IdleMonitor --object-path /org/gnome/Mutter/IdleMonitor/Core --method org.gnome.Mutter.IdleMonitor.GetIdletime\"; do echo \"in the snap: $c\"; snap run --shell voco -c \"$c\" 2>&1 | tail -2; done", quiet=False)
    L.me(f"rm -f ~/lab-press.sh /tmp/lab-press.log; dconf reset -f {BASE}/lab-probe/; gsettings set {MK} custom-keybindings \"['{BASE}/voco/']\"")


def run(P):
    if not (L.SNAP and L.SESSION == "wayland" and L.DE == "gnome"): return L.note("snap_evidence", "only the snap on GNOME Wayland keeps its shortcut in GNOME's keyboard shortcuts")
    if P.get("evidence", True): evidence(int(P.get("holds", 3)))
    if P.get("edges", True):
        S.start_traced()
        if not L.open_terminal(): return
        edges(P.get("gaps", [.36, .39, .42, .44, .46, .50, .54, .58, .61, .64, .67, .72]), int(P.get("times", 2)))
        impatient(int(P.get("impatient", 4)))
        S.rest(); L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
