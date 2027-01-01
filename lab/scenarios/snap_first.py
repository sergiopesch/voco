"""The first press after a start. On Ubuntu 26.04 one start in five was followed by a dictation that never began. So:
VOCO started again and again, each time with one press a set time after it owns its name on the session bus, which is
when GNOME's shortcut can reach it; the press must open the microphone, once, however early it came."""
import time
import vmlib as L
from scenarios import snap_lib as S, toggle_lib as T

OWNED = "gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.NameHasOwner com.sergiopesch.voco.Panel"


def run(P):
    if not L.SNAP: return L.note("snap_first", "for the snap")
    S.notes_start(); rows = []
    if not L.open_terminal(): return
    for after in P.get("after", [0, .5, 1, 2, 4]) * int(P.get("times", 2)):
        L.quit_voco(); time.sleep(1.5); m = T.mark(); t = S.clock()
        L.me("systemctl --user reset-failed lab-voco 2>/dev/null; systemctl --user stop lab-voco 2>/dev/null; systemd-run --user --collect -q --unit=lab-voco -p KillMode=process -E VOCO_PERFORMANCE_LOG=1 -E VOCO_HOTKEY_TRACE=1 -- snap run voco")
        t0 = time.monotonic(); up = L.wait("VOCO's name on the bus", lambda: "true" in L.me(OWNED)[1], 40, .1); name = time.monotonic() - t0
        if not up: rows.append((after, None, False)); continue
        time.sleep(after); L.toggle(); pressed = time.monotonic(); live = L.wait("the microphone", L.recording, 25, .3); took = round(time.monotonic() - pressed, 1)
        time.sleep(3); still = L.recording(); rows.append((after, took if live else None, bool(live) and still))
        if not (live and still):
            L.q.shot(f"first-press-{after}"); L.log(f"pressed {after} s after VOCO had its name ({name:.1f} s after its start): opened={bool(live)} still open={still} notifications={S.notes(t)}\ntrace: {T.events(m)[-24:]}\n{L.voco_log(20)}")
        L.ready(60); time.sleep(2); S.rest()
    L.check("the first press after a start opens the microphone, once", all(ok for _, _, ok in rows), f"{sum(ok for _, _, ok in rows)} of {len(rows)}: (seconds after VOCO had its name, seconds until the microphone opened, and stayed open) {rows}")
    L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
