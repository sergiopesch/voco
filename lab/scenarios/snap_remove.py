"""The snap removed while VOCO dictates, the rudest way to go: the microphone must close, nothing more may be typed,
GNOME's remote-access session must end. Then what stays behind, which docs/install.md describes: VOCO's shortcut in
GNOME's keyboard shortcuts, "where it does nothing without VOCO", a snapshot of the data, and nothing of ~/snap/voco.
A new install must ask GNOME again and take the old shortcut over. Last, remove --purge. Leaves no VOCO installed."""
import time
import vmlib as L
from scenarios import snap_lib as S

AFTER = False   # the snap is gone at the end
FILE = "/root/voco.snap"


def run(P):
    S.notes_start(); since = L.now()
    if not L.open_terminal(): return
    L.note("GNOME's shortcuts before the removal", S.shortcuts())
    before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5)
    held = S.shortcuts(); sessions = S.typing_sessions(); t = S.clock(); t0 = time.monotonic()
    rc, out = L.sh("snap remove voco 2>&1 | tail -3; exit ${PIPESTATUS[0]}", timeout=600); took = time.monotonic() - t0
    at_end = L.terminal_text()[len(before):]; open_ = L.recording(); sessions2 = S.typing_sessions(); left = S.scope()
    speech.wait(); time.sleep(3); later = L.terminal_text()[len(before):]
    L.note("snap remove in the middle of a dictation", f"rc={rc} {out[-200:]} took {took:.0f}s; dictating={live}, typing sessions before={sessions} after={sessions2}; typed {at_end!r}; notifications={S.notes(t)}")
    L.check("snap remove while VOCO dictates succeeds", rc == 0, out[-300:])
    L.check("removed while dictating: the microphone is closed", not open_ and not L.recording(), L.me("pactl list source-outputs | grep -E 'application.name|binary'")[1])
    L.check("removed while dictating: nothing of VOCO is left running, and GNOME's typing session ended", left.strip() == "" and sessions2 <= 0 and not L.voco_pid(), f"left={left!r} sessions={sessions2}")
    L.check("removed while dictating: nothing more is typed", later == at_end, f"{at_end!r} -> {later!r}")
    S.crop("bar-after-remove"); L.q.shot("after-remove")
    after = S.shortcuts()
    L.note("GNOME's shortcuts after the removal", after)
    L.note("the shortcut VOCO held only while it typed (with Shift) stays behind too", f"during the dictation: {'voco-shift' in held}; after the removal: {'voco-shift' in after}")
    L.sh("snap saved 2>&1 | head; ls -la /home/tester/snap/ 2>&1; ls /home/tester/snap/voco 2>&1 | head -3; ls -la /home/tester/.config/autostart 2>&1", quiet=False)
    L.check("removal deletes ~/snap/voco, and snapd keeps a snapshot", L.sh("test -e /home/tester/snap/voco")[0] != 0 and "voco" in L.sh("snap saved 2>&1")[1], L.sh("snap saved 2>&1; ls /home/tester/snap")[1][-300:])
    # The shortcut left behind "does nothing": no error on the screen, no key in the app.
    b2 = L.terminal_text(); L.toggle(); time.sleep(2); L.q.chord("shift+meta_l+x"); time.sleep(2); words = L.screen_words(); L.q.shot("left-shortcut-pressed")
    L.check("the shortcut left behind does nothing", L.terminal_text() == b2 and not L.recording(), f"typed {L.terminal_text()[len(b2):]!r}; screen: {words[:200]}")
    L.close_terminal()

    # A new install: GNOME is asked again, and the old entry is taken over.
    rc, out = L.sh(f"snap install --dangerous {FILE} 2>&1 | tail -2; snap connect voco:audio-record; snap connect voco:login-session-observe; snap list voco", timeout=900, quiet=False)
    if not L.check("this branch's snap installs again", "voco" in L.sh("snap list voco 2>&1")[1], out[-300:]): return
    L.launch(); time.sleep(7); words = L.screen_words(); L.q.shot("reinstall-first-screen")
    fresh = L.me(f"ls -a {L.CONFIG_DIR} 2>&1")[1]
    L.check("a new install starts setup again, with no saved permission", "remote-desktop-token" not in fresh and (L.config() or {}).get("onboardingCompleted") is not True, f"{fresh} | {words[:200]}")
    ok = L.setup(started=False, required=True); time.sleep(3); held = S.shortcuts()
    L.check("the new install takes the old shortcut over: one VOCO entry, none with Shift left", held.count("name='VOCO'") == 1 and "voco-shift" not in held and "<Super>x" in held, held)
    if ok and L.open_terminal():
        got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("the new install dictates with Super+X", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest(); L.close_terminal()

    # Purged while it runs, at rest.
    rc, out = L.sh("snap remove --purge voco 2>&1 | tail -3; exit ${PIPESTATUS[0]}", timeout=600); time.sleep(2)
    saved = L.sh("snap saved 2>&1")[1]
    L.check("remove --purge while VOCO runs: gone, with its data and no new snapshot", rc == 0 and not L.voco_pid() and S.scope().strip() == "" and L.sh("test -e /home/tester/snap/voco")[0] != 0 and saved.count("voco") <= 1, f"rc={rc} {out[-200:]} | saved: {saved[-300:]}")
    L.note("what a purge leaves in GNOME", S.shortcuts() + "\n" + L.me("gdbus call --session --dest org.freedesktop.impl.portal.PermissionStore --object-path /org/freedesktop/impl/portal/PermissionStore --method org.freedesktop.impl.portal.PermissionStore.List remote-desktop 2>&1")[1])
    L.check("nothing crashed", not L.crashes(since), "\n".join(L.crashes(since))[-600:])
