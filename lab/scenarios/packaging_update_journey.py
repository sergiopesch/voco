"""Install update as a person uses it: Settings, Updates, Install update, the system's own password dialog, and VOCO back
on the new release. Twice over: with 2026.0.81 as it was published, and with this branch's program passed off as 2026.0.81
(its files laid over that package, its version number changed in the program), so that the update to the published
2026.0.82 goes through the code people will have next. Which release is out VOCO hears from packaging_update_check's stand-in. On the way: the dialog dismissed, a wrong password, GitHub
unreachable and cut off, Cancel, a dictation that runs on meanwhile, Quit during the download and at the dialog, VOCO
killed during the installation, and an account that isn't an administrator's. What the page shows is read through
AT-SPI, whether the dialog is up from the process list. Needs "package": "branch"."""
import json, re, time
import vmlib as L
from scenarios import packaging_common as C
from scenarios import packaging_update_check as G
from scenarios import settings_common as S

V, OLD = C.RELEASED, C.EARLIER
BRANCH = "/root/voco.deb" if C.APT else "/root/voco.rpm"
FOLDER = "~/.local/state/voco/update"
STAGES = (("failed", r"The update didn.t install"), ("cancelled", r"Update cancelled"), ("restarting", r"Restarting into"), ("installed", r"is installed\. VOCO restarts"), ("installing", r"Installing VOCO"),
          ("authorizing", r"Enter your password to install"), ("waiting", r"is ready\. VOCO installs it when dictation ends"), ("verifying", r"Checking the release"), ("downloading", r"Downloading VOCO"))
# Passes the program off as the earlier release. The number stands in it as text, and also within its code, in two parts (mov reg, "2026.0.8";
# mov byte [reg+8], "2"): round 3 changed only the text, so the page went on saying 2026.0.82 and rightly offered nothing.
PATCH = f"""
import os, re
p = "/usr/bin/voco"; b = bytearray(open(p, "rb").read()); old, new = b"{V}", b"{OLD}"
whole = [m.start() for m in re.finditer(re.escape(old), bytes(b))]
for at in whole: b[at:at + 9] = new
parts = [m.start() for m in re.finditer(re.escape(old[:8]) + rb"(?![12])", bytes(b), re.S)]; done = 0
for at in parts:
    m = re.search(rb"\\xc6[\\x40-\\x47]\\x08" + old[8:], bytes(b[at + 8:at + 40]), re.S)
    if m: b[at + 8 + m.end() - 1] = new[8]; done += 1
open(p + ".lab", "wb").write(b); os.chmod(p + ".lab", 0o755); os.rename(p + ".lab", p)
print("changed", len(whole), "strings and", done, "of", len(parts), "numbers in the code")
"""
# How VOCO hears that 2026.0.82 is out: from the stand-in for GitHub's list, or, where that fails, from the answer it kept (written by the lab, for this
# version number). The package itself always comes from GitHub.
HEARS = {"stand-in": False, "as": OLD}


# ── The computer before an update ───────────────────────────────────────
def offer():
    """Lets VOCO hear at its next start that 2026.0.82 is out."""
    if HEARS["stand-in"]: L.me(f"rm -f {G.CACHE}"); G.answer(versions=[V, OLD]); return
    when = L.me("date -u +%Y-%m-%dT%H:%M:%S.000Z")[1].strip()
    release = {"version": V, "name": f"VOCO {V}", "url": f"https://github.com/sergiopesch/voco/releases/tag/voco.{V}", "publishedAt": None, "prerelease": False}
    kept = {"channel": "stable", "state": {"status": "available", "currentVersion": HEARS["as"], "latestRelease": release, "lastCheckedAt": when, "error": None}}
    L.me(f"umask 077; cat > {G.CACHE}", stdin=json.dumps(kept))
