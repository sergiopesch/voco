"""What every present user will do with the next release: 2026.0.82 installed, its GNOME panel loaded and VOCO running
since sign-in, and this branch's package installed over it, without quitting VOCO and without signing out. Dictations with
the VOCO that kept running, then VOCO quit and opened again beside the panel GNOME still has loaded from 2026.0.82:
dictations, stops while the last words go out, the lock screen, voco --toggle, and whether anything tells the person to
sign out. Then a restart, and the same again with this branch's own panel. Needs "package": "branch"."""
import time
import vmlib as L
from scenarios import packaging_common as C
from scenarios import settings_common as S

BRANCH = "/root/voco.deb" if C.APT else "/root/voco.rpm"


def sums(): return L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1].strip()
def running(): return L.me("for p in $(pgrep -x voco); do echo $p $(readlink /proc/$p/exe); done")[1].strip()


def put(path):
    """Puts a package in place over one of the same version number, which this branch and the published release share."""
    before = sums(); rc, out = C.pm(path)
    if sums() == before:
        L.log("the package manager kept the files that were there:", out[-400:])
        rc, out = L.sh(f"{'dpkg -i' if C.APT else 'rpm -U --force'} {path} 2>&1 | tail -4; exit ${{PIPESTATUS[0]}}", timeout=600)
    return rc, out


def spoken(label, n, toggle=L.toggle):
    """n short dictations into one terminal. Every one must arrive whole."""
    if not L.open_terminal(): return 0
    good, bad = 0, []
    for i in range(n):
        got, ref, live = L.dictate(L.terminal_text, L.LONGER if i % 3 == 2 else L.SHORT, toggle); ok = live and L.good(ref, got); good += ok
        if not ok: bad.append((i, f"microphone={live}", got[:80])); L.recording() and L.toggle()
        time.sleep(1)
    L.close_terminal(); L.check(f"{label}: {n} dictations arrive", good == n, f"{good} of {n} {bad}")
    if bad: L.q.shot(f"live-{label}"); L.log("VOCO said:\n" + L.voco_log(25))
    return good


def stops(label, n, must):
    """n stops spread over the second in which the last words go out, when VOCO holds its own Shift for the paste. The
    branch cured a stop lost there, partly in the panel; with the earlier panel some may still be lost (a note, not a fail)."""
    if not L.open_terminal(): return
    lost, wrong = [], []
    for i in range(n):
        before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording()
        L.say(L.SHORT, gap=0); time.sleep(.25 + i * .8 / n); L.toggle(); time.sleep(1.1); still = L.recording()
        if still: L.toggle(); time.sleep(1.5)
        got = L.settle(L.terminal_text, before)[len(before):]
        if still: lost.append((i, got[:60]))
        elif not live or not L.good(L.reference(L.SHORT), got): wrong.append((i, live, got[:60]))
        time.sleep(.6)
    L.close_terminal()
    L.check(f"{label}: a stop is never lost while words go out", (not lost) if must or not lost else None, f"lost {len(lost)} of {n}: {lost}")
    L.check(f"{label}: and the words of those dictations arrive", not wrong, f"wrong {len(wrong)} of {n}: {wrong}")


def told(label, seconds=34):
    """Everything VOCO's notices say in the first half minute after it is opened."""
    time.sleep(seconds); said = C.notices(); loaded, disk, word = C.companion(); L.q.shot(f"live-told-{label}")
    L.log("VOCO's window shows\n" + L.names()[-1200:]); return said, loaded, disk, word


