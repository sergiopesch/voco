"""Install update as a person uses it: 2026.0.81 installed and running, Settings, Updates, Install update, the system's
password dialog, and VOCO back on 2026.0.82. On the way: the dialog dismissed, a wrong password before the right one,
GitHub cut off in the middle of the download and Try again, and VOCO killed while the package is being installed.
On Fedora the earlier release's helper is replaced by this branch's, whose DNF fault is fixed. Needs "package": "branch"."""
import re, time
import vmlib as L
from scenarios import packaging_common as C

V, OLD = C.RELEASED, C.EARLIER
BRANCH = "/root/voco.deb" if C.APT else "/root/voco.rpm"
FOLDER = "~/.local/state/voco/update"
STAGES = ((r"Downloading VOCO", "downloading"), (r"Checking the release", "verifying"), (r"Enter your password to install", "authorizing"), (r"Installing VOCO", "installing"),
          (r"is installed\. VOCO restarts", "installed"), (r"Restarting into", "restarting"), (r"Update cancelled", "cancelled"), (r"The update didn.?t install", "failed"))
DIALOG = r"Authentication Required|Authenticate|Authentication is (needed|required)"


def earlier(branch_helper, sign_in=False):
    """2026.0.81 installed, set up and open, as it was before the update came out. Returns VOCO's process id."""
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true")
    path = C.fetch_release(OLD); rc, out = C.pm(path)
    if not L.check(f"the lab put {OLD} in place", C.installed(OLD), f"{C.state()!r} {out[-400:]}"): return None
    if branch_helper:
        take = f"dpkg-deb --fsys-tarfile {BRANCH} | tar -x ./usr/libexec/voco-update-helper" if C.APT else f"rpm2cpio {BRANCH} | cpio -idm --quiet ./usr/libexec/voco-update-helper"
        L.sh(f"mkdir -p /root/tree && cd /root/tree && {take} && install -m 755 usr/libexec/voco-update-helper /usr/libexec/voco-update-helper && restorecon /usr/libexec/voco-update-helper 2>/dev/null; sha256sum /usr/libexec/voco-update-helper | cut -c1-80", quiet=False, timeout=600)
    C.admin(True); L.sh("rm -rf /var/cache/voco-update"); L.me(f"rm -rf {FOLDER}; rm -f ~/.local/state/voco/update-check.json ~/.config/voco/update-check.json 2>/dev/null; ls ~/.local/state/voco ~/.config/voco 2>/dev/null | tr '\\n' ' '", quiet=False)
    if L.config() is None: L.seed_config()
    if sign_in: L.restart(); L.log("signed in with the earlier release and its panel:", C.companion())
    pid = L.launch(seconds=40); L.ready(90); time.sleep(6)
    return pid


def look():
    """What the screen says: the update window's stage (or 'offer', 'dialog', ''), and the words read off the screen."""
    words = L.screen_words()
    if re.search(DIALOG, words): return "dialog", words
    for pattern, name in STAGES:
        if re.search(pattern, words): return name, words
    return ("offer" if re.search(r"Install update", words) else ""), words


def open_updates():
    """Settings, then Updates. Returns whether Install update is offered."""
    for attempt in range(2):
        if L.press("Settings", 15): break
        L.launch(seconds=20); time.sleep(4)
    time.sleep(3); ok = L.press("Updates", 20); time.sleep(4)
    for i in range(14):
        names = L.names()
        if "Install update" in names: break
        if i in (3, 8) and "Check for updates" in names: L.press("Check for updates", 5)
        time.sleep(3)
    L.q.shot("update-offer"); stage, words = look(); L.log("the Updates page shows (controls)\n" + names[-900:] + "\n(words) " + words[-700:])
    return L.check(f"VOCO {OLD} offers Install update for {V}", ok and "Install update" in names, words[-500:])


