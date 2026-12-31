"""X11 only: VOCO killed at the instant it holds Shift for a paste, time after time. How long does Shift stay held, and
does it still cost words after the person has tapped Shift and types normally again? VOCO types with the X server's own
test keyboard, which keeps its Shift down; a press of a key that is down does nothing, so the next paste would go out
as a bare Insert (^[[2~ in a terminal) that VOCO counts as typed."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def kill_at_shift(name):
    """Kills VOCO while it holds Shift. True when it did."""
    if C.begin(12) is None: L.check(f"{name}: the dictation started", False, L.voco_log(12)); return False
    speech = L.play(L.clip(L.LONGER[0])); r = C.strike("x11", C.main(), "KILL", 25); speech.wait()
    if not r.get("hit"): L.note(f"{name}: the instant was found", str(r)); return False
    return True


def tapped(i, cure):
    """The person taps Shift, their keyboard is normal again, VOCO starts again and they dictate twice."""
    name = f"killed at a paste #{i}, Shift tapped" + (", VOCO's Shift let go in the X server" if cure else "")
    if not kill_at_shift(name): return
    stuck = C.typed_letter(); L.q.chord("shift"); time.sleep(.4); now = C.typed_letter()
    L.check(f"{name}: the keyboard types lower case after the kill, with nothing done", stuck == "a", f"the letter a arrived as {stuck!r}; after the person tapped Shift as {now!r}")
    if cure: L.log("probe", C.probe("xtest-up"))
    n = C.mark(); C.start(); first, o1, _ = C.dictate(L.LONGER, 15); told = C.since(n); time.sleep(1); second, o2, _ = C.dictate(L.LONGER, 15)
    a, b = L.wer(REF, first), L.wer(REF, second)
    L.check(f"{name}: the first dictation of the next VOCO arrives whole", o1 is not None and "[2~" not in first and first[:3] == "He ", f"wer={a:.2f} told={told} got={first!r}")
    L.check(f"{name}: the second one does", o2 is not None and "[2~" not in second and b <= .34, f"wer={b:.2f} got={second!r}")


def untapped():
    """Nobody touches Shift: VOCO is started again and used by its shortcut, then by voco --toggle."""
    name = "killed at a paste, Shift not touched"
    if not kill_at_shift(name): return
    n = C.mark(); C.start(); before = L.terminal_text(); key = C.begin(6) is not None
    if not key: L.me("voco --toggle"); L.wait("the microphone", L.recording, 8, .3)
    live = L.recording(); time.sleep(.5); L.say(L.LONGER); time.sleep(.7); L.me("voco --toggle"); C.closed(); got = C.arrived(before)
    L.check(f"{name}: the next VOCO's shortcut works", key, f"the app got {got[:3]!r}")
    L.check(f"{name}: a dictation started with voco --toggle arrives, or the person is told where the words are", live and (L.wer(REF, got) <= .34 or bool(C.since(n))), f"microphone={live} got={got!r} told={C.since(n)} clipboard={L.me('timeout 3 xclip -o -selection clipboard 2>/dev/null | head -c 200')[1]!r}")
    L.q.chord("shift")


def run(P):
    since = L.now(); C.setup()
    if L.SESSION != "x11": return L.note("chaos_shift", "only an X11 session types with the X server's test keyboard")
    if not L.open_terminal(): return
    for i in range(1, P.get("times", 5) + 1): C.step(f"Shift tapped #{i}", tapped, i, False)
    for i in range(1, 3): C.step(f"Shift let go #{i}", tapped, i, True)
    for i in range(2): C.step(f"Shift not touched #{i + 1}", untapped); C.probe("xtest-up")
    C.finish("chaos_shift", since)
