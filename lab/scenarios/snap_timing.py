"""The snap's shortcut is a GNOME keyboard shortcut, which reports a press again for each repeat and never a
release, so VOCO tells presses from repeats by their timing (gnome_shortcut.rs). Two presses in a row, at every
distance from a sixth of a second to more than one, must each count; and one press held down, short or long, at
rest or while the computer is busy, must start or stop exactly one dictation."""
import time
import vmlib as L
from scenarios import snap_lib as S


def state(seconds=2.6):
    time.sleep(seconds); return L.recording()


def two_presses(gaps, times):
    """Start then stop, and stop then start, with the second press `gap` after the first."""
    lost = {"start-stop": [], "stop-start": []}; tried = {"start-stop": 0, "stop-start": 0}
    for gap in gaps:
        for _ in range(times):
            # Start, then stop: the microphone must be closed afterwards.
            if not S.rest(): L.log("not at rest before a trial")
            time.sleep(2.5); t1 = S.tap(); time.sleep(max(0, gap - (time.monotonic() - t1))); t2 = S.tap(); tried["start-stop"] += 1
            if state():
                lost["start-stop"].append(round(t2 - t1, 3)); L.log(f"start-stop at {t2 - t1:.3f}s: still recording\n" + S.trace("toggle|repeat|press", 12))
            S.rest()
            # Stop, then start, during a dictation that has run for a while: it must record afterwards.
            time.sleep(2.5); S.tap(); time.sleep(3.2)
            if not L.recording(): L.log("the dictation for stop-start didn't begin"); continue
            t1 = S.tap(); time.sleep(max(0, gap - (time.monotonic() - t1))); t2 = S.tap(); tried["stop-start"] += 1
            if not state():
                lost["stop-start"].append(round(t2 - t1, 3)); L.log(f"stop-start at {t2 - t1:.3f}s: not recording\n" + S.trace("toggle|repeat|press", 12))
            S.rest()
    for kind in lost:
        L.check(f"two presses, {kind}: each one counts at every distance", not lost[kind], f"{tried[kind] - len(lost[kind])} of {tried[kind]} right; the second press did nothing at {sorted(lost[kind])} s; tried {gaps}")


def held(holds, label, busy=None):
    """One press held for `hold` seconds starts one dictation, and one more stops it."""
    wrong = []
    for hold in holds:
        if not S.rest(): L.log("not at rest before a hold")
        time.sleep(2.5)
        if busy: busy(True)
        L.q.chord("meta_l+x", hold=hold); on = state(3.0)
        speech = L.play(L.clip(L.SHORT[0])); time.sleep(1.2)
        L.q.chord("meta_l+x", hold=hold); off = not state(3.2); speech.wait(); time.sleep(1.0); still_off = not L.recording()
        if busy: busy(False)
        if not (on and off and still_off):
            wrong.append((hold, on, off, still_off)); L.log(f"held {hold}s {label}: started={on} stopped={off} stayed stopped={still_off}\n" + S.trace("toggle|repeat|press", 40))
        S.rest()
    L.check(f"a held shortcut toggles once, {label}", not wrong, f"{len(holds) - len(wrong)} of {len(holds)} right; (held s, started, stopped, stayed stopped): {wrong}; tried {holds}")


def hog(on):
    """Something else uses every processor, as a build or a video call does."""
    if on: L.app("sh -c 'for i in 1 2 3 4; do (while :; do :; done) & done; sleep 600'", "lab-hog"); time.sleep(1.5)
    else: L.me("systemctl --user stop lab-hog 2>/dev/null; true"); time.sleep(.5)


def run(P):
    if not (L.SNAP and L.SESSION == "wayland" and L.DE == "gnome"): return L.note("snap_timing", "only the snap on GNOME Wayland keeps its shortcut in GNOME's keyboard shortcuts")
    L.me("gnome-shell --version; gsettings get org.gnome.desktop.peripherals.keyboard delay; gsettings get org.gnome.desktop.peripherals.keyboard repeat-interval; gsettings get org.gnome.desktop.peripherals.keyboard repeat", quiet=False)
    S.start_traced()
    if not L.open_terminal(): return
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("with its trace on, VOCO dictates", live and L.good(ref, got), repr(got)); S.rest()
    two_presses(P.get("gaps", [.17, .25, .33, .40, .45, .50, .55, .60, .68, .80, 1.0, 1.3]), P.get("times", 2))
    held(P.get("holds", [.3, .42, .5, .58, .7, 1.0, 2.0, 4.0]), "at rest")
    held(P.get("busy_holds", [.42, .5, .58, .7, 1.0, 2.0, 4.0]), "while every processor is busy", hog)
    hog(False)
    L.note("the shortcut trace's kinds of events", L.me(f"grep -o '\"event\":\"[a-z_]*\"' {L.STATE_DIR}/hotkey-trace.jsonl | sort | uniq -c | sort -rn | head -30")[1])
    L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
