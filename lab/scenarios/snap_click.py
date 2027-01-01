"""VOCO's launcher clicked. "A click on VOCO's launcher opens the popover whether or not VOCO was running" (AGENTS.md).
In round 2, on Ubuntu 24.04 Wayland, two starts beside a running VOCO opened nothing. Here ten real clicks beside a
running VOCO and four with none running, each asked twice: does VOCO's own trace say that it showed its window, and do
the words of the window stand on the screen? Two plain `gio launch` starts beside them, which carry no click."""
import time
import vmlib as L
from scenarios import snap_lib as S, toggle_lib as T


def looks(m, seconds):
    """(VOCO says it showed its window, its words are on the screen, seconds until VOCO said so)."""
    t = time.monotonic(); said = L.wait("VOCO's window", lambda: T.surface_open(m), seconds, .3); took = round(time.monotonic() - t, 1)
    time.sleep(1.5); w = S.eyes(); return bool(said), S.near(w, "Hide to tray") or S.near(w, "System default") or S.near(w, "Speak when ready"), took if said else None


def run(P):
    if not L.SNAP: return L.note("snap_click", "for the snap")
    S.notes_start(); L.quit_voco(); time.sleep(1); S.start("-E VOCO_PERFORMANCE_LOG=1 -E VOCO_HOTKEY_TRACE=1"); how = {}
    if not L.open_terminal(): return
    for kind, click, n in (("a click", S.click_launcher, int(P.get("running", 10))), ("a plain start", lambda: L.me(f"systemd-run --user --collect -q -p KillMode=process -- gio launch {L.ENTRY}"), 2)):
        rows = how[kind] = []
        for i in range(n):
            m = T.mark(); t = S.clock(); click(); rows.append(looks(m, 8))
            if not all(rows[-1][:2]): L.q.shot(f"launcher-{kind.split()[-1]}-{i}"); L.log("VOCO's window didn't open", rows[-1], S.notes(t), T.events(m)[-10:], "\n" + L.voco_log(8))
            T.hide(m)
    a = how["a click"]; L.check("the launcher clicked while VOCO runs opens its window", all(s and w for s, w, _ in a), f"{sum(s and w for s, w, _ in a)} of {len(a)}: (VOCO says shown, seen on the screen, seconds) {a}")
    L.note("`gio launch` beside a running VOCO, which names no launcher", how["a plain start"])
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("after the clicks VOCO dictates into the app", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest()
    rows = []
    for i in range(int(P.get("cold", 4))):
        L.quit_voco(); time.sleep(2); L.me("systemctl --user set-environment VOCO_HOTKEY_TRACE=1"); m = T.mark(); S.click_launcher(); rows.append(looks(m, 40)); L.ready(60)
        if not all(rows[-1][:2]): L.q.shot(f"launcher-cold-{i}"); L.log("no window at a cold click", rows[-1], T.events(m)[-10:], "\n" + L.voco_log(12))
        time.sleep(2); T.hide(m)
    L.check("the launcher clicked with no VOCO running starts it and opens its window", all(s and w for s, w, _ in rows), f"{sum(s and w for s, w, _ in rows)} of {len(rows)}: {rows}")
    L.me("systemctl --user unset-environment VOCO_HOTKEY_TRACE"); L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