def end_voco(): L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f '[s]tream_worker.py'; true"); time.sleep(1)
def earlier(program, sign_in=False):
    """2026.0.81 installed, set up and open. program: 'published', or 'branch' for this branch's files under that version's name."""
    end_voco(); path = C.fetch_release(OLD); rc, out = C.pm(path)
    if not L.check(f"the lab put {OLD} in place", C.installed(OLD), f"{C.state()!r} {out[-400:]}"): return None
    take = lambda what, into: f"mkdir -p {into}; " + (f"dpkg-deb --fsys-tarfile {BRANCH} | tar -x -C {into} --no-overwrite-dir {what and './' + what}" if C.APT else f"cd {into} && rpm2cpio {BRANCH} | cpio -idmu --quiet {what and './' + what}")
    if program == "branch":
        rc, out = L.sh(take("", "/") + " && python3 - && for f in /usr/bin/voco /usr/libexec/voco-update-helper /usr/lib/voco; do restorecon -R $f 2>/dev/null; done; /usr/bin/voco --version", timeout=600, stdin=PATCH)
        if not L.check(f"the lab made this branch's program a {OLD}", f"VOCO {OLD}" in out and C.installed(OLD), out[-400:]): return None
        L.log("the version number in the program:", re.findall(r"changed .*", out))
    elif not C.APT:   # 2026.0.81's own helper can't use DNF 5 at all, which is fixed and released: this branch's stands in
        L.sh(take("usr/libexec/voco-update-helper", "/root/tree") + " && install -m 755 usr/libexec/voco-update-helper /usr/libexec/voco-update-helper && restorecon /usr/libexec/voco-update-helper", quiet=False, timeout=600)
    C.admin(True); L.sh("rm -rf /var/cache/voco-update"); L.me(f"rm -rf {FOLDER}")
    if L.config() is None: L.seed_config()
    offer()
    if sign_in: L.restart(); L.log("signed in with the earlier release and its panel:", C.companion()); end_voco()
    L.start_voco(); pid = L.ready(90); time.sleep(5)
    return pid


# ── What the person sees and does ───────────────────────────────────────
COUNTED = r"(?<![\d.])[1-9]\d*(\.\d)? MB of 6\d\d MB"      # "34.5 MB of 672 MB"
def dialog(): return L.sh("pgrep -x pkexec >/dev/null && ! pgrep -f '^/usr/libexec/voco-update-helper' >/dev/null")[0] == 0
def busy(): return L.sh("pgrep -x 'apt-get|dpkg|dnf|dnf5|rpm' >/dev/null || pgrep -f '^/usr/libexec/voco-update-helper' >/dev/null")[0] == 0
def folder(): return L.me(f"du -sm {FOLDER} 2>/dev/null | cut -f1; ls -A {FOLDER} 2>/dev/null | head -5")[1].split()
def empty(): return len(folder()) < 2
def megabytes(): f = folder(); return int(f[0]) if f and f[0].isdigit() else 0
def page():
    """(the update window's stage, everything VOCO's window says)."""
    said = " ␟ ".join(dict.fromkeys(t for r in S.rows() for t in (r["name"], r["text"]) if t))
    return next((name for name, pattern in STAGES if re.search(pattern, said)), ""), said
def offered(label):
    """Opens Settings, Updates as a person does. Returns whether Install update is there."""
    ok = S.open_settings("Updates") and bool(S.shows("Install update", 25)); L.q.shot(f"{label}-offer"); said = page()[1]
    if not ok and re.search(G.CURRENT, said):   # the lab's patch missed the number the page reads: the kept answer is then written for that number
        L.note(f"{label}: the lab's patch left the page's version number at {V}", f"so VOCO is told by the answer it keeps\n{said[-300:]}"); HEARS.update({"stand-in": False, "as": V})
        end_voco(); offer(); L.start_voco(); L.ready(90); time.sleep(5); ok = S.open_settings("Updates") and bool(S.shows("Install update", 25)); said = page()[1]
    return L.check(f"{label}: VOCO {OLD} offers Install update for {V}", ok and V in said, said[-700:])
