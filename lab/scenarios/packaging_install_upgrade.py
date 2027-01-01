"""The installer over what is already there: an upgrade from 2026.0.81 while VOCO runs, in the session, over SSH and as
root, and while it dictates; the terminal closed in the middle of an upgrade and the installer run again; a package
script that fails once; an install whose program file is gone; and the installer of an earlier release over a newer VOCO.
Runs well after packaging_install_journey, which leaves VOCO installed and set up."""
import time
import vmlib as L
from scenarios import packaging_common as C
from scenarios.packaging_install_faults import UNPACKING, kept_log

AFTER = False


def to_earlier(start=True):
    """Puts 2026.0.81 in place with the package manager, and starts it."""
    path = C.fetch_release(C.EARLIER); L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); rc, out = C.pm(path)
    ok = L.check(f"the lab put {C.EARLIER} in place", C.installed(C.EARLIER), f"{C.state()!r}\n{out[-500:]}")
    if ok and start:
        if L.config() is None: L.seed_config()
        L.start_voco(); L.ready(90); time.sleep(5)
    return ok
def running(): return L.me("p=$(pgrep -x voco | head -1); [ -n \"$p\" ] && echo $p $(readlink /proc/$p/exe) started $(ps -o lstart= -p $p)")[1].strip()


def upgrade_running():
    if not to_earlier(): return
    before = running(); since = L.now()
    r = C.installer(f"upgrade from {C.EARLIER} while VOCO runs", timeout=700)
    after = running()
    L.check("upgrade while VOCO runs: exit status 0", r.status == 0, f"status={r.status} after {r.seconds}s\n{r.tail(900)}")
    L.check(f"upgrade while VOCO runs: {C.RELEASED} is installed and the package manager in order", C.installed() and C.health("upgrade while VOCO runs"), C.state()); C.stray("upgrade while VOCO runs")
    old = "(deleted)" in after or after.split(" ")[:1] == before.split(" ")[:1]
    L.note("upgrade while VOCO runs: the VOCO process before and after", f"before: {before}\nafter:  {after}\ninstaller's last words: {r.tail(420)!r}")
    L.check("upgrade while VOCO runs: the new release runs afterwards, or the installer says to restart VOCO", (not old) or r.has(r"The previous VOCO still runs\. Quit it in its menu or with pkill -x voco, then open VOCO again"),
            f"the process from before the upgrade still runs ({after}); the installer ended with: {r.tail(420)!r}")
    L.check("upgrade while VOCO runs: the last words don't send a person who is set up back through setup", not r.has(r"choose your English"), r.tail(300))
    L.q.shot("upgrade-running-after"); L.log("VOCO shows\n" + L.names())
    L.check("upgrade while VOCO runs: nothing crashed", not L.crashes(since), "\n".join(L.crashes(since))[-600:])
    L.canary("with the VOCO that ran through the upgrade")
    # The person does what a restart needs: Quit VOCO, and VOCO opened again from its launcher.
    L.quit_voco(); time.sleep(1); L.launch(seconds=40); L.ready(90); time.sleep(6); new = running()
    L.check("upgrade while VOCO runs: once VOCO is quit and opened again the new release runs", bool(new) and "(deleted)" not in new and C.installed(), new)
    L.canary("with the new release, VOCO quit and opened again, no new sign-in")
    L.me("voco --version; voco --check-panel 2>&1 | tail -2", quiet=False)


def upgrade_elsewhere():
    """The same over SSH and as root, where the installer can't see the desktop: it must still name the VOCO that runs on."""
    for how, name in (("ssh", "over SSH"), ("root", "as root")):
        if not to_earlier(): return
        before = running(); r = C.installer(f"upgrade {name} while VOCO runs", timeout=700, how=how, quiet=True); after = running()
        L.check(f"upgrade {name} while VOCO runs: exit status 0 and the release installed", r.status == 0 and C.installed(), f"status={r.status} {C.state()!r}\n{r.tail(600)}")
        L.check(f"upgrade {name} while VOCO runs: it says that the previous VOCO still runs and what to do at the desktop", "(deleted)" not in after or r.has(r"The previous VOCO still runs\. At your desktop, choose Quit VOCO"), f"before {before}, after {after}\n{r.tail(420)}")


