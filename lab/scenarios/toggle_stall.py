"""VOCO stops answering for a moment, as on a computer that swaps or wakes from sleep: its process is frozen for 0.8 to
4 s while it is idle, and the shortcut is pressed during the freeze or some time after it. Once VOCO answers again the
shortcut must work at once, no key may land in the app, and VOCO must end where its presses left it. (GNOME's companion
gives a call 1.5 s; after one that failed it lets the shortcut go and asks again 2 s later.)"""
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
    L.check(f"the shortcut pressed 0.1 to 3.2 s after VOCO was frozen for 0.8 to 4 s starts a dictation ({len(rows)} times)", not bad, f"{len(bad)} did not: {bad[:8]}")
    L.note("after a freeze: (frozen s, pressed s after it, who got the key, listening)", rows)
    # Pressed while VOCO is frozen: the person sees nothing happen. Counted, and what follows must be sound.
    bad = []
    for secs, k in P.get("during", [(1.2, 1), (3.0, 1), (3.0, 2), (3.0, 3)]):
        before, m = L.terminal_text(), T.mark(); L.me(f"(pkill -STOP -x voco; sleep {secs}; pkill -CONT -x voco) >/dev/null 2>&1 &"); time.sleep(.3)
        for i in range(k): T.press(); time.sleep(.6)
        time.sleep(max(0, secs - .3 - .6 * k)); c, rec, letters, went = outcome(before, m, 4.5); thinks = T.belief(T.events(m)); during.append((secs, k, T.reached(c), c["emitted"], letters, int(rec)))
        if (rec and thinks == "idle") or (not rec and thinks == "recording") or T.unhanded(c): bad.append((secs, k, f"listening={rec} thought={thinks} {T.line(c)}"))
        back_to_rest()
    L.check("presses while VOCO is frozen leave its view and the microphone in step", not bad, f"{bad}")
    L.note("pressed during a freeze: (frozen s, presses 0.6 s apart, reached VOCO, toggles, letters in the app, listening afterwards)", during)
    who = T.people(); L.check("stall: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1, who)
    L.check("stall: nothing crashed", not L.crashes(since), L.crashes(since))
    T.one_dictation("stall: the next dictation is whole"); L.close_terminal()