def start(label, button="Install update"): ok = S.press(button, "push button"); ok or L.q.shot(f"{label}-no-button"); time.sleep(1); return ok


def follow(label, seconds, until, on_dialog=None, on_stage=None):
    """Watches the update until `until(stage, dialog is up, words)` holds. Returns ([(seconds, stage)], the last words)."""
    seen, t0, said, answered, last = [], time.monotonic(), "", 0, -99
    while time.monotonic() - t0 < seconds:
        up = dialog(); stage, words = page(); said = words or said; now = round(time.monotonic() - t0, 1); what = "dialog" if up else stage
        if what and (not seen or seen[-1][1] != what):
            seen.append((now, what)); L.log(f"{label}: {what} at {now}s: {words[-260:]}"); L.q.shot(f"{label}-{len(seen)}-{what}")
            if on_stage: on_stage(what)
        if up and on_dialog and now - last > 9: answered += 1; time.sleep(2.5); on_dialog(answered); time.sleep(2); last = round(time.monotonic() - t0, 1)
        if until(stage, up, said): break
        time.sleep(.5)
    L.log(f"{label}: stages {seen}"); return seen, said
def password(text=C.PASSWORD):
    """Types into the system's dialog. Where the dialog has no keyboard (seen on no desktop so far), its field is clicked first."""
    L.q.type(text + "\n")
    if text == C.PASSWORD and not L.wait("the dialog to take the password", lambda: not dialog(), 8, .5):
        L.q.shot("dialog-stayed"); L.note("the password dialog took the password at once", "no: it is clicked, and the password typed again")
        if L.click_words("Password", 6): time.sleep(.5); L.q.type(text + "\n")
def ended(stage, up, said): return stage in ("failed", "cancelled")
def nothing_installed(label):
    time.sleep(1); return L.check(f"{label}: nothing was installed, and nothing of the download is kept", C.installed(OLD) and empty(), f"{C.state()!r} {folder()}")
def updated(label, before, dictate=True):
    """What must hold once an update went through: the release in place, VOCO running from it, nothing left over."""
    ok = L.wait("the new release", lambda: C.installed(V) and not busy(), 240, 3)
    L.check(f"{label}: {V} is installed and the package manager in order", bool(ok) and C.health(label), C.state())
    def fresh(): p = L.voco_pid(); return p and p != before and "deleted" not in L.me(f"readlink /proc/{p}/exe")[1] and p
    pid = L.wait("VOCO to restart", fresh, 60, 2); L.ready(60); time.sleep(6); L.q.shot(f"{label}-after")
    L.check(f"{label}: VOCO restarted on the new release by itself", bool(pid), f"before {before}, now: {L.me('for p in $(pgrep -x voco); do echo $p $(readlink /proc/$p/exe); done')[1]}")
    left = L.sh("ls -A /var/cache/voco-update 2>/dev/null | head -3")[1]; L.check(f"{label}: nothing of the download is left behind", empty() and not left.strip(), f"{folder()} {left}")
    if dictate: L.canary(label)


# ── The journeys ────────────────────────────────────────────────────────
def published():
    """The program people have today, start to finish."""
    label = f"{OLD} as published"; before = earlier("published", sign_in=True)
    if not before or not offered(label) or not start(label): return
    seen, said = follow(label, 420, lambda s, up, w: s in ("failed", "cancelled", "restarting") or C.installed(V), on_dialog=lambda n: password())
    L.note(f"{label}: seconds from Install update to each stage", str(seen)); L.check(f"{label}: the system's password dialog appears", any(s == "dialog" for _, s in seen), str(seen))
    updated(label, before); C.denials(f"after Install update from {OLD}")


