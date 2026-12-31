"""VOCO from outside the desktop, and its start at login. `voco --toggle` and `voco` itself from an SSH login or a
text console must refuse sensibly: no crash, no hang, a message that says what to do, and never a dictation behind a locked screen.
The Start-at-login switch in Settings must really add and remove the autostart entry, a restart must then start
VOCO or not as the switch says, and nothing may start at login before setup is finished."""
import time
import vmlib as L
from scenarios import session_lib as S

ENTRY = "~/snap/voco/current/.config/autostart/voco-login.desktop" if L.SNAP else "~/.config/autostart/voco-login.desktop"
def entry(): return L.me(f"cat {ENTRY} 2>/dev/null")[1]
def plain(cmd, timeout=40):
    """A command in a bare SSH login as the person: no desktop variables, only what the login itself sets."""
    return L.sh(cmd, "tester", timeout)


def ssh_toggle():
    L.note("a bare SSH login has", plain("echo XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR XDG_SESSION_ID=$XDG_SESSION_ID XDG_SESSION_TYPE=$XDG_SESSION_TYPE DISPLAY=$DISPLAY WAYLAND_DISPLAY=$WAYLAND_DISPLAY; loginctl show-session $XDG_SESSION_ID -p Remote -p Type -p Class 2>&1 | tr '\\n' ' '")[1])
    # With VOCO running: the command reaches it, as any program of the person may.
    S.at_rest(); rc, out = plain("voco --toggle; echo rc=$?"); opened = bool(S.until(L.recording, 4, .2)); time.sleep(1.5)   # two within 150 ms count as one held key
    rc2, out2 = plain("voco --toggle; echo rc=$?"); closed = bool(S.until(lambda: not L.recording(), 6, .2))
    L.check("voco --toggle from an SSH login: starts and stops the running VOCO, or refuses with a reason; it never leaves the microphone open",
            closed and ("rc=0" in out or len(out) > 10), f"first: {out!r} microphone opened={opened}; second: {out2!r} closed={closed}")
    # Locked: the same command must start nothing.
    S.do_lock(S.lock_ways()[0] if L.DE not in ("sway", "hyprland") else "bind"); locked = bool(S.until(S.is_locked, 10, .2)); bad = 0
    for i in range(8):
        plain("voco --toggle"); time.sleep(.6); bad += L.recording()
        if L.recording(): time.sleep(2.5)
    S.unlock(); time.sleep(1); rested = not L.recording(); S.at_rest()
    L.check("voco --toggle from an SSH login opens nothing behind a locked screen", locked and bad == 0 and rested, f"locked={locked} microphone opened {bad} of 8 times; at rest after unlocking={rested}")


def released():
    """The program of the released .deb, unpacked beside the installed one, or None where it can't be had."""
    if L.sh("test -x /tmp/released/usr/bin/voco")[0] != 0:
        L.sh(f"mkdir -p /tmp/released && wget -q -O /tmp/released.deb {L.released_url()} && dpkg -x /tmp/released.deb /tmp/released && chmod -R a+rX /tmp/released; ls -l /tmp/released.deb", timeout=300, quiet=False)
    return "/tmp/released/usr/bin/voco" if L.sh("test -x /tmp/released/usr/bin/voco")[0] == 0 else None


