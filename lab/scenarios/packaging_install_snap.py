"""The guided installer on a computer that already has VOCO's snap from the Snap Store, set up and running: the page
says to install only one of the two, since both claim the same name on the session bus. What does the installer say,
which VOCO runs afterwards, and what does a person have to undo? Ubuntu only. Needs "package": "none"."""
import time
import vmlib as L
from scenarios import packaging_common as C

AFTER = False


def procs(): return L.me("for p in $(pgrep -x voco); do echo $p $(readlink /proc/$p/exe); done")[1].strip()


def run(P):
    if L.FAMILY != "ubuntu": return L.note("the installer over the snap", "not run: the snap is tried on Ubuntu")
    C.setup(); C.mend()
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true")
    if C.state(): C.remove(purge=True)
    rc, out = L.sh("snap install voco 2>&1 | tail -3; snap list voco 2>&1 | tail -1", timeout=1200, quiet=False)
    if not L.check("the Snap Store's VOCO installs", rc == 0 and "voco" in out and "error" not in out.lower(), out[-400:]): return
    L.me("systemctl --user reset-failed lab-voco-snap 2>/dev/null; systemd-run --user --collect -q --unit=lab-voco-snap -- snap run voco"); L.wait("the snap's VOCO", L.voco_pid, 40); time.sleep(8)
    before = procs(); L.note("before the installer: the VOCO that runs is the snap's", before); L.q.shot("snap-before")
    r = C.installer("with VOCO's snap installed and running", timeout=800)
    time.sleep(6); after = procs(); L.q.shot("snap-after")
    L.note("the installer with the snap installed and running", f"status={r.status} dpkg: {C.state()!r}\nrunning before: {before}\nrunning after: {after}\n{r.tail(900)}")
    L.check("with the snap installed: the installer says a snap of VOCO is there and that only one should be kept", r.has(r"(?i)\bsnap\b"), r.tail(500))
    both = L.me("command -v voco; ls /usr/share/applications/VOCO.desktop /var/lib/snapd/desktop/applications/voco_voco.desktop 2>&1; ls ~/.config/autostart/ ~/snap/voco/current/.config/autostart/ 2>&1 | tr '\\n' ' '")[1]
    L.note("with the snap and the package both installed: launchers and login entries", both)
    L.check("with the snap installed: 'Opening VOCO' opens the VOCO that was just installed, not the snap's", "/usr/bin/voco" in after and "/snap/" not in after, f"running after the installer: {after}")
    # What the person now has: two launchers named VOCO. Which one answers?
    L.me("pkill -x voco; sleep 3; pkill -9 -x voco; true"); pid = L.launch(seconds=30); time.sleep(6)
    L.note("after quitting both, a click on the package's launcher starts", procs()); L.q.shot("snap-launcher")
    L.me("pkill -x voco; sleep 2; true")
    rc, out = L.sh("snap remove --purge voco 2>&1 | tail -2", timeout=600, quiet=False)
    L.check("the snap is removed again, and the package's VOCO stays", C.installed() and L.sh("snap list voco 2>&1")[0] != 0, f"{C.state()!r} {out[-200:]}")
    if L.config() is None: L.seed_config()
    L.start_voco(); L.ready(90)