def dismiss_wrong_right():
    label = "the branch's Install update"; before = earlier("branch", sign_in=True)
    if not before or not offered(label) or not start(label): return
    seen, said = follow(f"{label}, dismissed", 300, ended, on_dialog=lambda n: L.q.chord("esc"))
    L.check(f"{label}: the password dialog appears, and dismissing it ends the update with that reason", any(s == "dialog" for _, s in seen) and "The password prompt was dismissed, so nothing was installed" in said, f"{seen}\n{said[-500:]}")
    L.note(f"{label}, dismissed: seconds to each stage", str(seen)); nothing_installed(f"{label}, dismissed")
    if not start(label, "Try again"): L.check(f"{label}, dismissed: VOCO offers Try again", False, page()[1][-400:]); return
    def answer(n):
        if n == 1: password("notit"); time.sleep(3); L.q.shot("update-wrong-password"); L.note("after a wrong password the system's dialog", "asks again" if dialog() else "is gone")
        else: password()
    seen, said = follow(f"{label}, a wrong password first", 420, lambda s, up, w: s in ("failed", "cancelled", "restarting") or C.installed(V), on_dialog=answer)
    if seen and seen[-1][1] == "failed":   # some dialogs give up after one wrong password: VOCO must say so, and Try again must work
        L.check(f"{label}, a wrong password and the dialog gone: VOCO says that nothing was installed", "nothing was installed" in said.lower(), said[-500:]); start(label, "Try again")
        seen, said = follow(f"{label}, tried again", 420, lambda s, up, w: s in ("failed", "cancelled", "restarting") or C.installed(V), on_dialog=lambda n: password())
    updated(label, before); C.denials("after the branch's Install update")


def offline():
    label = "GitHub out of reach"; before = earlier("branch")
    if not before or not offered(label): return
    want = "The download stopped. Check your internet connection, then try again"
    C.net(out="tcp dport 443 reject with tcp reset;"); start(label); seen, said = follow(label, 150, ended)
    L.check(f"{label}: the update ends and says what happened and what to do", seen and seen[-1][1] == "failed" and want in said and not any(s == "dialog" for _, s in seen), f"{seen}\n{said[-600:]}"); nothing_installed(label)
    # Back again, but slow; then cut in the middle of the package.
    slow = "tcp sport 443 limit rate over 12 mbytes/second burst 12 mbytes drop;"; C.net(inp=slow); start(label, "Try again")
    follow("a slow download", 30, lambda s, up, w: re.search(COUNTED, w)); some = folder()
    L.check("a slow download: the page counts the megabytes", bool(re.search(COUNTED, page()[1])), page()[1][-400:])
    C.net(inp=slow, out="tcp dport 443 reject with tcp reset;"); seen, said = follow("GitHub cut off mid-download", 200, ended)
    L.check("GitHub cut off mid-download: the update ends and says what happened and what to do", seen and seen[-1][1] == "failed" and want in said, f"{some} {seen}\n{said[-600:]}"); nothing_installed("GitHub cut off mid-download")
    # Cancel.
    C.net(inp=slow); start(label, "Try again"); follow("before Cancel", 30, lambda s, up, w: re.search(COUNTED, w)); t = time.monotonic(); S.press("Cancel", "push button"); seen, said = follow("Cancel", 60, ended)
    L.check("Cancel mid-download: the update is cancelled and the page says that nothing was installed", seen and seen[-1][1] == "cancelled" and "Nothing was installed" in said, f"after {round(time.monotonic() - t, 1)}s {seen}\n{said[-400:]}"); nothing_installed("Cancel mid-download")
    # Quit in the middle: what was downloaded goes at the next start.
    start(label, "Try again"); follow("before Quit", 30, lambda s, up, w: re.search(r"(?<![\d.])([3-9]\d|\d{3})(\.\d)? MB of", w)); L.quit_voco(); C.net_clear(); time.sleep(1); left = folder(); offer(); L.start_voco(); L.ready(60); time.sleep(4)
    L.check("VOCO quit mid-download: the next start deletes what was downloaded", empty() and C.installed(OLD), f"left by Quit: {left}, after the start: {folder()}")
    offered("after VOCO was quit mid-download")