def bare_start(place, program="voco"):
    """VOCO itself, typed where there is no desktop. The guide says what it must answer: "VOCO can't find a desktop
    session." Where it runs on instead, what does it do meanwhile, and what becomes of a VOCO opened from the desktop?"""
    if not program: return L.note(f"the released voco from {place}", "its package couldn't be had here")
    who = f"{'the released ' if program != 'voco' else ''}voco typed at {place}"
    L.quit_voco(); time.sleep(1.5); since = L.now(); home = S.active_vt(); far = "4" if home != "4" else "5"
    L.sh(f"rm -f /tmp/bare-voco.log; printf 'env > /tmp/bare-env; {program} > /tmp/bare-voco.log 2>&1; echo rc=$? >> /tmp/bare-voco.log\\n' > /tmp/bare")
    if place == "an SSH login": plain("(setsid bash /tmp/bare </dev/null >/dev/null 2>&1 &); true")
    else:
        S.vt(far); time.sleep(3); L.q.type("tester"); L.q.chord("ret"); time.sleep(2); L.q.type("tester"); L.q.chord("ret"); time.sleep(4); L.q.type("bash /tmp/bare"); L.q.chord("ret")
    time.sleep(10); said = L.sh("cat /tmp/bare-voco.log 2>/dev/null", keep=10**6)[1]; runs = S.voco_pids(); time.sleep(5); more = L.sh("wc -l < /tmp/bare-voco.log")[1].strip()
    if place != "an SSH login": L.q.shot("bare-console"); S.vt(home); time.sleep(3)
    has = L.sh("grep -E '^(XDG|DISPLAY|WAYLAND)' /tmp/bare-env | tr '\\n' ' '")[1]
    L.log(f"{who}: {has!r}; after 10 s it wrote {len(said.splitlines())} lines, after 15 s {more}:\n{said[:1800]}\n...\n{said[-900:]}")
    L.check(f"{who}: refuses at once with a reason a person can use", not runs and "panicked" not in said and "desktop session" in said, f"still running after 10 s: {runs}; panicked={'panicked' in said}; {len(said.splitlines())} lines in 10 s, {more} in 15 s; its last words: {said[-420:]!r}; crashes: {str(L.crashes(since))[:200]}")
    if runs:
        # The person now goes to the desktop and opens VOCO there: does that work, with the other one holding VOCO's place?
        L.cli_toggle(); time.sleep(2); opened = L.recording(); S.at_rest(); S.native_start(wait=False); time.sleep(6); L.log("VOCO opened from the desktop meanwhile:", S.voco_pids(), L.voco_log(4)[-400:])
        if L.open_terminal():
            got, ref, live = L.dictate(L.terminal_text, L.SHORT); S.at_rest()
            L.check(f"{who}, still running: a VOCO opened from the desktop dictates", live and L.good(ref, got), f"voco --toggle from the desktop opened the microphone={opened}; processes now {S.voco_pids()}; the shortcut: live={live} got={got!r}"); L.close_terminal()
    L.sh("pkill -KILL -x voco; pkill -KILL -f stream_worker.py; true"); time.sleep(1)
    if place != "an SSH login": L.sh(f"for s in $(loginctl list-sessions --no-legend | awk '{{print $1}}'); do [ \"$(loginctl show-session $s -p TTY --value)\" = tty{far} ] && loginctl terminate-session $s; done; true"); time.sleep(2)
    if S.active_vt() != home: S.vt(home); time.sleep(2)


def ssh_start():
    # Without VOCO: the command says so and starts nothing.
    L.quit_voco(); time.sleep(1.5); since = L.now()
    rc, out = plain("voco --toggle; echo rc=$?"); time.sleep(1)
    L.check("voco --toggle with no VOCO running: says so, fails, and starts nothing", "rc=1" in out and "Open VOCO" in out and not S.voco_pids(), f"{out!r} pids={S.voco_pids()}")
    for place in ("an SSH login", "a text console"): bare_start(place)
    if L.FAMILY != "fedora": bare_start("an SSH login", released())
    since = L.now()
    # VOCO from an SSH login that was handed the desktop's variables: it runs in a remote login, which is not the one at the screen.
    L.me("(setsid voco >/tmp/ssh-voco.log 2>&1 </dev/null &) ; sleep 1; true"); pid = L.ready(60); time.sleep(6)
    where = L.sh(f"tail -1 /proc/{pid}/cgroup; s=$(sed -n 's/.*session-\\(.*\\)\\.scope.*/\\1/p' /proc/{pid}/cgroup | head -1); loginctl show-session \"$s\" -p Remote -p Type -p Class 2>&1 | tr '\\n' ' '")[1] if pid else ""
    say = L.me("voco --check-desktop-input 2>&1; echo rc=$?")[1]
    if pid and L.open_terminal():
        got, ref, live = L.dictate(L.terminal_text, L.LONGER); time.sleep(1); clip = S.clipboard(); stuck = L.recording(); S.at_rest()
        arrived = L.good(ref, got); kept = L.wer(ref, clip) <= .34
        L.check("voco started from an SSH login with the desktop's variables: its words arrive, or it refuses and keeps them; none are lost and no microphone stays open",
                (arrived or kept or not live) and not stuck, f"runs in {where!r}; check-desktop-input: {say[-300:]!r}; listened={live} arrived={got!r} clipboard holds {len(L.words(clip))} words; microphone left open={stuck}; VOCO said: {L.sh('tail -5 /tmp/ssh-voco.log | cut -c1-220')[1]!r}")
        # Does that VOCO still see the lock?
        m = S.locked_trial("ssh-started-lock", lambda: S.do_lock(S.lock_ways()[0] if L.DE not in ("sway", "hyprland") else "bind"), 4.0, toggles=2, burst=0)
        L.check("voco started from an SSH login still stops at the lock and types nothing behind it", (not m["live"]) or (m["mic_closed"] and not m["still"] and not m["keys_late"] and not m["behind"].strip() and m["opened_while_locked"] == 0), str({k: m[k] for k in ("live", "locked", "mic_closed", "still", "keys_late", "behind", "opened_while_locked", "said", "stop", "mic")}))
        L.close_terminal()
    else: L.note("voco started from an SSH login with the desktop's variables", f"didn't start: {L.sh('tail -5 /tmp/ssh-voco.log | cut -c1-220')[1]!r}; check-desktop-input: {say[-300:]!r}")
    L.check("nothing crashed while VOCO ran from an SSH login", not L.crashes(since), str(L.crashes(since))[:400])
    L.quit_voco(); L.sh("pkill -KILL -x voco; true"); time.sleep(1)


