"""Log out and in again, as the desktop's own menu and its display manager do it, at rest and in the middle of a
dictation, and, where the display manager offers both, into X11 after Wayland and back. VOCO must end with the
session and close its microphone, start exactly once at the next login without opening a window, bind to the new
login (its words arrive, and a lock and a switch to a console stop it) and leave nothing of the old login that
confuses the new one."""
import time
import vmlib as L
from scenarios import session_lib as S
from scenarios import session_away as away


def out_and_in(label, mid_dictation=False, session=None):
    """One logout and login. Returns the new login's id, or ''."""
    old = S.desk(); old_pids = S.voco_pids(); speech = None; live = False
    if mid_dictation and L.open_terminal():
        live = S.start_dictation(); speech = S.Speech(S.TALK[:2]); time.sleep(5)
    if session: L.sh(f"busctl call org.freedesktop.Accounts /org/freedesktop/Accounts/User$(id -u tester) org.freedesktop.Accounts.User SetSession s {session}; busctl call org.freedesktop.Accounts /org/freedesktop/Accounts/User$(id -u tester) org.freedesktop.Accounts.User SetXSession s {session}", quiet=False)
    t0 = S.wall(); S.logout()
    ended = bool(S.until(lambda: not S.desk() or S.desk() != old, 40, 1))
    gone = bool(S.until(lambda: not [p for p in S.voco_pids() if p in old_pids], 20, .5)); rec = L.recording() if gone else None
    if speech: speech.stop()
    leftovers = L.sh("pgrep -a -u tester -f 'stream_worker.py|WebKit|xclip|voco' | cut -c1-110 | head -8")[1]
    L.check(f"{label}: the session ended and VOCO ended with it, its microphone closed", ended and gone and not rec,
            f"session {old} ended={ended}; VOCO {old_pids} gone={gone}; recording afterwards={rec}; dictating={live}; still running of VOCO's: {leftovers!r}; logind: {S.brief()}")
    if not gone: L.sh("pkill -KILL -x voco; true")
    sid = S.login(); L.q.shot(f"{label}-in")
    if not sid:
        L.check(f"{label}: signed in again", False, f"no desktop login after the greeter; logind: {S.brief()}; so the computer is restarted"); L.restart(); L.ready(120); time.sleep(8); S.watch_start(); return ""
    pid = L.ready(120); time.sleep(8); kind = S.prop(sid, "Type"); L.SESSION = kind if kind in ("x11", "wayland") else L.SESSION
    S.watch_start(again=True); pids = S.voco_pids()
    if session: L.check(f"{label}: the login is the kind that was chosen", kind == ("x11" if "xorg" in session else "wayland"), f"asked for {session}, got {kind}; {L.voco_log(3)[-200:]!r}")
    window = L.names()[:200] if kind != "tty" else ""
    ss = S.sessions(); stale = [i for i, s in ss.items() if s.get("Name") == "tester" and s.get("State") == "closing"]
    L.check(f"{label}: at the next login ({kind}) VOCO starts once, in the tray, at rest", bool(pid) and len(pids) == 1 and not L.recording(),
            f"new session {sid}; pids={pids}; its window shows {window!r}; logins of the old session still listed as closing: {stale}; logind: {S.brief(ss)}")
    S.facts(label)
    return sid


def bound(label, sid):
    """Whether VOCO follows this login: words arrive, a lock stops a dictation, a console switch stops a dictation."""
    if not L.open_terminal(): return
    L.q.click(640, 420); got, ref, live = L.dictate(L.terminal_text, L.SHORT); first = live and L.good(ref, got)
    if not first: L.q.shot(f"{label}-first"); S.at_rest(); L.q.click(640, 420); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{label}: a dictation arrives in the new login", live and L.good(ref, got), f"first try={first} live={live} got={got!r}; VOCO said: {L.voco_log(6)[-500:]!r}")
    way = "bind" if L.DE in ("sway", "hyprland") else S.lock_ways()[0]
    m = S.locked_trial(f"{label}-lock", lambda: S.do_lock(way), 4.0, toggles=2, burst=0); S.judge(f"{label}: lock by {way}", m)
    L.q.click(640, 420); home = S.prop(sid, "VTNr") or S.active_vt()
    away.away_trial(f"{label}: console switch", sid, home, "3" if home != "3" else "4", "kernel", 4.0)
    if S.active_vt() != str(home): away.switch(home, "kernel"); time.sleep(2)
    S.at_rest(); L.close_terminal()


def run(P):
    S.prepare()
    kinds = L.sh("ls /usr/share/wayland-sessions /usr/share/xsessions 2>/dev/null | tr '\\n' ' '")[1]; L.note("sessions the display manager offers", kinds)
    sid = out_and_in("logout at rest") if P.get("plain", True) else ""
    if sid: bound("after a logout at rest", sid)
    sid = out_and_in("logout mid-dictation", mid_dictation=True) if P.get("plain", True) else ""
    if sid:
        from scenarios import session_power as power
        L.note("Review after a logout mid-dictation", f"{len(power.review())} entries: {[len(L.words(e.get('text', ''))) for e in power.review()]} words each")
        bound("after a logout mid-dictation", sid)
    # Into X11 after Wayland, and back, where GDM offers both for this desktop.
    pair = P.get("pair")   # the sessions to sign in to, one after another, as GDM's files name them: ["ubuntu-xorg", "ubuntu"]
    if pair and L.DE == "gnome":
        for name in pair:
            sid = out_and_in(f"login into {name}", session=name)
            if not sid: break
            bound(f"in {name}", sid)
            if P.get("sweep"): L.open_terminal() and away.sweep(sid, S.prop(sid, "VTNr"), "3" if S.prop(sid, "VTNr") != "3" else "4", P["sweep"]); L.close_terminal()
    for i in range(P.get("more", 0)):
        if not out_and_in(f"logout {i + 3}"): break
    if P.get("more"): sid = S.desk(); sid and bound("after all the logouts", sid)