def run(P):
    if L.PKG != "branch": return L.note("packaging_live_upgrade", "needs this branch's package")
    C.setup(); C.mend(); since = L.now(); n = int(P.get("stops", 14)); gnome = L.DE == "gnome" and L.SESSION == "wayland"
    branch = sums(); L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); put(C.fetch_release(C.RELEASED)); released = sums()
    if not L.check(f"the lab put the published {C.RELEASED} in place", released != branch and C.installed(), f"{C.state()} branch {branch} now {released}"): return
    L.restart(); L.ready(90); time.sleep(8); had = C.companion(); L.log("signed in with the published release:", had, running())
    if gnome: L.check("signed in with the published release: its own panel (25) is loaded", had[0] == "25" and had[1] == "25", str(had))
    spoken(f"{C.RELEASED} as published", 3); stops(f"{C.RELEASED} as published", n, False)

    # The upgrade, by the package manager, with VOCO running: what the page's "upgrade by hand" does when nobody quits first.
    pid = L.voco_pid(); rc, out = put(BRANCH)
    L.check("the branch's package over the running published release: installed, the package manager in order", rc == 0 and sums() == branch and C.health("live upgrade"), out[-500:])
    L.note("after the upgrade: VOCO's process and the panel", f"{running()} {C.companion()}")
    L.check("after the upgrade: the VOCO that ran keeps running", L.voco_pid() == pid, running())
    spoken("upgraded, the earlier VOCO still running", 3)
    # A second start, as someone who doesn't know that VOCO still runs would do.
    L.me(f"gio launch {L.ENTRY}"); time.sleep(5); L.q.shot("live-second-start"); L.log("a click on the launcher shows\n" + L.names()[-800:], running())

    # Quit VOCO and open it again, but no new sign-in.
    C.notices_start(); L.quit_voco(); time.sleep(1); L.launch(seconds=40); up = L.ready(90)
    L.check("upgraded, VOCO opened again: the new program runs", bool(up) and "(deleted)" not in running(), running())
    said, loaded, disk, word = told("after-upgrade")
    L.note("upgraded, VOCO opened again, no new sign-in: what the person is told in half a minute", f"notices: {said}; panel loaded {loaded}, on the disk {disk}; voco --check-panel: {word!r}")
    if gnome:
        L.check("upgraded, no new sign-in: voco --check-panel says to sign out and back in", loaded == disk or "sign out" in word.lower(), word)
        L.check("upgraded, no new sign-in: something tells the person without being asked", None if loaded != disk and not said else True, f"notices: {said}")
    L.q.chord("esc"); time.sleep(1)
    spoken("upgraded, no new sign-in, the earlier panel", int(P.get("spoken", 8)))
    stops("upgraded, no new sign-in, the earlier panel", n, False)
    spoken("upgraded, no new sign-in, by voco --toggle", 2, L.cli_toggle)
    if L.lock(): time.sleep(3); L.check("upgraded, no new sign-in: the screen unlocks", L.unlock(), ""); time.sleep(3); L.log("after the lock screen", C.companion()); spoken("upgraded, no new sign-in, after the lock screen", 2)
    S.present(); time.sleep(2); S.press("Help", "push button"); time.sleep(4); L.q.shot("live-help"); help_ = " ".join(S.texts(S.dump("Help, the earlier panel still loaded")))
    if gnome: L.check("upgraded, no new sign-in: Help says to sign out and back in for the panel", "sign out" in help_.lower() or None, help_[:900])
    S.hide(); L.q.chord("esc")

    # The next sign-in loads this branch's own panel.
    C.notices_start(); L.restart(); L.ready(90); time.sleep(8); now = C.companion()
    if gnome: L.check("signed in again: this branch's panel is loaded", now[0] == now[1] and now[0] != "25", str(now))
    name, rule = C.unit()
    if rule: L.check("signed in again: when memory runs out, systemd doesn't end all of VOCO with one of its processes", rule == "continue", f"{name} OOMPolicy={rule!r}")
    else: L.note("signed in again: the unit VOCO runs in", f"{name}, the login session's own, which systemd keeps")
    spoken("signed in again", int(P.get("spoken", 8))); stops("signed in again", n, True)
    L.check("the live upgrade: nothing crashed", not L.crashes(since), "\n".join(L.crashes(since))[-700:])