def follow(tag, seconds, on_dialog=None, until=None, on_stage=None):
    """Watches the update until `until(stage, words)` holds. Returns [(seconds, stage)], and the last words read."""
    seen, t0, words, shown = [], time.monotonic(), "", 0
    while time.monotonic() - t0 < seconds:
        stage, words = look(); now = round(time.monotonic() - t0, 1)
        if stage and (not seen or seen[-1][1] != stage):
            seen.append((now, stage)); L.log(f"{tag}: {stage} at {now}s"); L.q.shot(f"{tag}-{len(seen)}-{stage}")
            if on_stage: on_stage(stage)
        if stage == "dialog" and on_dialog and now - shown > 6: shown = now; time.sleep(1.5); on_dialog(); time.sleep(2)
        if until and until(stage, words): break
        time.sleep(1.2)
    return seen, words


def after_update(tag, before):
    """What must hold once an update went through."""
    ok = L.wait("the new release", lambda: C.installed(V), 240, 3)
    L.check(f"{tag}: {V} is installed and the package manager in order", bool(ok) and C.health(tag), C.state())
    def fresh():
        p = L.voco_pid(); return p and p != before and "deleted" not in L.me(f"readlink /proc/{p}/exe")[1] and p
    pid = L.wait("VOCO to restart", fresh, 60, 2); time.sleep(8)
    L.check(f"{tag}: VOCO restarted on the new release by itself", bool(pid), f"before {before}, now: {L.me('pgrep -a -x voco; for p in $(pgrep -x voco); do readlink /proc/$p/exe; done')[1]}")
    L.q.shot(f"{tag}-after"); left = L.me(f"ls -A {FOLDER} 2>/dev/null | head -5")[1] + L.sh("ls -A /var/cache/voco-update 2>/dev/null | head -3")[1]
    L.check(f"{tag}: nothing of the download is left behind", not left.strip(), left)
    L.ready(60); time.sleep(4); L.canary(tag)


def dismiss_wrong_right(branch_helper):
    before = earlier(branch_helper, sign_in=True)
    if not before or not open_updates(): return
    L.press("Install update", 10)
    seen, words = follow("dismiss", 420, on_dialog=lambda: L.q.chord("esc"), until=lambda s, w: s in ("failed", "cancelled"))
    L.check("the password dialog appears, and dismissing it ends the update with the reason", any(s == "dialog" for _, s in seen) and bool(re.search(r"dismissed", words)), f"{seen}\n{words[-500:]}")
    L.note("dismissed: seconds from Install update to each stage", str(seen))
    L.check("dismissed: nothing was installed, and the download was deleted", C.installed(OLD) and not L.me(f"ls -A {FOLDER} 2>/dev/null")[1].strip(), f"{C.state()!r} {L.me(f'ls -la {FOLDER} 2>&1')[1][-300:]}")
    L.check("dismissed: VOCO offers Try again", "Try again" in L.names(), L.names()[-400:])
    # Try again: a wrong password first, as a slip of the fingers, then the right one.
    L.press("Try again", 10); typed = []
    def answer():
        typed.append("wrong" if not typed else "right"); L.q.type(("not-it" if len(typed) == 1 else C.PASSWORD) + "\n")
        if len(typed) == 1: time.sleep(4); L.q.shot("update-wrong-password")
    seen, words = follow("update", 600, on_dialog=answer, until=lambda s, w: s in ("failed", "cancelled", "restarting") or (len(typed) >= 2 and C.installed(V)))
    L.note("wrong password, then the right one: stages and seconds", f"{seen} typed={typed}")
    L.check("a wrong password, then the right one: the update goes through", C.installed(V) or bool(L.wait("install", lambda: C.installed(V), 200, 3)), f"{seen}\n{words[-600:]}")
    after_update("updated in the app", before)
    C.denials("after Install update")


