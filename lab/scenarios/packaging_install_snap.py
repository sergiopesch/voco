"""The guided installer on a computer that has VOCO's snap from the Snap Store, set up, running and used. Only one VOCO can
run, so the installer must stop before it downloads anything, name the command that removes the snap, and leave the snap as
it is. Then the person does what it says, with the snap's VOCO still open, and runs the installer again: snapd doesn't end the
program of a snap it removes, so round 3 ended with two VOCOs. Now one may be left, or the installer must say that the snap's
still runs. Where two do run, what that means: who gets the shortcut, how many microphones open, what is typed. Then
VOCO quit and the package's alone. Ubuntu only."""
import json, re, time
import vmlib as L
from scenarios import packaging_common as C

AFTER = False


def procs(): return L.me("for p in $(pgrep -x voco); do echo $p $(readlink /proc/$p/exe) $(grep -aoE 'snap\\.voco\\.[a-z]+' /proc/$p/cgroup | head -1); done")[1].strip()
OURS = " /usr/bin/voco"     # the package's own program; the snap's is /snap/voco/<revision>/usr/bin/voco, and /bin/voco once the snap is gone
SNAPPED = "~/snap/voco/current/.config/voco"


def snap_set_up():
    """The snap as a person has it who uses it: setup finished, the microphone allowed, open, and it dictates."""
    L.sh("snap connect voco:audio-record 2>&1; snap connections voco 2>&1 | grep -E 'audio|x11|wayland' ", quiet=False)
    L.me(f"snap run voco --version; mkdir -p {SNAPPED} && chmod 700 {SNAPPED} && cat > {SNAPPED}/config.json && chmod 600 {SNAPPED}/config.json", stdin=json.dumps(L.SEED))
    L.me("systemctl --user reset-failed lab-voco-snap 2>/dev/null; systemd-run --user --collect -q --unit=lab-voco-snap -p KillMode=process -- snap run voco")
    L.wait("the snap's VOCO", L.voco_pid, 40); L.wait("its speech worker", L.worker_ready, 60); time.sleep(8)
    if L.open_terminal(): got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.close_terminal(); L.note("VOCO's snap, set up: it dictates before anything else", f"microphone={live} typed {got!r} for {ref!r}")


def both_open(now):
    """Two VOCOs: what a press of the shortcut does. Notes, since the fault is that they both run."""
    if not L.open_terminal(): return
    had = L.terminal_text(); L.toggle(); time.sleep(1.5); mics = L.streams(); who = L.me("pactl list source-outputs | grep -E 'application.process.id|application.process.binary|media.name' | tr -s '\\t\\n' ' '")[1]
    L.say(L.SHORT); time.sleep(.7); L.toggle(); time.sleep(5); got = L.terminal_text()[len(had):]; still = L.streams(); L.q.shot("snap-two-vocos")
    L.note("the removed snap's VOCO and the package's both open: one press of the shortcut, a sentence, one more press", f"{now}\nmicrophones open {mics} ({who[:300]}), after the Stop {still}; typed {got!r} for {L.reference(L.SHORT)!r}"); L.close_terminal()


def run(P):
    if L.FAMILY != "ubuntu": return L.note("the installer over the snap", "not run: the snap is tried on Ubuntu")
    C.setup(); C.mend()
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true")
    if C.state(): C.remove(purge=True)
    rc, out = L.sh("snap install voco 2>&1 | tail -3; snap list voco 2>&1 | tail -1", timeout=1200, quiet=False)
    if not L.check("the Snap Store's VOCO installs", rc == 0 and "voco" in out and "error" not in out.lower(), out[-400:]): return
    snap_set_up(); before = procs(); L.note("before the installer: the VOCO that runs is the snap's", before); L.q.shot("snap-before")
    version = L.sh("snap list voco 2>/dev/null | tail -1")[1]
    for name, k in (("with VOCO's snap installed and running", {}), ("with VOCO's snap installed, over SSH", {"how": "ssh"})):
        r = C.installer(name, timeout=800, **k)
        L.check(f"{name}: the installer stops with status 1 before the download", r.status == 1 and C.state() == "" and not r.has("received") and (r.seconds or 99) < 20, f"status={r.status} after {r.seconds}s dpkg: {C.state()!r}\n{r.tail(900)}")
        L.check(f"{name}: it says that VOCO is installed as a snap, and how to install this one instead", r.has(r"VOCO is installed as a snap, and only one VOCO can run") and r.has(r"sudo snap remove voco"), r.tail(700)); C.stray(name)
    after = procs(); L.q.shot("snap-after")
    L.check("with the snap installed: the snap and the VOCO that runs are left as they were", after == before and L.sh("snap list voco 2>/dev/null | tail -1")[1] == version, f"before: {before}\nafter: {after}")
    # What the message says to do, with the snap's VOCO still open: word for word, and no more.
    words = " ".join(r.text.split()); L.note("does the installer say to quit VOCO before the snap is removed", "yes" if re.search(r"(?i)quit VOCO", words) else f"no: {r.tail(420)}")
    rc, out = L.sh("snap remove voco 2>&1 | tail -2", timeout=600, quiet=False); time.sleep(3); over = procs()
    L.check("the snap is removed", rc == 0 and L.sh("snap list voco 2>&1")[0] != 0, out[-300:]); L.note("the snap is removed: its VOCO, which was open", f"runs on, as snapd leaves it: {over}" if over else "has ended"); L.q.shot("snap-removed-alone")
    if over: L.log("the removed snap's VOCO shows\n" + L.screen_words()[:600])
    r = C.installer("once the snap is removed", timeout=800); L.wait("VOCO", lambda: OURS in procs(), 25); time.sleep(6); now = procs(); L.q.shot("snap-removed"); n = len(now.splitlines())
    L.check("once the snap is removed: the installer installs VOCO", r.status == 0 and C.installed() and C.health("once the snap is removed"), f"status={r.status} {C.state()!r}\n{r.tail(700)}")
    L.check("once the snap is removed, its VOCO still open: two VOCOs don't end up running", n <= 1, f"{n}:\n{now}\nthe installer's last words: {r.tail(500)}")
    if over and n <= 1 and OURS not in now: L.check("once the snap is removed: the installer says that the snap's VOCO still runs, and what to do", r.has(r"(?i)still runs") and r.has(r"(?i)quit|pkill -x voco"), r.tail(700))
    elif n <= 1: L.check("once the snap is removed: it opens the VOCO it installed", OURS in now, now)
    if n > 1: both_open(now)
    L.me("pkill -x voco"); gone = L.wait("every VOCO to end", lambda: not procs(), 20); L.check("pkill -x voco, which the installer names, ends the removed snap's VOCO too", bool(gone), procs())
    L.launch(seconds=40); time.sleep(6); now = procs(); L.check("VOCO quit and opened again: the package's runs, alone", len(now.splitlines()) == 1 and OURS in now, now)
    left = L.me("ls -d ~/snap/voco ~/.config/autostart/* /var/lib/snapd/desktop/applications/voco* 2>&1 | tr '\\n' ' '")[1]; L.note("once the snap is removed: what the person's folders still hold of it", left)
    L.me("pkill -x voco; sleep 2; pkill -9 -x voco; true"); L.seed_config(); L.start_voco(); L.ready(90); time.sleep(6)
    L.check("once the snap is removed: VOCO starts and dictates", L.canary("the package after the snap"), procs())
