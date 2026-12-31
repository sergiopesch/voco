"""The shortcut pressed twice. GNOME runs the snap's shortcut for a press and again for each repeat of a held key and
says which to nobody, so VOCO must tell them apart. Round 2: of two presses 0.4 to 0.6 s apart the second did nothing,
13 of 24 times. Now every second press must count, at every distance, at rest and on a busy computer, whether it stops
a dictation or starts one; a row of presses must leave what their number says; and one held press, short or long, must
stay one press. The one length AGENTS.md leaves open, a press let go right after GNOME's first repeat, is counted
beside it: to start it may read as two everywhere, to stop it must be one where GNOME 50 tells of the modifiers."""
import time
import vmlib as L
from scenarios import snap_lib as S, snap_evidence, snap_keys, snap_timing

KEYS = "org.gnome.desktop.peripherals.keyboard"


def calls():
    """How often GNOME ran the shortcut for the last press."""
    heard = S.toggles(60); n = 1 if heard else 0
    for (a, _), (b, _) in zip(reversed(heard[:-1]), reversed(heard)):
        if b - a > 1500: break
        n += 1
    return n


def hold(seconds, stop):
    """One press held, from rest or in a dictation that has run 3 s. Returns (counted once, times GNOME ran the shortcut)."""
    if not S.rest(2.5): L.log("not at rest before a hold")
    time.sleep(1.8)
    if stop:
        S.tap(); time.sleep(3)
        if not L.recording(): L.log("the dictation for a hold didn't begin"); return None, 0
    L.q.chord("meta_l+x", hold=seconds); time.sleep(2.3); on = L.recording(); return on != stop, calls()


def holds(label, lengths, busy=False):
    """Each length held to start and held to stop."""
    for stop in (False, True):
        what = "stops" if stop else "starts"; rows = []
        for h in lengths:
            if busy: snap_timing.hog(True)
            try: rows.append((h, *hold(h, stop)))
            finally: busy and snap_timing.hog(False)
        L.check(f"{label}: a held press {what} one dictation and does nothing more", all(ok for _, ok, _ in rows), f"wrong: {[r for r in rows if not r[1]]} of (seconds held, right, times GNOME ran the shortcut) {rows}")


def just_past(times):
    """Presses let go right after GNOME's first repeat: 0.5 to 0.53 s with GNOME's own settings."""
    for stop in (False, True):
        rows = [(h, *hold(h, stop)) for h in (.50, .512, .525) * times]; two = [r for r in rows if r[2] == 2]; wrong = [r for r in two if not r[1]]
        L.note(f"a press let go right after GNOME's first repeat, to {'stop' if stop else 'start'}", f"GNOME ran the shortcut twice in {len(two)} of {len(rows)}; read as two presses in {len(wrong)} of those; {rows}")
        if stop and L.D in ("ubuntu2604", "fedora44"): L.check("GNOME 50: a press to stop let go right after the first repeat is one press", bool(two) and not wrong, f"{len(wrong)} of {len(two)} read as two")
        L.check(f"other lengths near it, to {'stop' if stop else 'start'}, are one press", all(r[1] for r in rows if r[2] != 2), str([r for r in rows if r[2] != 2]))


def rows_of(gaps, numbers):
    """Someone who presses again and again: every press counts, so an odd number leaves VOCO dictating."""
    wrong, all_ = [], []
    for gap in gaps:
        for n in numbers:
            S.rest(2.5); time.sleep(2); t = 0.0
            for _ in range(n):
                time.sleep(max(0, gap - (time.monotonic() - t)) if t else 0); t = S.tap()
            time.sleep(4); on = L.recording(); all_.append((gap, n, on))
            if on != bool(n % 2): wrong.append((gap, n, on)); L.log("a row of presses came out wrong", gap, n, on, S.toggles(n + 2), "\n" + S.trace("toggle|recording|stop", 24))
    L.check("rows of three to six presses leave what their number says", not wrong, f"wrong (seconds between presses, presses, dictating) {wrong} of {all_}")


def quick_repeat():
    """GNOME's shortest settings that people choose: the length of an ordinary press reaches the first repeat."""
    for delay, lengths, gaps in ((200, (.12, .206, .22, .3), (.38, .5, .7, .9)), (300, (.12, .31, .324, .5), (.48, .6, .8, 1.0))):
        L.me(f"gsettings set {KEYS} delay {delay}; gsettings set {KEYS} repeat-interval 20"); time.sleep(2.5)
        holds(f"GNOME repeats after {delay} ms", lengths)
        d = [(g, *snap_keys.double(g)) for g in gaps]   # nearer than 0.1 s to the repeat delay a press reads as its repeat, by design
        L.check(f"GNOME repeats after {delay} ms: two presses further apart than that are two", all(ok for _, ok, _ in d), f"(seconds between, right, ms VOCO heard): {d}")
    L.me(f"for k in delay repeat-interval repeat; do gsettings reset {KEYS} $k; done"); time.sleep(2.5); S.rest()


def run(P):
    if not S.gnome_wayland(): return L.note("snap_twice", "only the snap on GNOME Wayland keeps its shortcut in GNOME's keyboard shortcuts")
    S.notes_start(); S.start_traced()
    if not L.open_terminal(): return
    snap_evidence.edges(P.get("gaps", [.35, .40, .44, .48, .50, .52, .56, .60, .66, .75]), int(P.get("times", 3)))
    if P.get("busy", True):
        snap_timing.hog(True)
        try: snap_evidence.edges(P.get("busy_gaps", [.40, .50, .60]), 2, "while every processor is busy")
        finally: snap_timing.hog(False)
    rows_of(P.get("row_gaps", [.45, .6, .9]), P.get("rows", [3, 4, 5, 6]))
    holds("at rest", P.get("holds", [.2, .42, .6, .8, 1.5, 3.0]))
    if P.get("busy", True): holds("while every processor is busy", [.6, 1.0, 2.0], True)
    just_past(int(P.get("just_past", 3)))
    if P.get("quick_repeat", True): quick_repeat()
    if P.get("impatient", 3): snap_evidence.impatient(int(P.get("impatient", 3)))
    # What people type under the shortcut must not reach the app, however fast it is pressed.
    text = L.terminal_text(); L.check("no letter of the shortcut reached the app in all of this", "x" not in text.lower().replace("z", ""), repr(text[-300:]))
    S.rest(); L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
