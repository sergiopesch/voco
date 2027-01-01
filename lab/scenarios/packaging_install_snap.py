"""The guided installer on a computer that has VOCO's snap from the Snap Store, set up and running. Only one VOCO can run,
so the installer must stop before it downloads anything, name the command that removes the snap, and leave the snap as it
is. Then the person does what it says and runs it again: now it installs, and its own VOCO opens. Ubuntu only."""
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
    version = L.sh("snap list voco 2>/dev/null | tail -1")[1]
    for name, k in (("with VOCO's snap installed and running", {}), ("with VOCO's snap installed, over SSH", {"how": "ssh"})):
        r = C.installer(name, timeout=800, **k)
        L.check(f"{name}: the installer stops with status 1 before the download", r.status == 1 and C.state() == "" and not r.has("received") and (r.seconds or 99) < 20, f"status={r.status} after {r.seconds}s dpkg: {C.state()!r}\n{r.tail(900)}")
        L.check(f"{name}: it says that VOCO is installed as a snap, and how to install this one instead", r.has(r"VOCO is installed as a snap, and only one VOCO can run") and r.has(r"sudo snap remove voco"), r.tail(700)); C.stray(name)
    after = procs(); L.q.shot("snap-after")
    L.check("with the snap installed: the snap and the VOCO that runs are left as they were", after == before and L.sh("snap list voco 2>/dev/null | tail -1")[1] == version, f"before: {before}\nafter: {after}")
    # What the message says to do, with the snap's VOCO still open.
    rc, out = L.sh("snap remove voco 2>&1 | tail -2", timeout=600, quiet=False); time.sleep(3)
    L.check("the snap is removed, its VOCO with it", rc == 0 and L.sh("snap list voco 2>&1")[0] != 0 and not L.voco_pid(), f"{out[-200:]} running: {procs()}")
    r = C.installer("once the snap is removed", timeout=800); L.wait("VOCO", L.voco_pid, 25); time.sleep(6); now = procs(); L.q.shot("snap-removed")
    L.check("once the snap is removed: the installer installs VOCO", r.status == 0 and C.installed() and C.health("once the snap is removed"), f"status={r.status} {C.state()!r}\n{r.tail(700)}")
    L.check("once the snap is removed: it opens the VOCO it installed", "/usr/bin/voco" in now and "/snap/" not in now, now)
    left = L.me("ls -d ~/snap/voco ~/.config/autostart/* /var/lib/snapd/desktop/applications/voco* 2>&1 | tr '\\n' ' '")[1]; L.note("once the snap is removed: what the person's folders still hold of it", left)
    L.me("pkill -x voco; sleep 2; pkill -9 -x voco; true"); L.seed_config(); L.start_voco(); L.ready(90); time.sleep(6)
    L.check("once the snap is removed: VOCO starts and dictates", L.canary("the package after the snap"), procs())
