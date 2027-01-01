"""The screen locked while the snap dictates. "Locking your screen stops a dictation" (docs/everyday-use.md), and the
microphone must not listen behind the lock. Round 2, on GNOME X11: with the session permission taken away in the middle
of the dictation VOCO no longer saw the lock, and recorded behind it 15 s later and on; on Wayland GNOME's own end of
the typing session stopped it. Here each case several times, watched for up to a minute; and with the GNOME panel, which
needs no typing session. Then the permission given back: VOCO must see the next lock again without a restart."""
import time
import vmlib as L
from scenarios import snap_lib as S

PLUG = "login-session-observe"


def locked(away, seconds):
    """One dictation, the screen locked in the middle. Returns (dictated, locked, seconds until the microphone closed or None, what VOCO said, text typed)."""
    S.rest(); t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(1); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(3)
    if away: L.sh(f"snap disconnect voco:{PLUG}"); time.sleep(2)
    did = L.lock(); t0 = time.monotonic(); closed = None
    while time.monotonic() - t0 < seconds:
        if not L.recording(): closed = round(time.monotonic() - t0, 1); break
        time.sleep(.7)
    if closed is None: L.q.shot(f"microphone-open-behind-the-lock-{L.SESSION}")
    speech.wait(); L.unlock(); time.sleep(1.5); back = L.recording(); n = S.notes(t); L.q.click(640, 420); time.sleep(.5); typed = L.terminal_text()[len(before):]
    L.log("locked", dict(away=away, live=live, locked=did, closed=closed, open_after_unlock=back, typed=typed, notifications=n, sessions=S.typing_sessions()))
    S.rest()
    if away: L.sh(f"snap connect voco:{PLUG}"); time.sleep(12)   # VOCO asks snapd every ten seconds whether it is back
    return live, did, closed, n, typed


def run(P):
    if not L.SNAP: return L.note("snap_lock", "for the snap")
    how = P.get("how", ""); how = f" {how}" if how else ""
    if P.get("panel"): L.me("voco --check-panel; echo check-panel=$?", quiet=False); how = " with the GNOME panel"
    S.notes_start()
    if not L.open_terminal(): return
    for away, times in ((False, int(P.get("with", 1))), (True, int(P.get("without", 3))), (False, 1)):
        rows = [locked(away, float(P.get("seconds", 45))) for _ in range(times)]
        what = f"locked while dictating{how}, " + ("the session permission taken away in the middle" if away else "with the session permission")
        L.check(f"{what}: the microphone closes within 5 s", all(live and did and c is not None and c <= 5 for live, did, c, _, _ in rows), f"seconds after the lock (None: still open after {P.get('seconds', 45)}): {[r[2] for r in rows]}; dictated {[r[0] for r in rows]}, locked {[r[1] for r in rows]}")
        L.check(f"{what}: VOCO says that the dictation stopped", all(any("stopped" in (a + b).lower() or PLUG in a + b for _, a, b in r[3]) for r in rows), str([r[3] for r in rows]))
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check(f"after the locks{how} VOCO dictates", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest()
    L.close_terminal()
    if P.get("panel"):   # what follows is about the snap alone again
        L.me("gnome-extensions disable voco-panel@sergiopesch.com; gnome-extensions uninstall voco-panel@sergiopesch.com; true", quiet=False); time.sleep(3)
        # The same through GNOME's typing session, which GNOME itself ends at the lock: VOCO must still say why it stopped.
        if P.get("plain"): run({"without": int(P["plain"])})