def login_start():
    """Settings' switch, the entry it keeps, and what a restart then starts."""
    if not S.voco_pids(): S.native_start(); time.sleep(5)
    had = entry(); L.note("the autostart entry", had[:400] or "none")
    if L.DE in ("sway", "hyprland"):
        L.me("swaymsg exec voco || hyprctl dispatch exec voco"); time.sleep(5); L.q.shot("login-start-by-hand")   # a second start opens the window
        L.press("Settings", 10); time.sleep(3); shown = L.names(); L.q.shot("login-start-settings")
        L.check("on a compositor that runs no startup entries, Settings offers no switch and gives the line to add", "Start VOCO when you sign in" not in shown and ("exec" in shown.lower()), shown[-900:]); L.q.chord("esc"); time.sleep(1)
        return
    L.launch(); time.sleep(4); ok = L.press("Settings", 15); time.sleep(3); L.q.shot("settings")
    off = ok and L.press("Start VOCO when you sign in", 15); time.sleep(2.5)
    gone = not entry(); c = L.config() or {}
    L.check("turning Start at login off removes the autostart entry and saves the choice", bool(off) and gone and c.get("startAtLogin") is False, f"pressed={bool(off)} entry gone={gone} startAtLogin={c.get('startAtLogin')!r}; window: {L.names()[-300:]!r}")
    L.q.chord("esc"); time.sleep(1)
    if P_.get("restarts", True) and off:
        L.restart(); time.sleep(25); pids = S.voco_pids()
        L.check("with Start at login off, a restart starts no VOCO", not pids and not entry(), f"pids={pids} entry={entry()[:80]!r}")
        if not pids: L.launch(seconds=40); L.ready(90); time.sleep(6)
        else: L.launch(); time.sleep(4)
    else: L.launch(); time.sleep(4)
    ok = L.press("Settings", 15); time.sleep(3); on = ok and L.press("Start VOCO when you sign in", 15); time.sleep(2.5); now = entry(); c = L.config() or {}
    L.check("turning Start at login on writes the autostart entry again", bool(on) and "Exec=voco" in now and "TryExec=voco" in now and c.get("startAtLogin") is not False, f"pressed={bool(on)} startAtLogin={c.get('startAtLogin')!r} entry={now[:200]!r}")
    L.q.chord("esc"); time.sleep(1)
    if not now: L.fresh_voco(wipe=False); time.sleep(4)   # put the computer back as it was for what follows


def before_setup():
    """A VOCO whose setup isn't finished keeps no autostart entry, removes one it finds, and a restart starts nothing."""
    L.quit_voco(); time.sleep(1); L.me(f"mkdir -p /tmp/voco-keep && cp -a {L.CONFIG_DIR}/. /tmp/voco-keep/ && rm -rf {L.CONFIG_DIR}/config.json {L.CONFIG_DIR}/config.json.last")
    planted = bool(entry())
    S.native_start(); time.sleep(8); L.q.shot("before-setup"); gone = not entry(); shown = L.names()[:300]
    L.check("with setup unfinished, VOCO keeps no autostart entry, and removes the one it finds", gone, f"an entry was there before={planted}; gone after VOCO started={gone}; window shows {shown!r}; config={str(L.config())[:200]}")
    by_hand = L.DE in ("sway", "hyprland")   # there the compositor's own configuration starts VOCO, whatever the entry says
    if P_.get("restarts", True) and not by_hand:
        L.restart(); time.sleep(25); pids = S.voco_pids()
        L.check("with setup unfinished, a restart starts no VOCO", not pids, f"pids={pids} entry={entry()[:80]!r}")
    L.quit_voco(); time.sleep(1); L.me(f"cp -a /tmp/voco-keep/. {L.CONFIG_DIR}/ 2>/dev/null; true")
    if not (L.config() or {}).get("onboardingCompleted"): L.seed_config()
    S.native_start(); time.sleep(6); back = entry()
    L.check("with setup finished again, VOCO writes the entry at its next start", "Exec=voco" in back, back[:120])
    if P_.get("restarts", True) and not by_hand:
        L.restart(); pid = L.ready(120); time.sleep(8); S.watch_start()
        L.check("and the next restart starts VOCO once, in the tray", bool(pid) and len(S.voco_pids()) == 1, f"pids={S.voco_pids()}")


P_ = {}
def run(P):
    P_.clear(); P_.update(P)
    S.prepare()
    ssh_toggle()
    if P.get("ssh_start", True): ssh_start()
    if not L.SNAP: login_start()
    if P.get("before_setup", True): before_setup()
    if not S.voco_pids(): S.native_start()
    S.at_rest()
