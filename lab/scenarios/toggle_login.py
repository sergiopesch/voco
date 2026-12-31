"""The shortcut pressed right after signing in, while VOCO is still being started by the desktop: the computer is
restarted for real each time. A press VOCO took must start a dictation, a pair must leave the microphone closed,
and VOCO must dictate afterwards. Last, the computer is restarted in the middle of a dictation: what was said
must be typed or kept in Review."""
import json, subprocess, time
import vmlib as L
from scenarios import toggle_lib as T

JOURNAL = f"{L.STATE_DIR}/crash-recovery"


def review():
    out = L.me(f"cat {JOURNAL}/recovered.json 2>/dev/null")[1]
    try: data = json.loads(out)
    except ValueError: return 0
    return len(data) if isinstance(data, list) else 0


def sign_in():
    """Restarts the computer and returns as soon as VOCO's process exists in the new session (automatic login)."""
    if L.sh("systemctl reboot")[0] == 124: L.q.q("system_reset")
    for u in ("root", "tester"): subprocess.run(L.SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    time.sleep(8); L.up()
    return L.wait("VOCO after signing in", L.voco_pid, 240, .2)


def desktop_up():
    L.wait("the desktop", lambda: L.me(f"pgrep -x {L.UP}")[0] == 0 and L.me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0, 150, 2)


def pressed_at_login(P):
    rows, lost, open_mic = [], [], []
    for k, delay in P.get("logins", [(1, 0.3), (2, 0.3), (1, 2.5), (2, 2.5)]):
        m = T.mark(); pid = sign_in()
        if not pid: L.check("VOCO starts when the person signs in", False, L.voco_log(15)); desktop_up(); continue
        time.sleep(delay)
        for i in range(k):
            T.press()
            if i < k - 1: time.sleep(.35)
        desktop_up(); L.ready(120); ev = T.quiet(m, 4.0, 60); time.sleep(6); ev = T.events(m)
        if not T.tracing():
            L.note(f"sign-in, {k} presses {delay} s after VOCO appeared: this session started VOCO without its trace, so only the microphone is read", f"listening={L.recording()}")
            if L.recording(): T.press(); time.sleep(4)
            if L.DE == "gnome": L.q.chord("esc"); time.sleep(1)
            continue
        last = max((i for i, (e, _, _) in enumerate(ev) if e == "app_start"), default=0); ev = ev[last:]; c = T.tally(ev); rec = L.recording()
        first = next((t for e, _, t in ev if e in ("hotkey_event_received_global_shortcut", "hotkey_event_received_evdev", "socket_toggle_received", "bus_toggle_received", "eval_toggle_entered")), None)
        ready = next((t for e, _, t in ev if e == "frontend_hotkey_handler_ready"), None)
        handed = c["entered"] - c["debounced"] - c["locked"] - c["panel-muted"] - c["ibus-muted"]
        r = dict(k=k, delay=delay, reached=T.reached(c), handed=handed, first_ms=first, ready_ms=ready, buffered=c["buffered"], replayed=c["replayed"], emitted=c["emitted"],
                 renderer=c["renderer"], starts=c["starts"], listening=rec, trace=T.line(c))
        rows.append(r); L.q.shot(f"login-{k}-{delay}")
        want = handed % 2 == 1
        if T.unhanded(c) or c["emitted"] > c["renderer"] or (want and not rec): lost.append(r)
        if rec and not want: open_mic.append(r)
        if rec:
            T.press(); closed = bool(L.wait("the microphone to close", lambda: not L.recording(), 15, .5))
            if not closed: lost.append({**r, "next_press": "did not stop it"})
        if L.DE == "gnome": L.q.chord("esc"); time.sleep(1)   # leave GNOME's start-up overview
    L.check("a press VOCO took right after sign-in starts a dictation, never vanishes", not lost, f"{len(lost)} of {len(rows)}: {lost}")
    L.check("two presses right after sign-in (start, stop) leave the microphone closed", not open_mic, f"{open_mic}")
    L.note("presses after sign-in: (pressed, s after VOCO's process appeared, reached VOCO, first press at ms of VOCO's life, window ready at ms, kept for the window, replayed, starts, listening)",
           [(r["k"], r["delay"], r["reached"], r["first_ms"], r["ready_ms"], r["buffered"], r["replayed"], r["starts"], int(r["listening"])) for r in rows])


def restart_mid_dictation(P):
    """The computer restarted while a dictation runs, as a person who shuts the laptop down mid-sentence."""
    if not L.open_terminal(): return
    r0 = review(); before = L.terminal_text(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2))
    L.play(L.clip(L.LONGER[0])); time.sleep(9); typed = len(L.words(T.new_text(before))); said = round(len(L.words(L.reference(L.LONGER))) * 9 / 14.5)
    pid = sign_in(); desktop_up(); L.ready(120); time.sleep(10); r1 = review(); rec = L.recording()
    L.check("after a restart in the middle of a dictation VOCO runs and the microphone is closed", bool(pid) and not rec, f"pid={pid} recording={rec}")
    L.note("restart in the middle of a dictation", f"started={live}; typed {typed} of about {said} words said; Review entries before {r0}, after {r1}")
    if L.DE == "gnome": L.q.chord("esc"); time.sleep(1)


def run(P):
    if not T.trace_on(): return
    since = L.now()
    pressed_at_login(P)
    if P.get("mid_dictation", True): restart_mid_dictation(P)
    if L.recording(): T.press(); time.sleep(4)
    who = T.people()
    L.check("sign-in: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1, who)
    new = [c for c in L.crashes(since) if "voco" in c.lower()]
    L.check("sign-in: VOCO didn't crash", not new, new)
    if L.open_terminal(): T.one_dictation("sign-in: the next dictation is whole"); L.close_terminal()
