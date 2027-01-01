"""The snap removed while VOCO dictates, the rudest way to go, without the lab's own performance log, which made snapd's
snapshot fail in round 2. The removal must succeed, the microphone close and nothing more be typed. Then what stays,
which docs/install.md describes: VOCO's shortcut in GNOME's keyboard shortcuts, which does nothing without VOCO, and a
snapshot of the data, from which the snap comes back as it was. Last a removal with --purge, each part of it asked by
itself, and a new install, which must ask GNOME again and take the old shortcut over. Leaves no VOCO installed."""
import time
import vmlib as L
from scenarios import snap_lib as S

AFTER = False   # the snap is gone at the end


def quiet_start():
    """VOCO as a person has it: no performance log, no trace."""
    L.me("systemctl --user unset-environment VOCO_PERFORMANCE_LOG VOCO_HOTKEY_TRACE; rm -f ~/.config/environment.d/voco-lab.conf"); L.quit_voco(); time.sleep(1); S.start()
    left = L.sh("tr '\\0' '\\n' < /proc/$(pgrep -x voco | head -1)/environ | grep -E 'PERFORMANCE_LOG|HOTKEY_TRACE'")[1]
    if left: L.note("VOCO still runs with the lab's logs", left)


def gone(label, purge):
    """snap remove in the middle of a dictation. Returns snapd's status."""
    if not L.open_terminal(): return 1
    S.notes_start(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5)
    held = S.shortcuts(); t = S.clock(); t0 = time.monotonic()
    rc, out = L.sh(f"snap remove {'--purge' if purge else ''} voco 2>&1 | tail -4; exit ${{PIPESTATUS[0]}}", timeout=600); took = time.monotonic() - t0
    at_end = L.terminal_text()[len(before):]; mic, sessions, left, pid = L.recording(), S.typing_sessions(), S.scope().strip(), L.voco_pid(); speech.wait(); time.sleep(3); later = L.terminal_text()[len(before):]
    L.check(f"{label}: snapd removes it", rc == 0 and live, f"rc={rc} in {took:.0f} s, dictating before={live}: {out}")
    L.check(f"{label}: the microphone is closed", not mic and not L.recording(), L.me("pactl list source-outputs | grep -E 'application.name|binary'")[1])
    L.check(f"{label}: nothing of VOCO runs on, and GNOME's typing session ended", not left and not pid and sessions <= 0, f"pid={pid} left={left!r} sessions={sessions}")
    L.check(f"{label}: nothing more is typed", later == at_end, f"{at_end[-80:]!r} -> {later[-80:]!r}")
    L.check(f"{label}: ~/snap/voco is gone", L.sh("test -e /home/tester/snap/voco")[0] != 0, L.sh("find /home/tester/snap/voco | head -20; ls -la /home/tester/snap")[1])
    after = S.shortcuts(); L.note(f"{label}: what stays in GNOME, and what the person was told", f"held in the dictation: {'voco-shift' in held}; stays: VOCO's own {'voco/' in after}, the one with Shift {'voco-shift' in after}; notifications={S.notes(t)}")
    b2 = L.terminal_text(); L.toggle(); time.sleep(2); words = L.screen_words(); L.check(f"{label}: the shortcut left behind does nothing", L.terminal_text() == b2 and not L.recording(), f"typed {L.terminal_text()[len(b2):]!r}; screen: {words[:160]}")
    L.close_terminal(); return rc


def install():
    rc, out = L.sh(f"snap install --dangerous {S.FILE} 2>&1 | tail -2; {S.CONNECT}; snap list voco", timeout=900); return L.check("this branch's snap installs again", "voco" in L.sh("snap list voco 2>&1 | tail -1")[1], out[-300:])


def dictates(label):
    if not L.open_terminal(): return False
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); S.rest(); L.close_terminal()
    return L.check(label, live and L.good(ref, got) and not S.has_dialog(), f"live={live} got={got!r}")


def run(P):
    since = L.now(); quiet_start()
    if not dictates("before the removals VOCO dictates, with no log of the lab's"): return
    for i in range(int(P.get("times", 3))):
        if gone(f"removed while dictating, {i + 1}", False) != 0: L.quit_voco(); L.sh("snap remove voco", timeout=600)
        saved = L.sh("snap saved voco 2>&1")[1]; ids = [l.split()[0] for l in saved.splitlines() if l.split() and l.split()[0].isdigit()]
        L.check(f"removed while dictating, {i + 1}: snapd kept a snapshot of its data", len(ids) > i or bool(ids), saved[-400:])
        if not install(): return
        if ids: rc, out = L.sh(f"snap restore {ids[-1]} voco 2>&1 | tail -3; exit ${{PIPESTATUS[0]}}", timeout=300); L.log("restored", ids[-1], rc, out)
        if not S.set_up(): L.note("the snapshot didn't bring setup back", f"{L.config()} {S.shortcuts()}"); L.me(f"rm -rf {L.CONFIG_DIR} {L.STATE_DIR}"); L.log("setup:", S.walk_setup())
        L.quit_voco(); S.start(); dictates(f"removed and installed again, its data restored, {i + 1}: VOCO dictates with no question")

    # Purged in the middle of a dictation: no snapshot of it either.
    had = L.sh("snap saved voco 2>&1")[1]; gone("purged while dictating", True); saved = L.sh("snap saved voco 2>&1")[1]
    L.check("purged while dictating: snapd kept no new snapshot", saved.count("voco") <= had.count("voco"), f"before:\n{had}\nafter:\n{saved}")
    # Purged at rest, then new: GNOME is asked again, the old entry taken over.
    if not install(): return
    fresh = L.me(f"ls -a {L.CONFIG_DIR} 2>&1")[1]; L.check("installed after a purge: no permission is saved", "remote-desktop-token" not in fresh, fresh)
    ok = S.walk_setup(); held = S.shortcuts(); L.check("installed after a purge: setup runs again to its end", ok, str(L.config())[:300])
    L.check("installed after a purge: VOCO takes its old shortcut over, one entry and none with Shift", held.count("name='VOCO'") == 1 and "voco-shift" not in held and "<Super>x" in held, held)
    if ok: dictates("installed after a purge: VOCO dictates")
    rc, out = L.sh("snap remove --purge voco 2>&1 | tail -3; exit ${PIPESTATUS[0]}", timeout=600); time.sleep(2); pid, scope = L.voco_pid(), S.scope().strip()
    L.check("purged at rest: snapd removes it", rc == 0, f"rc={rc} {out[-300:]}")
    L.check("purged at rest: no process of the snap runs on", not pid and not scope, f"pid={pid} {scope!r}")
    L.check("purged at rest: ~/snap/voco is gone", L.sh("test -e /home/tester/snap/voco")[0] != 0, L.sh("find /home/tester/snap/voco | head -20")[1])
    L.note("what a purge leaves in GNOME", S.shortcuts()); L.check("no crash in all of this", not L.crashes(since), "\n".join(L.crashes(since))[-600:])