def upgrade_dictating():
    if not to_earlier(): return
    since = L.now(); L.open_terminal(); start = L.terminal_text(); L.toggle(); time.sleep(1.2); live = L.recording()
    if not L.check("upgrade while VOCO dictates: the lab's dictation is on when the installer starts", live, f"{running()} {C.companion()}\n{L.voco_log(12) if not live else ''}"): L.close_terminal(); return
    talk = L.play(L.clip(L.LONG[0]))
    r = C.installer(f"upgrade from {C.EARLIER} while VOCO dictates", timeout=700)
    talk.wait(); time.sleep(1); still = L.recording(); L.toggle(); time.sleep(6); got = L.terminal_text()[len(start):]; L.close_terminal()
    L.check("upgrade while VOCO dictates: exit status 0 and the release installed", r.status == 0 and C.installed(), f"status={r.status} {C.state()!r}\n{r.tail(600)}")
    L.note("upgrade while VOCO dictates: the dictation", f"recording before={live} still recording after the installer={still} text that arrived={got[:200]!r} process={running()}")
    L.check("upgrade while VOCO dictates: nothing crashed", not L.crashes(since), "\n".join(L.crashes(since))[-600:])
    time.sleep(3); L.check("upgrade while VOCO dictates: the microphone is closed afterwards", not L.recording(), L.me("pactl list source-outputs | grep -E 'application.name|media.name'")[1])
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); L.start_voco(); L.ready(90); time.sleep(5)
    L.canary("after the upgrade and a fresh start")


def hangup_mid_upgrade():
    if not to_earlier(start=False): return
    r = C.installer("the terminal is closed while the upgrade unpacks", timeout=600, acts=[{"re": UNPACKING, "delay": 2.5, "do": "hangup"}])
    time.sleep(6); now = C.state()
    L.check("terminal closed mid-upgrade: the close landed in the installation", any(e[1] == "hangup" for e in r.events), f"events={r.events}\n{r.tail(400)}")
    L.check("terminal closed mid-upgrade: none of the download stays in /tmp", not C.downloads(), C.downloads() or "none")
    left = L.sh("pgrep -a -x 'apt-get|dpkg|dnf|dnf5|rpm|sudo|bash|python3' | grep -vE 'drive.py|hold.py|sshd' | head -8; ls /var/lib/dpkg/updates 2>/dev/null; dpkg --audit 2>&1 | head -6; ls -d /tmp/tmp.*/ /tmp/voco-install.* 2>/dev/null | head")[1]
    L.note("terminal closed mid-upgrade: status, VOCO's state, what is left", f"status={r.status} after {r.seconds}s VOCO: {now!r} leftover={r.leftover}\n{left}")
    for i in range(40):   # a package manager that carries on without its terminal is given time to end
        if L.sh("pgrep -x 'apt-get|dpkg|dnf|dnf5|rpm'")[0] != 0: break
        time.sleep(5)
    L.note("terminal closed mid-upgrade: once nothing runs any more", f"VOCO: {C.state()!r} {L.sh('dpkg --audit 2>&1 | head -4')[1] if C.APT else ''}")
    r = C.installer("the installer again after the terminal was closed mid-upgrade", timeout=700)
    ok = L.check("after a terminal closed mid-upgrade, running the installer again finishes the job", r.status == 0 and C.installed(), f"status={r.status} VOCO: {C.state()!r}\n{r.tail(1100)}\n{kept_log(r)}")
    if not ok:
        L.check("after a terminal closed mid-upgrade: the installer names the command that repairs it", r.has(r"dpkg --configure -a|dnf (history|distro-sync|remove|reinstall)|rpm --rebuilddb"), r.tail(900))
        L.sh("dpkg --configure -a 2>&1 | tail -5" if C.APT else "dnf remove -y --duplicates 2>&1 | tail -5; rpm -q voco", quiet=False, timeout=600)
        r = C.installer("the installer a third time, after the repair the package manager asks for", timeout=700)
        L.check("after the repair the installer finishes", r.status == 0 and C.installed(), f"status={r.status} VOCO: {C.state()!r}\n{r.tail(700)}")
    C.health("after a terminal closed mid-upgrade")
    if not C.installed(): C.remove(); C.pm(C.fetch_release(C.RELEASED))


