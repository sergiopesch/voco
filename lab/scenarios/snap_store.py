"""Puts the Snap Store's VOCO in place of this branch's snap, as a new user gets it: snap remove --purge, then
snap install voco. The store must connect the microphone and the session checks itself (docs/install.md, Snap Store).
Setup is walked on the screen with the param "setup"; this branch's snap stays in /root/voco.snap for the refresh
that follows."""
import time
import vmlib as L
from scenarios import snap_lib as S

AFTER = False   # VOCO isn't set up yet


def run(P):
    L.quit_voco()
    L.sh("ls -l /root/voco.snap; snap list voco 2>&1; snap remove --purge voco 2>&1 | tail -2; ls -la /home/tester/snap 2>&1 | head; snap saved 2>&1 | head -5", timeout=300, quiet=False)
    L.me("dconf reset -f /org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/; gsettings reset org.gnome.settings-daemon.plugins.media-keys custom-keybindings; true")
    rc, out = L.sh("snap install voco 2>&1; snap list voco; snap connections voco; snap info voco | sed -n '/^channels/,$p' | head -8", timeout=900, quiet=False)
    L.check("snap install voco", rc == 0 and "voco" in L.sh("snap list voco")[1], out[-400:])
    plugs = L.sh("snap connections voco")[1]
    connected = {p: any(l.split()[1:3] and l.split()[1] == f"voco:{p}" and l.split()[2] != "-" for l in plugs.splitlines() if len(l.split()) >= 3) for p in ("audio-record", "login-session-observe")}
    L.check("the store connects audio-record and login-session-observe itself", all(connected.values()), f"{connected}\n{plugs}")
    L.me("voco --version; voco --check-desktop-input; echo check-desktop-input=$?", quiet=False)
    L.note("processes in the snap's cgroups before the first launch", S.scope())
    if not P.get("setup"): return
    if L.SESSION == "wayland":
        ok = S.walk_setup() or S.walk_setup(started=False)
        L.check("the store's VOCO: setup, from first launch to Done", ok, L.me(f"cat {L.CONFIG_DIR}/config.json; ls {L.CONFIG_DIR}")[1][:600])
        if not ok: L.quit_voco(); time.sleep(2); L.seed_config()
    else: L.seed_config()
    L.quit_voco(); time.sleep(1); L.start_voco(); L.ready(90); time.sleep(8)
    if not L.open_terminal(): return
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("the store's VOCO dictates", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest(); L.close_terminal()
