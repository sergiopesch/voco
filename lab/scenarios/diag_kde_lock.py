"""Whether Super+L locks Plasma's X11 session: without VOCO, with VOCO at rest, while VOCO listens in silence, and
while it types. Each time also what VOCO does when the session is locked by logind instead of by the key."""
import time
import vmlib as L


def kde(label, prepare=None, key=True):
    if prepare: prepare()
    if key: L.q.chord("meta_l+l")
    else: L.me("loginctl lock-session")
    ok = bool(L.wait("the lock", L.locked, 10, .3)); time.sleep(1.5); live = L.recording()
    L.log(f"{label}: locked={ok} recording={live}")
    if not ok: L.q.shot("open-" + label.replace(" ", "-").replace(",", ""))
    if ok and not L.unlock(): L.q.shot("stuck-" + label.replace(" ", "-").replace(",", ""))
    time.sleep(2); return ok, live


def run(P):
    L.log(L.me("grep -n -i -A3 'ksmserver\\|Lock Session' ~/.config/kglobalshortcutsrc; pgrep -af 'kglobalaccel|ksmserver|kwin'; loginctl list-sessions --no-legend; dpkg -l | grep -E 'kscreenlocker|ksmserver|kglobalaccel' | cut -c1-90", quiet=False)[1])
    L.quit_voco(); time.sleep(2)
    for n in range(2): ok, _ = kde(f"without VOCO, the key, {n + 1}"); L.note("Super+L locks Plasma without VOCO", f"#{n + 1} {ok}")
    ok, _ = kde("without VOCO, logind", key=False); L.note("logind's lock locks Plasma without VOCO", str(ok))
    if not L.start_voco(): return
    time.sleep(3)
    ok, _ = kde("VOCO at rest, the key"); L.note("Super+L locks Plasma with VOCO at rest", str(ok))

    def listening(clip=None, wait=2):
        def go():
            L.open_terminal(); L.toggle(); time.sleep(.8)
            if clip: L.play(L.clip(clip))
            time.sleep(wait)
        return go
    for label, prep in (("listening in silence", listening()), ("typing", listening(L.LONGER[0], 5)), ("typing, again", listening(L.LONGER[1 % len(L.LONGER)], 6))):
        for how in ("the key", "logind"):
            ok, live = kde(f"VOCO {label}, {how}", prep, how == "the key")
            L.check(f"{label}: the lock by {how} stops the dictation", ok and not live, f"locked={ok} recording={live}")
            if L.recording(): L.toggle(); time.sleep(2)
            L.log("VOCO said:\n" + L.voco_log(12)); L.close_terminal()
    L.log(L.me("grep -n -i -A3 'ksmserver\\|Lock Session' ~/.config/kglobalshortcutsrc", quiet=False)[1])
