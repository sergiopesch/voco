"""VOCO stops answering for a moment, as on a computer that swaps or wakes from sleep: its process is frozen for 0.8 to
4 s while it is idle, and the shortcut is pressed during the freeze or some time after it. After up to 1.4 s the shortcut
must work at once. After longer, GNOME's companion, which gives a call 1.5 s, lets the shortcut go and asks again 2 s
later (integrations/gnome/README.md), and a press in between goes to the app: that is counted. Presses made during a freeze
must leave VOCO's view and the microphone in step, and VOCO opened again beside a frozen one must say that it hangs."""
import time
import vmlib as L
from scenarios import toggle_lib as T


def freeze(seconds): L.me(f"pkill -STOP -x voco; sleep {seconds}; pkill -CONT -x voco", timeout=60)


def outcome(before, m, wait=2.2):
    time.sleep(wait); c = T.tally(T.quiet(m, 1.0, 12)); rec = L.recording(); letters = T.new_text(before).lower().count("x") if T.MOD else 0
    return c, rec, letters, "VOCO" if T.reached(c) else "app" if letters else "NOBODY"


def back_to_rest():
    if L.recording(): T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .4)
    if L.recording(): T.cli([0]); time.sleep(3)
    time.sleep(4.5)


def opened_again(P):
    """A launcher click or `voco` beside a VOCO that hangs: status 1 and a message after about five seconds, and the window once it goes on."""
    exe = "snap run voco" if L.SNAP else "voco"; bad, rows = [], []
    for i in range(P.get("opened", 3)):
        m = T.mark(); pid = L.voco_pid(); L.me("pkill -STOP -x voco"); a = time.monotonic(); rc, out = L.me(f"timeout 20 {exe} 2>&1 | grep -v '^\\[' | tail -3; exit ${{PIPESTATUS[0]}}", 40); took = round(time.monotonic() - a, 1)
        L.me("pkill -CONT -x voco"); time.sleep(3); shown = T.surface_open(m); who = T.people(); rows.append((rc, took, shown, out[-160:]))
        if rc != 1 or not 4 <= took <= 9 or "answer" not in out or who["voco"] != 1 or L.voco_pid() != pid: bad.append((i, rows[-1], who))
        T.hide(m); time.sleep(1.5)
    L.check(f"VOCO opened again while it hangs: it says so after about 5 s and ends with status 1 ({len(rows)} times)", not bad, f"{bad}")
    L.note("opened again while it hangs: (status, s, the window showed once VOCO went on, what it said)", rows)


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now(); rows, bad, during = [], [], []
    for _ in range(P.get("reps", 1)):
        for secs in P.get("freezes", [.8, 1.4, 1.8, 4.0]):
            for after in P.get("after", [.1, 1.0, 2.0, 3.2]):
                before, m = L.terminal_text(), T.mark(); freeze(secs); time.sleep(after); T.press()
                c, rec, letters, went = outcome(before, m); rows.append((secs, after, went, int(rec)))
                if went != "VOCO" or letters or not rec: bad.append((secs, after, went, f"letters={letters} listening={rec} {T.line(c)}"))
                back_to_rest()
    short = [r for r in rows if r[0] <= 1.4]; missed = [b for b in bad if b[0] <= 1.4]; gone = [b for b in bad if b[0] > 1.4]
    L.check(f"the shortcut pressed 0.1 to 3.2 s after VOCO stood still for up to 1.4 s starts a dictation ({len(short)} times)", not missed, f"{len(missed)} did not: {missed[:8]}")
    L.check("a press after a freeze reaches VOCO or the app, never nobody", not any(b[2] == "NOBODY" for b in bad), bad[:8])
    L.note(f"the shortcut pressed 0.1 to 3.2 s after VOCO stood still for 1.8 to 4 s: presses that went to the app", f"{len(gone)} of {len(rows) - len(short)}: {[b[:3] for b in gone]}")
    L.note("after a freeze: (frozen s, pressed s after it, who got the key, listening)", rows)
    # Pressed while VOCO is frozen: the person sees nothing happen. Counted, and what follows must be sound.
    bad = []; T.companion() and T.bus_on()
    for secs, k in P.get("during", [(1.2, 1), (2.0, 1), (3.0, 1), (3.0, 1), (4.0, 1), (3.0, 2), (3.0, 3)]):
        before, m, zero = L.terminal_text(), T.mark(), T.wall(); L.me(f"(pkill -STOP -x voco; sleep {secs}; pkill -CONT -x voco) >/dev/null 2>&1 &"); time.sleep(.3)
        for i in range(k): T.press(); time.sleep(.6)
        time.sleep(max(0, secs - .3 - .6 * k)); c, rec, letters, went = outcome(before, m, 4.5); thinks = T.belief(T.events(m)); during.append((secs, k, T.reached(c), c["emitted"], letters, int(rec)))
        if (rec and thinks == "idle") or (not rec and thinks == "recording") or T.unhanded(c): bad.append((secs, k, f"listening={rec} thought={thinks} {T.line(c)}"))
        back_to_rest()
        if T.companion(): L.log(f"frozen {secs} s, pressed {k} times 0.3 s into it: the companion and VOCO in ms since then:", L.me(f"python3 ~/guest/toggle_bus.py {zero:.3f} {T.wall():.3f}")[1][:1500])
    T.companion() and T.bus_off()
    L.check("presses while VOCO is frozen leave its view and the microphone in step", not bad, f"{bad}")
    L.note("pressed during a freeze: (frozen s, presses 0.6 s apart, reached VOCO, toggles, letters in the app, listening afterwards)", during)
    opened_again(P)
    who = T.people(); L.check("stall: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1, who)
    L.check("stall: nothing crashed", not L.crashes(since), L.crashes(since))
    T.one_dictation("stall: the next dictation is whole"); L.close_terminal()
