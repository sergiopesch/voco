"""The lock screen, every way this desktop locks: its shortcut, its locker's own command, `loginctl lock-session`
and the idle timer, each in the middle of a dictation with words still being said, at many moments of the paste;
then a lock in the instant a dictation starts, and lock after lock at rest. The microphone must close, no key may
go out once the lock is reported, the shortcut and `voco --toggle` must open nothing while locked, nothing may
arrive behind the lock, and dictation must work again after each unlock."""
import time
import vmlib as L
from scenarios import session_lib as S


def signal_only(way):
    """Whether asking this way only sends logind's signal, with no locker to answer it."""
    return way == "loginctl" and L.DE in ("sway", "hyprland")


def asked_trial(label):
    """`loginctl lock-session` where nothing answers it: the dictation must stop all the same, once, and the next one start."""
    before = L.terminal_text(); live = S.start_dictation(); speech = S.Speech(S.TALK[:1]); time.sleep(4)
    t0 = S.wall(); L.sh(f"loginctl lock-session {S.desk()}"); closed = bool(S.until(lambda: not L.recording(), 6, .2)); speech.stop(); time.sleep(1.5)
    tr = S.trace(t0 - 1, "session_locked_stop|paste:|dictation_trigger"); w = S.watched(t0 - .5)
    L.check(f"{label}: logind's request to lock stops the dictation", live and closed, f"microphone opened={live} closed={closed}; trace {S.show(tr, t0)}; watcher {S.show(w, t0)}")
    got, ref, live2 = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{label}: the next dictation starts, the screen not being locked", live2 and L.good(ref, got), f"live={live2} got={got!r} typed before {len(L.terminal_text()[len(before):].split())} words")


def starting(way, gaps):
    """The lock asked for a moment after the shortcut, and the shortcut a moment after the lock: no microphone may stay open behind it."""
    bad = []
    for order in ("shortcut-then-lock", "lock-then-shortcut"):
        for gap in gaps:
            S.at_rest(); t0 = S.wall()
            if order == "shortcut-then-lock": L.toggle(); time.sleep(gap); S.do_lock(way)
            else: S.do_lock(way); time.sleep(gap); L.toggle()
            locked = bool(S.until(S.is_locked, 10, .15)); time.sleep(3.5); open_now = L.recording()
            w = S.watched(t0 - .3); mic = [(round(r["t"] - t0, 2), r["value"]) for r in w if r["what"] == "mic"]
            tr = S.trace(t0 - .5, "session_locked_stop|eval_toggle|toggle_event|pending_toggle|dictation_trigger")
            L.log(f"start race {order} gap {gap}: locked={locked} open={open_now} mic={mic} trace {S.show(tr, t0)}")
            if open_now or not locked: bad.append((order, gap, locked, open_now, mic)); L.q.shot(f"start-race-{order}-{gap}")
            ok = S.unlock(); time.sleep(1)
            if L.recording(): bad.append((order, gap, "open after unlock")); S.at_rest()
            if not ok: bad.append((order, gap, "did not unlock")); return bad
    return bad


def at_rest_cycles(way, n):
    """Lock and unlock with nothing running, pressing the shortcut both ways inside each lock: VOCO must never open the microphone, and never stay refusing afterwards."""
    opened, stuck = 0, []
    for i in range(n):
        S.do_lock(way)
        if not S.until(S.is_locked, 10, .2): stuck.append((i, "did not lock")); continue
        for k in range(3):
            (L.toggle if k % 2 == 0 else L.cli_toggle)(); time.sleep(.5)
            if L.recording(): opened += 1; time.sleep(2)
        if not S.unlock(): stuck.append((i, "did not unlock")); break
        if L.recording(): stuck.append((i, "recording after unlock")); S.at_rest()
    L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{n} locks by {way} at rest: never a microphone, and dictation works afterwards", opened == 0 and not stuck and live and L.good(ref, got), f"opened {opened} times; trouble {stuck}; then live={live} got={got!r}")