def script_fails_once():
    """APT unpacks VOCO, and the package's own setup fails (here because dpkg-statoverride, which it asks, does). Once that
    is over, running the installer again must finish the job: VOCO is then unpacked but not configured."""
    if not C.APT: return
    tool = "/usr/bin/dpkg-statoverride"
    for name, earlier in (("a new installation", False), ("an upgrade", True)):
        L.quit_voco()
        if earlier and not to_earlier(start=False): return
        if not earlier and C.state(): C.remove()
        L.sh(f"cp -p {tool} /root/statoverride.real; printf '#!/bin/sh\\necho lab: broken for now >&2\\nexit 2\\n' > /root/statoverride.bad; chmod 755 /root/statoverride.bad; cp -p /root/statoverride.bad {tool}")
        r = C.installer(f"{name}, and the package's own script fails", timeout=600, quiet=True); broken = C.state(); L.sh(f"cp -p /root/statoverride.real {tool}; rm -f /root/statoverride.*")
        L.check(f"{name}, the package's script fails: the lab's fault took, and the installer ends with status 1 and the reason", r.status == 1 and broken[:2] != "ii", f"status={r.status} VOCO {broken!r}\n{r.tail(900)}")
        r = C.installer(f"{name}: the installer again once the script works", timeout=600, quiet=True)
        L.check(f"{name}, the package's script failed once: running the installer again finishes the job", r.status == 0 and C.installed() and C.health(f"{name}, a script that failed once"), f"status={r.status} VOCO {C.state()!r}, it was {broken!r}\n{r.tail(900)}")
        if not C.installed(): L.sh("dpkg --configure -a 2>&1 | tail -3", quiet=False, timeout=300)


def program_gone():
    if not C.installed(): C.pm(C.fetch_release(C.RELEASED))
    L.quit_voco(); L.sh("mv /usr/bin/voco /root/voco.aside")
    r = C.installer("the same release when /usr/bin/voco is gone", timeout=700)
    back = L.sh("test -x /usr/bin/voco")[0] == 0
    L.note("the same release over an install whose program is gone", f"status={r.status} /usr/bin/voco back: {back}\n{r.tail(800)}")
    L.check("an install whose program is gone: the installer repairs it, or stops with status 1 and says how to repair it",
            (r.status == 0 and back) or (r.status == 1 and r.has(r"(?i)reinstall|remove VOCO|apt(-get)? install --reinstall|dnf reinstall")), f"status={r.status}, /usr/bin/voco back: {back}\n{r.tail(600)}")
    if not back: L.sh("mv /root/voco.aside /usr/bin/voco")
    L.sh("rm -f /root/voco.aside"); L.sh("dpkg --verify voco 2>&1 | head -5" if C.APT else "rpm -V voco 2>&1 | head -5", quiet=False, timeout=300)


def earlier_installer():
    if not C.installed(): C.pm(C.fetch_release(C.RELEASED))
    old = "/home/tester/voco-install-earlier"
    L.sh(f"sed '1,60s/^VERSION=\"{C.RELEASED}\"/VERSION=\"{C.EARLIER}\"/' {C.INSTALLER} > {old}; chown tester: {old}; grep -n '^VERSION=' {old}", quiet=False)
    r = C.drive(f"the installer of {C.EARLIER} over {C.RELEASED}", ["bash", old], timeout=700, answers=[C.password()])
    now = C.state()
    L.note(f"the installer of {C.EARLIER} over {C.RELEASED}", f"status={r.status} VOCO: {now!r}\n{r.tail(1000)}")
    L.check("an earlier release's installer over a newer VOCO: it goes back, as the page says", r.status == 0 and C.installed(C.EARLIER), f"status={r.status} VOCO: {now!r}\n{r.tail(700)}")
    if C.APT:
        warned, loaded = r.text.find(f"This installer replaces VOCO {C.RELEASED} with the earlier {C.EARLIER}"), r.text.find("received")
        L.check("an earlier release's installer over a newer VOCO: it says so before the download", 0 <= warned < loaded, f"said at {warned}, the download begins at {loaded}\n{r.text[:900]}")
    L.check("an earlier release's installer over a newer VOCO: some VOCO is installed afterwards and the package manager in order", now.startswith("ii ") and C.health("the earlier installer"), now)
    if not C.installed(): L.quit_voco(); C.pm(C.fetch_release(C.RELEASED))
    L.check(f"the lab put {C.RELEASED} back", C.installed(), C.state())
    if not L.voco_pid(): L.start_voco(); L.ready(90)


def run(P):
    C.setup(); C.mend()
    for name, f in (("upgrade while running", upgrade_running), ("upgrade over SSH and as root", upgrade_elsewhere), ("upgrade while dictating", upgrade_dictating), ("terminal closed mid-upgrade", hangup_mid_upgrade),
                    ("a script that fails once", script_fails_once), ("program gone", program_gone), ("earlier installer", earlier_installer)):
        if P.get("only") and name not in P["only"]: continue
        if name in P.get("skip", []): continue
        C.step(name, f)