def dictating():
    """Install update, and the person goes on dictating: no dialog may take the keyboard from a dictation, nor cut its last words."""
    label = "dictating while it downloads"; before = earlier("branch")
    if not before or not offered(label) or not start(label): return
    time.sleep(1); S.hide(); L.open_terminal(); clips = (L.LONG * 2)[:int(len(L.LONG) * 1.4) or 1]; had = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording()
    t0 = time.monotonic(); early = ""; downloaded = None
    for c in clips:   # a clip at a time, looking between them
        L.say([c]); early = early or (dialog() and f"{round(time.monotonic() - t0)}s") or ""
        if downloaded is None and megabytes() > 600: downloaded = round(time.monotonic() - t0)
    time.sleep(.7); late = dialog(); L.toggle(); stopped = time.monotonic()
    L.wait("the password dialog", dialog, 60, .2); after = round(time.monotonic() - stopped, 1); got = L.terminal_text()[len(had):]; ref = L.reference(clips); e = L.wer(ref, got)
    L.check(f"{label}: no password dialog while the dictation runs", live and not early and not late, f"microphone={live} dialog during it: {early or late}; the package was complete after {downloaded}s of {round(stopped - t0)}s")
    L.check(f"{label}: the dialog comes once the dictation has ended, 3 to 15 s after it", dialog() and 2.5 <= after <= 15, f"{after}s after the Stop")
    L.check(f"{label}: every word arrived before the dialog took the keyboard", e <= .34 and "[2~" not in got, f"wer={e:.2f} {len(got.split())} words, the last: {got[-120:]!r}")
    time.sleep(2.5); L.q.shot("dictating-dialog"); password(); L.wait("the installation", busy, 15, .2); L.toggle(); time.sleep(1); rec = L.recording()
    if rec: L.toggle()
    L.note(f"{label}: a press of the shortcut during the installation", f"microphone={rec}")
    L.check(f"{label}: the password went into the dialog, not into the app", C.PASSWORD not in L.terminal_text()[len(had):], L.terminal_text()[len(had):][-80:]); L.close_terminal()
    updated(label, before)


def quit_at_dialog():
    """Quit VOCO while the system's dialog is up, and open it again. The dialog may stay, being the system's; the password then must
    not replace the files under the VOCO that runs."""
    label = "VOCO quit at the password dialog"; before = earlier("branch")
    if not before or not offered(label) or not start(label): return
    seen, said = follow(label, 300, lambda s, up, w: up or ended(s, up, w)); time.sleep(3)
    if not L.check(f"{label}: the dialog appeared", dialog(), f"{seen} {said[-300:]}"): return
    L.quit_voco(); time.sleep(4); stays = dialog(); L.q.shot("quit-at-dialog"); L.note(f"{label}: the dialog", "stays on the screen, with nobody left to report to" if stays else "goes with VOCO")
    offer(); L.start_voco(); L.ready(60); time.sleep(5); again = L.voco_pid()
    if stays:
        password(); L.wait("the helper to end", lambda: not dialog() and not busy(), 120, 1); time.sleep(3)
    exe = L.me(f"readlink /proc/{again}/exe")[1] if again else ""
    L.check(f"{label}: the VOCO opened again runs on, its files not replaced under it, and the package manager is in order", bool(again) and L.voco_pid() == again and "deleted" not in exe and C.health(label), f"VOCO {C.state()!r}, process {again} {exe}")
    L.check(f"{label}: nothing of the download stays", empty(), str(folder())); L.q.chord("esc"); time.sleep(1); L.canary(label)