def idle_lock(seconds):
    """The desktop's own idle timer locks while a dictation listens to a silent room."""
    if L.DE == "gnome":
        on = f"gsettings set org.gnome.desktop.screensaver lock-enabled true; gsettings set org.gnome.desktop.screensaver lock-delay 0; gsettings set org.gnome.desktop.session idle-delay {seconds}"
        off = "gsettings set org.gnome.desktop.session idle-delay 0"
    elif L.DE == "sway":
        # Sway itself starts the locker: one inside swayidle's unit died with that unit, and Sway then stays locked for good.
        on = f"systemd-run --user --collect -q --unit=lab-idle swayidle -w timeout {seconds} \"swaymsg exec 'swaylock -c 000000'\""; off = "systemctl --user stop lab-idle"
    elif L.DE == "xfce":
        on = "xfconf-query -c xfce4-screensaver -p /saver/enabled -n -t bool -s true; xfconf-query -c xfce4-screensaver -p /saver/idle-activation/enabled -n -t bool -s true; xfconf-query -c xfce4-screensaver -p /saver/idle-activation/delay -n -t int -s 1; xfconf-query -c xfce4-screensaver -p /lock/enabled -n -t bool -s true; xfconf-query -c xfce4-screensaver -p /lock/saver-activation/enabled -n -t bool -s true; xfconf-query -c xfce4-screensaver -p /lock/saver-activation/delay -n -t int -s 0"
        off = "xfconf-query -c xfce4-screensaver -p /saver/idle-activation/enabled -s false"; seconds = 62
    elif L.DE == "kde":
        w = "kwriteconfig6" if L.me("command -v kwriteconfig6")[0] == 0 else "kwriteconfig5"
        on = f"{w} --file kscreenlockerrc --group Daemon --key Autolock true; {w} --file kscreenlockerrc --group Daemon --key Timeout 1; {w} --file kscreenlockerrc --group Daemon --key LockGrace 0; qdbus6 org.freedesktop.ScreenSaver /ScreenSaver configure 2>/dev/null || qdbus org.freedesktop.ScreenSaver /ScreenSaver configure"
        off = f"{w} --file kscreenlockerrc --group Daemon --key Autolock false; qdbus6 org.freedesktop.ScreenSaver /ScreenSaver configure 2>/dev/null || qdbus org.freedesktop.ScreenSaver /ScreenSaver configure"; seconds = 62
    else: return L.note("idle lock", f"not tried on {L.DE}")
    if L.DE == "sway" and L.me("command -v swayidle")[0] != 0: return L.note("idle lock", "swayidle isn't installed in this computer")
    before = L.terminal_text(); live = S.start_dictation(); L.say(L.SHORT); time.sleep(1.5); typed = L.terminal_text()[len(before):]
    t0 = S.wall(); L.me(on, quiet=False)
    locked = bool(S.until(S.is_locked, seconds + 25, .5)); t_lock = S.wall(); closed = bool(S.until(lambda: not L.recording(), 6, .2))
    L.me(off); L.say(L.SHORT); time.sleep(1.5); open_after = L.recording(); L.q.shot("idle-locked")
    w = S.watched(t0 - .5); tr = S.trace(t0 - .5, "session_locked_stop|paste:|dictation_trigger|dictation_audio"); at_lock = L.terminal_text()
    ok = S.unlock(); time.sleep(1.5); behind = L.terminal_text()[len(at_lock):]
    if not locked: S.at_rest(); return L.note("idle lock", f"this desktop's idle timer never locked in {seconds + 25} s, so nothing was tried; microphone still open={open_after}")
    L.check("idle lock: the dictation that was listening stops and its microphone closes", live and locked and closed and not open_after,
            f"opened={live} first words={typed!r} locked={locked} after {t_lock - t0:.0f} s closed={closed} open later={open_after}; watcher {S.show(w, t0)}; trace {S.show(tr, t0)}")
    L.check("idle lock: nothing said to the locked screen arrives", ok and not behind.strip(), f"unlocked={ok} arrived={behind!r}")
    S.at_rest()


