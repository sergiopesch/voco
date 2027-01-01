"""First in every computer of the snap: what snapd confines here, and a VOCO whose setup is really complete, with
GNOME's permission and its shortcut. Where the lab's own walk through setup missed a button, setup is walked again by
this file's eyes, so that what follows is about VOCO and not about a button the lab didn't read."""
import time
import vmlib as L
from scenarios import snap_lib as S


def run(P):
    if not L.SNAP: return L.note("snap_ready", "for the snap")
    S.on_path()
    L.sh("snap version; snap debug confinement; snap debug sandbox-features | cut -c1-400; snap list; snap connections voco; aa-status 2>/dev/null | head -4; ls -la /home/tester/snap/voco", quiet=False)
    L.me("gnome-shell --version; voco --version; voco --check-desktop-input; echo check-desktop-input=$?; gsettings get org.gnome.desktop.peripherals.keyboard delay; gsettings get org.gnome.desktop.peripherals.keyboard repeat-interval", quiet=False)
    walked = 0
    while not S.set_up() and S.gnome_wayland() and walked < 2:
        walked += 1; L.q.shot(f"setup-again-{walked}"); L.quit_voco(); time.sleep(1); L.me(f"rm -rf {L.CONFIG_DIR} {L.STATE_DIR}"); L.log("setup again:", S.walk_setup())
    if not L.check("the snap is set up: complete, allowed to type, its shortcut with GNOME", S.set_up(), f"walked again {walked} times | {L.config()} | {L.me(f'ls -la {L.CONFIG_DIR}')[1]}\n{S.shortcuts()}"): return
    if walked or not L.voco_pid(): L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(8)
    t = S.clock(); S.notes_start()
    if not L.open_terminal(): return
    wrong = []
    for i in range(3):
        got, ref, live = L.dictate(L.terminal_text, L.SHORT); S.rest()
        if not (live and L.good(ref, got)): wrong.append((i, live, got))
    L.check("the snap dictates, three times in a row", not wrong, f"wrong: {wrong} notifications={S.notes(t)}")
    got, ref, live = L.dictate(L.terminal_text, L.LONGER); S.rest(); e = L.wer(ref, got)
    L.check("the snap types a sentence of fifteen seconds", live and e <= .34, f"live={live} wer={e:.2f} got={got!r}")
    L.close_terminal()
