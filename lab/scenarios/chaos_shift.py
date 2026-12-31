"""X11 only: VOCO killed at a chosen instant of its paste keys, time after time. VOCO types with the X server's own test
keyboard, which keeps down whatever a killed VOCO left down: Shift, or Shift and a repeating Insert. The next VOCO must let
go of it as it starts, before the person touches anything, and its first paste must be whole. A VOCO that is asked to end
in the middle of a paste must finish the paste's keys first."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def strike(name, s, delay):
    """Ends VOCO delay ms after it pressed Shift for a paste. True when it did."""
    if C.begin(12) is None: L.check(f"{name}: the dictation started", False, L.voco_log(12)); return False
    speech = L.play(L.clip(L.LONGER[0])); r = C.strike("x11", C.main(), s, 25, delay); L.log(name, r, C.probe("down")); speech.wait()
    if not r.get("hit"): L.note(f"{name}: the instant was found", str(r)); return False
    return True


def killed(i, delay, s="KILL"):
    """Nobody touches the keyboard but for one letter; VOCO starts again, and the person dictates twice by the shortcut."""
    name = f"voco {s} {delay} ms into a paste #{i}"
    if not strike(name, s, delay): return
    held = C.probe("down"); size = len(L.terminal_text()); time.sleep(2); grew = len(L.terminal_text()) - size; stuck = C.typed_letter(); n = C.mark(); C.start()
    L.note(f"{name}: until VOCO starts again", f"keys down={held}; the letter a arrives as {stuck!r}; characters that kept coming in 2 s={grew}")
    size = len(L.terminal_text()); time.sleep(1.5); still = len(L.terminal_text()) - size; down = C.probe("down") or {}; letter = C.typed_letter()
    L.check(f"{name}: once VOCO has started, no key is down, nothing keeps coming and a letter is lower case", letter == "a" and not still and down.get("down") == [], f"the letter a arrived as {letter!r}; {still} characters in 1.5 s; {down}")
    first, o1, _ = C.dictate(L.LONGER, 15); told = C.since(n); time.sleep(1); second, o2, _ = C.dictate(L.LONGER, 15); a, b = L.wer(REF, first), L.wer(REF, second)
    L.check(f"{name}: the first dictation of the next VOCO arrives whole", o1 is not None and "[2~" not in first and a <= .34 and first[:3] == "He ", f"wer={a:.2f} told={told} got={first!r}")
    L.check(f"{name}: the second one does", o2 is not None and "[2~" not in second and b <= .34, f"wer={b:.2f} got={second!r}")


def asked(i, delay):
    """SIGTERM in the middle of a paste, as a sign-out sends it: VOCO finishes the keys, and nothing is left down."""
    name = f"voco TERM {delay} ms into a paste #{i}"; ids = C.ids(); before = L.terminal_text()
    if not strike(name, "TERM", delay): return
    down = C.probe("down") or {}; letter = C.typed_letter(); typed = L.terminal_text()[len(before):]; ran = not C.main(); C.start(); kept = C.kept_since(ids)
    L.check(f"{name}: VOCO ends, no key is left down and a letter is lower case", ran and letter == "a" and down.get("down") == [], f"ended={ran}; {down}; the letter a arrived as {letter!r}")
    L.check(f"{name}: the words are in Review", C.covers(kept, typed[:-1], REF), f"typed={typed!r}; Review={kept!r}")


def run(P):
    since = L.now(); C.setup()
    if L.SESSION != "x11": return L.note("chaos_shift", "only an X11 session types with the X server's test keyboard")
    if not L.open_terminal(): return
    # Shift goes down at 0, Insert at 12, up at 24, and Shift up at 36 ms.
    for i, d in enumerate(P.get("delays", [0, 14, 18, 28, 6, 20])): C.step(f"killed at {d} ms #{i + 1}", killed, i + 1, d)
    for i, d in enumerate(P.get("asked", [0, 14, 28])): C.step(f"asked to end at {d} ms #{i + 1}", asked, i + 1, d)
    C.finish("chaos_shift", since)