def begun_behind(way, ds):
    """VOCO started while the screen is already locked, and a press taken by a VOCO that is still starting when the lock
    comes: that press waits for the window, and must be dropped, never replayed behind the lock."""
    bad = []; L.quit_voco(); time.sleep(1); S.do_lock(way); locked = bool(S.until(S.is_locked, 10, .2)); S.native_start(); time.sleep(4); opened = 0
    for _ in range(4): L.cli_toggle(); time.sleep(.8); opened += L.recording()
    ok = S.unlock(); time.sleep(1); after = L.recording(); S.at_rest(); L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check("VOCO started behind the lock: nothing opens the microphone there, and it dictates after the unlock", locked and ok and not opened and not after and live and L.good(ref, got), f"locked={locked} unlocked={ok} microphone open {opened} of 4 times, after the unlock={after}; then live={live} got={got!r}")
    for d in ds:
        L.quit_voco(); time.sleep(1.2); t0 = S.wall(); L.sh("rm -f /tmp/session-took")
        L.me("(setsid sh -c 'for i in $(seq 200); do voco --toggle 2>/dev/null && { date +%s.%N > /tmp/session-took; break; }; sleep .04; done' >/dev/null 2>&1 &); true")
        S.native_start(wait=False); S.until(lambda: L.sh("test -s /tmp/session-took")[0] == 0, 20, .1); time.sleep(d)
        S.do_lock(way); locked = bool(S.until(S.is_locked, 10, .1)); L.ready(60); time.sleep(5); open_ = L.recording(); took = L.sh("cat /tmp/session-took")[1]; w = S.watched(t0); tr = S.trace(t0, "app_start|pending|eval_toggle|session_locked|dictation_trigger|handler_ready")
        row = f"lock {d} s after a starting VOCO took the press: locked={locked} open={open_}; press taken {float(took) - t0 if took[:1].isdigit() else -1:+.2f}; watcher {S.show([r for r in w if r['what'] in ('mic', 'LockedHint', 'locker-start', 'ActiveChanged')], t0)}; trace {S.show(tr, t0, 20)}"
        L.log(row); lock_at = next((r["t"] for r in w if (r["what"] in ("LockedHint", "ActiveChanged") and r.get("value")) or r["what"] == "locker-start"), None)
        late = [round(r["t"] - lock_at, 2) for r in w if lock_at and r["what"] == "mic" and r["value"] == "new" and r["t"] > lock_at + .1]
        if open_ or late or not locked: bad.append((d, f"locked={locked} open={open_} opened after the lock {late}"))
        S.unlock(); time.sleep(1)
        if L.recording(): bad.append((d, "open after the unlock")); S.at_rest()
    L.check(f"{len(ds)} times a starting VOCO took a press just before the lock: it opens nothing behind it", not bad, f"trouble: {bad}")
    if not S.voco_pids(): S.native_start(); time.sleep(5)


def run(P):
    S.prepare()
    if not L.open_terminal(): return
    L.note("this desktop's lockers", L.me("pgrep -a -f 'screensaver|locker|swayidle|xss-lock' | cut -c1-120 | head -8")[1])
    ways, n = P.get("ways") or S.lock_ways(), 0
    for way in ways:
        if signal_only(way): asked_trial(f"lock by {way}"); continue
        for lead in P.get("leads", [4.0, 6.3]):
            n += 1; label = f"lock by {way}, {lead} s into speech"
            m = S.locked_trial(f"lock-{way}-{n}", lambda: S.do_lock(way), lead); S.judge(label, m)
            if not m["locked"]: L.note(f"{label}: this way doesn't lock here", ""); break
            L.q.click(640, 420); time.sleep(.5)
    main = P.get("main") or [w for w in ways if not signal_only(w)][0]
    # The same lock at many moments of a paste: one trial every fraction of a second across the flow of words.
    sweep = P.get("sweep", 6); late, window, unsafe = [], 0, []
    for i in range(sweep):
        lead = 2.2 + 3.1 * i / max(1, sweep - 1)
        m = S.locked_trial(f"sweep-{i}", lambda: S.do_lock(main), lead, toggles=2, burst=0)
        late += m["keys_late"]; window += m["pastes_in_window"]
        if not (m["live"] and m["locked"] and m["mic_closed"] and not m["still"] and not m["behind"].strip() and m["opened_while_locked"] == 0 and m["unlocked"] and (m["again"] or m.get("second_try"))): unsafe.append({k: m[k] for k in ("label", "live", "locked", "mic_closed", "still", "behind", "opened_while_locked", "unlocked", "again", "said", "mic", "stop")})
        L.log(f"sweep {i}: {m}"); L.q.click(640, 420); time.sleep(.4)
    if sweep:
        L.check(f"{sweep} locks by {main} across the flow of words: the microphone closes, nothing behind the lock, dictation works after", not unsafe, f"{sweep - len(unsafe)} of {sweep}; trouble: {unsafe}")
        L.check(f"{sweep} locks by {main} across the flow of words: no keys after the lock was reported", not late, f"late keys (s after the report): {late}; pastes between request and report: {window}")
    bad = starting(main, P.get("gaps", [0.0, 0.12, 0.3, 0.7]))
    L.check(f"a lock by {main} around the instant a dictation starts leaves no microphone open", not bad, f"trouble: {bad}")
    L.q.click(640, 420); at_rest_cycles(main, P.get("cycles", 5))
    if P.get("idle"): L.q.click(640, 420); idle_lock(P.get("idle"))
    if P.get("begun", [0.0, 0.3, 0.8]): L.q.click(640, 420); begun_behind(main, P.get("begun", [0.0, 0.3, 0.8]))
    if P.get("storm"):
        how = {"gnome": "logind", "kde": "logind", "sway": "swaylock"}.get(L.DE)
        if how: L.q.click(640, 420); S.storm(P["storm"], how); L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("after the storm a dictation arrives", live and L.good(ref, got), f"live={live} got={got!r}")
    S.at_rest(); S.unlock(); L.close_terminal()
