"""GNOME Shell itself dies in a Wayland session while VOCO, started by the login, hears a sentence: the session ends under
VOCO. What must hold: no VOCO, worker or open microphone stays behind, and after the next login the words are in Review
and dictation works. GNOME turns extensions off after its Shell failed, and VOCO's panel companion, which takes the
shortcut there, is one: this looks at what is then turned off, what VOCO tells the person, and whether that remedy works."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False


def after_failure():
    return L.me(f"echo off=$(gsettings get org.gnome.shell disable-user-extensions) enabled=$(gsettings get org.gnome.shell enabled-extensions); gnome-extensions info {C.UUID} 2>&1 | grep -iE 'state|enabled'; voco --check-panel 2>&1 | tail -3; "
                "command -v gnome-extensions-app gnome-tweaks; ls /usr/share/applications | grep -i extension; journalctl --user -b --no-pager -o cat | grep -iE 'disable-user-ext|extensions? (were|are|have been) (disabled|turned off)|OnFailure|gnome-session-failed|shell-disable-extensions' | tail -5")[1]


def run(P):
    if L.DE != "gnome" or L.SESSION != "wayland": return L.note("chaos_session", "only for GNOME on Wayland, where the Shell is the display server")
    since = L.now(); C.setup(); L.restart(); L.ready(120); time.sleep(8); C.setup(); L.note("extensions before anything failed", after_failure())
    if not L.open_terminal(): return
    for i in range(1, P.get("times", 1) + 1):
        name = f"gnome-shell killed in mid-sentence #{i}"; before, ids = L.terminal_text(), C.ids()
        if C.begin(12) is None: L.check(f"{name}: the dictation started", False, L.voco_log(15)); return
        L.play(L.clip(L.LONGER[0])); time.sleep(6.5); typed = L.terminal_text()[len(before):]; pid = C.main(); n = C.mark()
        for p in C.others("shell"): C.sig(p, "KILL")
        time.sleep(12); L.q.shot(f"shell-gone-{i}"); left = C.left_behind(0); v = L.sh(f"ps -o pid,ppid,stat,etimes,args -p {pid} 2>/dev/null | tail -1; ps -eo pid,ppid,stat,comm,args | grep -E 'stream_worker|WebKit' | grep -v grep | cut -c1-120")[1]
        L.check(f"{name}: no VOCO, worker or microphone stays behind", C.clean(left), f"{left}; {v}"); L.note(f"{name}: extensions now", after_failure())
        L.restart(); L.ready(120); time.sleep(8); C.setup(); kept = C.kept_since(ids)
        L.check(f"{name}: the next login has the words in Review and says so", C.covers(kept, typed, L.reference(L.LONGER)) and C.saved(n) == 1, f"typed={typed!r}; Review={kept!r}; told={C.since(n)}")
        L.open_terminal(); facts = after_failure(); got, opened, shut = C.dictate(L.SHORT, 20); works = opened is not None and L.good(L.reference(L.SHORT), got)
        L.wait("what VOCO says of its shortcut", lambda: works or C.said(n, "shortcut"), 35, 2); L.q.shot(f"login-after-shell-failure-{i}")
        L.note(f"{name}: what the next login has", f"{facts}; told={C.since(n)}; the shortcut works={works}; got={got!r}")
        L.check(f"{name}: at the next login the shortcut works, or VOCO says why it can't and what to do", works or C.said(n, "shortcut"), f"microphone after {opened}s got={got!r}; told={C.since(n)}; {facts}")
        if not works:
            # The remedy VOCO names: extensions on again. Does the companion take the shortcut at once, or only after a new login?
            L.me("gsettings set org.gnome.shell disable-user-extensions false", quiet=False); time.sleep(8); got, opened, shut = C.dictate(L.SHORT, 10)
            L.check(f"{name}: with extensions turned on again the shortcut works at once", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}; {after_failure()}")
        else: L.check(f"{name}: dictation works after the next login", works, repr(got))
    C.finish("chaos_session", since)