def killed_installing():
    """VOCO gone while the package manager works, as after a crash: the update must finish all the same."""
    label = "VOCO killed while the update installs"; before = earlier("branch")
    if not before or not offered(label) or not start(label): return
    hit = []
    def answer(n):
        L.sh(f"mkdir -p {C.BOX}; cat > {C.BOX}/kill.sh; rm -f {C.BOX}/killed; systemctl reset-failed lab-kill 2>/dev/null; systemd-run -q --unit=lab-kill bash {C.BOX}/kill.sh", stdin=f"for i in $(seq 600); do pgrep -x 'apt-get|dnf|dnf5' > {C.BOX}/killed && break; sleep .05; done\nsleep .4\npkill -9 -x voco\n")
        password(); hit.append(1)
    seen, said = follow(label, 420, lambda s, up, w: bool(hit) or ended(s, up, w), on_dialog=answer)
    L.wait("the package manager to start", busy, 20, .2); L.wait("the package manager to end", lambda: not busy(), 240, 2); time.sleep(2)
    L.check(f"{label}: the kill landed while the package manager worked", L.sh(f"test -s {C.BOX}/killed")[0] == 0, str(seen))
    L.check(f"{label}: the update finished all the same, the package manager in order", C.installed(V) and C.health(label), C.state())
    offer(); end_voco(); L.start_voco(); pid = L.ready(90); time.sleep(5)
    L.check(f"{label}: VOCO opens again, and nothing of the download stays", bool(pid) and empty() and not L.sh("ls -A /var/cache/voco-update 2>/dev/null")[1].strip(), f"{pid} {folder()} {L.sh('ls -A /var/cache/voco-update 2>/dev/null')[1]}"); L.canary(label)


def no_administrator():
    label = "an account that isn't an administrator's"; before = earlier("branch")
    if not before: return
    C.admin(False); L.sh("gpasswd -d tester wheel 2>/dev/null; gpasswd -d tester sudo 2>/dev/null; true")
    try:
        if not offered(label) or not start(label): return
        seen, said = follow(label, 300, ended, on_dialog=lambda n: (L.q.shot("no-admin-dialog"), L.q.chord("esc")))
        L.check(f"{label}: the update ends and says that nothing was installed", seen and seen[-1][1] == "failed" and "nothing was installed" in said.lower(), f"{seen}\n{said[-500:]}"); nothing_installed(label)
    finally: C.admin(True)


def both_tools():
    """Fedora for someone who also builds Debian packages: apt and dpkg installed beside DNF. Install update must still bring the RPM."""
    rc, out = L.sh("dnf install -y apt dpkg 2>&1 | tail -4; command -v apt-get dpkg-query; dpkg-query --show dpkg 2>&1 | head -2", timeout=600)
    L.note("Fedora with APT and dpkg beside DNF, for every journey below", out[-500:] if "apt-get" in out else f"not so, they couldn't be installed: {out[-400:]}")


def run(P):
    if L.PKG != "branch": return L.note("packaging_update_journey", "needs this branch's package")
    C.setup(); C.mend(); since = L.now(); HEARS.update({"stand-in": G.stand_in(), "as": OLD})
    if P.get("both tools") and not C.APT: both_tools()
    for name, f in (("published", published), ("dismiss, wrong, right", dismiss_wrong_right), ("offline", offline), ("dictating", dictating), ("quit at the dialog", quit_at_dialog), ("killed while installing", killed_installing),
                    ("no administrator", no_administrator)):
        if P.get("only") and name not in P["only"]: continue
        if name in P.get("skip", []): continue
        C.step(name, f)
        L.sh("pkill -x pkexec; true"); time.sleep(1)
    L.check("Install update, all of it: nothing crashed (the kill aside)", not [c for c in L.crashes(since) if "SIGKILL" not in c], "\n".join(L.crashes(since))[-500:])
    end_voco(); G.stand_down(); L.sh("rm -rf /var/cache/voco-update"); L.me(f"rm -rf {FOLDER} {G.CACHE}"); C.pm(BRANCH)
    L.start_voco(); L.ready(90); time.sleep(5)