def cut_and_kill(branch_helper):
    before = earlier(branch_helper)
    if not before or not open_updates(): return
    since = L.now(); L.press("Install update", 10)
    def cut(stage):
        if stage == "downloading": time.sleep(5); C.net(out="tcp dport 443 reject with tcp reset;")
    seen, words = follow("cut", 300, on_stage=cut, until=lambda s, w: s in ("failed", "cancelled"))
    C.net_clear()
    L.check("GitHub cut off mid-download: the update ends and says what happened and what to do", any(s == "failed" for _, s in seen) and bool(re.search(r"(?i)connection|network|download|try again", words)), f"{seen}\n{words[-600:]}")
    L.check("GitHub cut off mid-download: nothing installed, the partial download deleted", C.installed(OLD) and not L.me(f"ls -A {FOLDER} 2>/dev/null")[1].strip(), L.me(f"ls -la {FOLDER} 2>&1")[1][-300:])
    L.q.shot("update-cut")
    # Try again, and this time VOCO is killed while the package manager is at work.
    L.press("Try again", 10); done = []
    def kill(stage):
        if stage != "installing" or done: return
        done.append(1); busy = L.sh("for i in $(seq 240); do pgrep -x 'dpkg|dnf|dnf5' && break; sleep .25; done; sleep 1.2", timeout=90)[1]
        L.me("pkill -9 -x voco"); L.log("VOCO was killed while the update installs, the package manager at work:", busy or "no", C.state())
    seen, words = follow("kill", 600, on_dialog=lambda: L.q.type(C.PASSWORD + "\n"), on_stage=kill, until=lambda s, w: bool(done) or s in ("failed", "cancelled", "restarting"))
    if not done: L.note("VOCO killed mid-install: the kill never happened", f"{seen}\n{words[-400:]}")
    for i in range(90):
        if L.sh("pgrep -x 'apt-get|dpkg|dnf|dnf5|rpm' >/dev/null || pgrep -f voco-update-helper >/dev/null")[0] != 0: break
        time.sleep(2)
    now = C.state(); audit = L.sh("dpkg --audit 2>&1 | head -6; ls /var/lib/dpkg/updates 2>/dev/null | head -3" if C.APT else "rpm -q voco 2>&1", timeout=300)[1]
    L.check("VOCO killed while the update installs: a VOCO is left installed, old or new, and the package manager in order", (C.installed(V) or C.installed(OLD)) and C.health("VOCO killed mid-install"), f"VOCO: {now!r}\n{audit[-500:]}")
    L.note("VOCO killed while the update installs: what is left", f"VOCO {now!r}; staging: {L.sh('du -sm /var/cache/voco-update 2>/dev/null')[1]!r}; the person's update folder: {L.me(f'du -sm {FOLDER} 2>/dev/null')[1]!r}; running: {L.me('pgrep -a -x voco')[1]!r}")
    if not (C.installed(V) or C.installed(OLD)) or not C.health("mend"):
        L.sh("dpkg --configure -a 2>&1 | tail -3; apt-get install -f -y 2>&1 | tail -3" if C.APT else "dnf remove -y --duplicates 2>&1 | tail -3", quiet=False, timeout=900)
    pid = L.launch(seconds=40); L.ready(90); time.sleep(6); L.q.shot("update-after-kill")
    L.check("after that VOCO opens again", bool(pid), L.voco_log(15) if not pid else L.me("voco --version")[1])
    L.note("after that: what the next VOCO leaves of the interrupted update", f"folder: {L.me(f'ls -A {FOLDER} 2>/dev/null | head -4')[1]!r} staging: {L.sh('ls -A /var/cache/voco-update 2>/dev/null | head -3')[1]!r}")
    L.check("nothing crashed on the way (the kill itself aside)", not [c for c in L.crashes(since) if "SIGKILL" not in c], "\n".join(L.crashes(since))[-500:])


def run(P):
    C.setup(); C.mend()
    branch_helper = P.get("helper", "branch" if not C.APT else "own") == "branch"
    for name, f in (("dismiss, wrong, right", dismiss_wrong_right), ("cut and kill", cut_and_kill)):
        if P.get("only") and name not in P["only"]: continue
        if name in P.get("skip", []): continue
        C.step(name, f, branch_helper)
    L.sh("rm -rf /var/cache/voco-update"); L.me(f"rm -rf {FOLDER}")
    if not C.installed(V) or P.get("restore", True):
        L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); C.pm(BRANCH)
    if not L.voco_pid(): L.start_voco(); L.ready(90); time.sleep(5)
