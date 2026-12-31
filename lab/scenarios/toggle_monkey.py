"""Anything at any moment: random bursts of the shortcut, `voco --toggle`, double presses, holds, second starts, launcher
clicks, Escape and the tray's or panel's Stop, with random pauses and speech over them. After each burst VOCO must be
one process with one worker, its own view must match the microphone, one press must close it, no shortcut key may have
landed in the app, and an ordinary dictation must arrive whole. A failure names its seed, which repeats the burst."""
import random, re, time
import vmlib as L
from scenarios import toggle_lib as T
from scenarios import toggle_bursts as B
from scenarios import toggle_instances as I

PAUSES = [.02, .1, .15, .3, .5, .8, 1.4, 2.5]


def burst(seed, steps):
    r = random.Random(seed); said, voice, tray_stop = [], None, T.tray("Stop dictation")[0]
    kinds = ["press"] * 7 + ["command"] * 4 + ["double", "double", "hold", "second start", "second start", "launcher", "escape", "escape", "speak", "speak", "speak"] + (["tray stop"] * 2 if tray_stop else []) + (["pill"] * 2 if L.DE == "gnome" else [])
    for _ in range(steps):
        k = r.choice(kinds); pause = r.choice(PAUSES); said.append(f"{k} {pause}")
        if k == "press": T.press(r.choice([.013, .05, .12]))
        elif k == "command": L.me("(voco --toggle) >/dev/null 2>&1 &")
        elif k == "double": T.press(); time.sleep(r.choice([.08, .14, .2, .3])); T.press()
        elif k == "hold": B.hold(r.choice([.4, .8, 1.5]))
        elif k == "second start": L.me(f"({I.EXE}) >/dev/null 2>&1 &")
        elif k == "launcher": I.launcher()
        elif k == "escape": L.q.chord("esc", .02)
        elif k == "tray stop": T.tray("Stop dictation", True)
        elif k == "pill":
            at = T.pill("Stop dictation")
            if at: L.q.click(at[0], at[1]); time.sleep(.1); L.q.move(640, 420)
        elif k == "speak" and (voice is None or voice.poll() is not None): voice = L.play(L.clip(r.choice([L.SHORT, L.LONGER])[0]))
        time.sleep(pause)
    if voice is not None and voice.poll() is None: voice.terminate()
    return said


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now(); start = T.mark(); table, bad = [], 0
    for n in range(P.get("bursts", 10)):
        seed = P.get("seed", 474) * 1000 + n; before, m = L.terminal_text(), T.mark(); t = time.monotonic(); said = burst(seed, P.get("steps", 25)); took = time.monotonic() - t
        T.hide(start); ev = T.quiet(m, 2.5, 40); c = T.tally(ev); rec, thinks, closed = T.bring_to_rest(f"burst {seed}", ev); who = T.people(); new = T.new_text(before)
        keys = "[19~" in new or bool(T.MOD and re.search(r"(?<![A-Za-z'])[xX]+(?![A-Za-z'])", new.replace("\x1b", " ")))
        wrong = [w for w, is_so in (("not one VOCO and one worker", who["voco"] != 1 or who["workers"] != 1), ("the shortcut's key in the app", keys), ("microphone open while VOCO shows idle", rec and thinks == "idle"),
                 ("VOCO shows it listens, no microphone", not rec and thinks == "recording"), ("one press did not close the microphone", not closed), ("a press taken and dropped", T.unhanded(c) != 0)) if is_so]
        L.q.click(640, 420); time.sleep(2.0); whole = T.one_dictation(f"burst {seed}: the next dictation is whole"); table.append((seed, round(took), c["entered"], c["emitted"], c["starts"], c["stops"], c["launch"], c["shown"], int(rec), thinks))
        if wrong or not whole:
            bad += 1; L.check(f"burst {seed}: VOCO is sound afterwards", False, f"{wrong} {who} listening={rec} thought={thinks} {T.line(c)} text={new[-120:]!r}")
            L.log("the burst:", " | ".join(said)); L.log("VOCO traced:", [(e, b, t_) for e, b, t_ in ev if e in T.SHORT][-60:]); L.q.shot(f"monkey-{seed}")
        time.sleep(1.5)
    L.check(f"{len(table)} random bursts of {P.get('steps', 25)} actions leave VOCO sound", not bad, f"{bad} did not")
    L.note("bursts: (seed, seconds, presses VOCO took, toggles, starts, stops, second starts, windows shown, listening at the end, VOCO thought)", table)
    L.check("monkey: nothing crashed", not L.crashes(since), L.crashes(since))
    L.note("monkey: VOCO's processes", f"{T.people()} {L.usage(5)}"); L.close_terminal()
