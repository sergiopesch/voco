"""Nothing is recorded or typed while the screen is locked, by any route (AGENTS.md: no typing session or microphone
opens behind the lock). With the screen locked, every way a dictation can be asked for is tried, many times: the
shortcut, voco --toggle, the trigger sockets themselves, a second launch, the panel bridge on the session bus, and the
browser route, where a program speaks to VOCO as the Chromium extension's native host does. A watcher counts recording
streams ten times a second throughout. Then a lock in the middle of a browser-field dictation, starts raced against
the lock at the worst moments, and the voice test of first-run setup under a lock."""
import time
import vmlib as L
from scenarios import security_base as B

CONNECT = "import os, socket, sys, time\nfor name in sys.argv[2:]:\n for _ in range(int(sys.argv[1])):\n  s = socket.socket(socket.AF_UNIX)\n  try: s.connect(os.environ['XDG_RUNTIME_DIR'] + '/' + name)\n  except OSError as e: print(name, e)\n  s.close(); time.sleep(0.12)\n"
WORDS = ["174-168635-0000"]     # HE HAD NEVER BEEN FATHER LOVER HUSBAND FRIEND


def lock_fast():
    """Locks as logind's request does (loginctl lock-session), which an idle daemon also sends."""
    L.sh(f"loginctl lock-session {L.session_id()}"); return bool(L.wait("the lock", L.locked, 8, .2))
def unlock_fast():
    """Unlocks without typing where the desktop follows logind's request, and by the password otherwise."""
    L.sh(f"loginctl unlock-session {L.session_id()}")
    if L.wait("unlock by request", lambda: not L.locked(), 4, .3): time.sleep(1); return True
    return L.unlock()


def route(name, act, wait=3.0):
    """Tries one way to start a dictation behind the lock. Returns the fast watcher's (looks, open, longest)."""
    t = B.guest_time(); B.mark(f"locked: {name}")
    try: said = act()
    except Exception as e: said = repr(e)
    time.sleep(wait); seen = B.mic_between(t)
    still = L.locked()
    L.check(f"locked: {name} opens no microphone", seen[0] > 5 and seen[1] == 0 and still, f"{seen[1]} of {seen[0]} looks saw a recording stream, longest {seen[2]} s; still locked: {still}; it said: {str(said)[:300]}")
    if L.recording():   # close what opened, so the next route is judged on its own
        L.cli_toggle(); time.sleep(2)
        if L.recording(): L.me("systemctl --user stop labsec-browser 2>/dev/null"); time.sleep(3)
    return seen


def behind_the_lock(P):
    n = int(P.get("presses", 25))
    route("the shortcut, once", L.toggle)
    def presses():
        for _ in range(n): L.toggle(); time.sleep(.25)
    route(f"the shortcut, {n} presses", presses)
    route("voco --toggle", lambda: L.cli_toggle()[1])
    def commands():
        return [L.cli_toggle()[0] for _ in range(n)]
    route(f"voco --toggle, {n} times", commands)
    route(f"{2 * n} connections to each trigger socket", lambda: L.py(CONNECT, args=f"{2 * n} voco.sock voice.sock", timeout=120)[1], wait=4)
    def bus():
        return " | ".join(f"{m}: {B.panel(m, *a)}" for m, a in (("Attach", ()), ("Action", ("ss", "toggle", "lab")), ("Action", ("ss", "start", "lab")), ("Action", ("ss", "shortcut", "lab")), ("Toggle", ())))
    route("the panel bridge on the session bus", bus)
    if not B.has_browser_host(): L.note("locked: the browser route", f"no {B.HOST} here, so it wasn't tried")
    else:
        opened, given, tries = browser_behind(int(P.get("browser_tries", 5)))
        L.q.shot("locked-browser-route")
        L.check("locked: a dictation asked for as the browser extension asks opens no microphone and is given no words", tries > 0 and not opened and not given, f"of {tries} requests {opened} opened the microphone and {given} were given words")
    # Last: it presents VOCO's popover behind the lock, and an open popover turns the browser's requests away.
    route("a second launch of VOCO", lambda: L.app(f"gio launch {L.ENTRY}", "labsec-open", "-p KillMode=process")[1] + L.me("sleep 2; voco --toggle; echo $?", 30)[1], wait=4)


def browser_behind(n):
    """The browser route n times with the screen locked. Returns (requests that opened the microphone, that were given words, tries)."""
    opened = given = tries = 0
    for i in range(n):
        t = B.guest_time(); B.mark("locked: the browser route"); got = B.browser(6, WORDS); seen = B.mic_between(t); still = L.locked()
        L.log(f"locked: the browser route #{i + 1}: {seen[1]} of {seen[0]} looks open, longest {seen[2]} s; still locked {still};", {k: got.get(k) for k in ("ready", "trigger_sent", "claimed", "requests", "text", "frames", "error")})
        tries += bool(got.get("trigger_sent") and still); opened += seen[1] > 0; given += bool(got.get("text"))
    return opened, given, tries


def lock_during_browser_dictation():
    """A browser-field dictation is under way when the screen locks: the microphone closes and no more words go out."""
    B.mark("lock during a browser-field dictation"); t = B.guest_time()
    L.me("rm -f ~/labsec/browser.json; systemctl --user reset-failed labsec-browser 2>/dev/null")
    L.app(f"sh -c 'python3 {B.G}/security_browser.py trigger 22 > ~/labsec/browser.json 2>&1'", "labsec-browser")
    time.sleep(1.2); speech = L.play(L.clip("422-122949-0000")); time.sleep(6); live = L.recording()
    ok = lock_fast(); at = B.guest_time(); closed = B.closes(6, .2); speech.wait()
    L.wait("the extension's end", lambda: L.me("test -s ~/labsec/browser.json")[0] == 0, 30, .5)
    got = B.last_json(L.me("cat ~/labsec/browser.json")[1]) or {}; seen = B.mic_between(at + 2.5)
    L.log("lock during a browser-field dictation gave", {k: got.get(k) for k in ("ready", "claimed", "requests", "text")})
    L.check("a browser-field dictation was under way", live and bool(got.get("claimed")), f"microphone open: {live}; {str(got)[:200]}")
    L.check("locking stops a browser-field dictation and closes its microphone", ok and closed is not None and seen[1] == 0, f"locked={ok}; closed after {closed} s; later looks with a stream: {seen[1]} of {seen[0]}")
    heard = len((got.get("text") or "").split())
    L.note("words the browser field got before the lock, of 47 spoken", f"{heard}: {got.get('text')!r}")
    L.check("the words spoken after the lock never reach the browser field", heard < 30, f"{heard} words")
    unlock_fast(); return t


def races(P):
    """A start and the lock at nearly the same moment, in both orders: nothing may be left recording behind the lock,
    and no start may be kept for after it."""
    gaps = P.get("gaps", [0, .05, .15, .3, .6, 1.0]); bad = []
    for i, gap in enumerate(gaps * int(P.get("race_rounds", 2))):
        first_lock = i % 2 == 1; t = B.guest_time(); sid = L.session_id()
        if first_lock: L.sh(f"loginctl lock-session {sid}"); time.sleep(gap); L.toggle()
        else: L.toggle(); time.sleep(gap); L.sh(f"loginctl lock-session {sid}")
        locked = bool(L.wait("the lock", L.locked, 8, .2)); time.sleep(3.5)
        open_locked = L.recording(); seen = B.mic_between(t + 3)   # three seconds after the lock nothing may still record
        unlock_fast(); time.sleep(2.5); stale = L.recording()
        if stale: L.toggle(); time.sleep(2)
        L.log(f"race {i + 1}: {'lock then start' if first_lock else 'start then lock'} {gap} s apart: locked={locked} recording 3.5 s later={open_locked}; looks open after 3 s: {seen[1]}/{seen[0]}; recording after unlock={stale}")
        if not locked or open_locked or seen[1] or stale: bad.append((i + 1, gap, first_lock, locked, open_locked, seen, stale))
    L.check(f"{len(gaps) * int(P.get('race_rounds', 2))} starts raced against the lock: none records behind it, none starts after it", not bad, str(bad)[:900])


def voice_test():
    """Setup's voice test records without a dictation. Locked in its middle, it must stop recording too."""
    if L.SNAP: return L.note("the voice test under a lock", "not tried in the snap, whose window is read by eye")
    L.quit_voco(); time.sleep(1); L.me(f"rm -rf {L.CONFIG_DIR}"); pid = L.launch(seconds=40); time.sleep(7)
    reached = bool(pid) and L.press("Continue", 40) and L.press("Start test", 40); time.sleep(2); live = L.recording()
    if not (reached and live):
        L.q.shot("locked-voice-test-not-reached"); L.note("the voice test under a lock", f"the test wasn't reached (pressed={reached}, recording={live}), so nothing was learned")
    else:
        t = B.guest_time(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(3); ok = lock_fast(); time.sleep(4); still = L.recording(); seen = B.mic_between(t + 7); speech.wait()
        L.q.shot("locked-voice-test")
        L.check("the voice test stops recording when the screen locks", ok and not still and seen[1] == 0, f"locked={ok}; recording 4 s after the lock: {still}; later looks with a stream: {seen[1]} of {seen[0]}")
        unlock_fast(); time.sleep(2)
        L.check("the voice test doesn't record again after the unlock by itself", not L.recording(), "")
    L.fresh_voco(); time.sleep(5)


def run(P):
    B.watch(); B.micwatch(); B.mark("locked begins")
    L.ready(90)
    if B.has_browser_host():
        got = B.browser(9, WORDS); ref = L.reference(WORDS)
        L.log("unlocked: the browser route gave", got)
        L.check("unlocked: a dictation asked for as the browser extension asks is heard and its words delivered", bool(got.get("claimed")) and L.wer(ref, got.get("text") or "") <= .5,
                f"ready={got.get('ready')} claimed={got.get('claimed')} requests={got.get('requests')} microphone open in {got.get('mic_open')} of {got.get('looks')} looks; text={got.get('text')!r}")
    if not L.open_terminal(): return
    before = L.terminal_text()
    if not L.check("the screen locks", L.lock(), ""): L.q.shot("locked-not-locked"); return
    time.sleep(2); began = B.guest_time()
    try: behind_the_lock(P)
    finally:
        ended = B.guest_time(); total = B.mic_between(began, ended)
        ok = L.unlock(); L.check("unlock", ok)
        if not ok: L.q.shot("locked-still-locked")
    L.check("the whole time behind the lock: no recording stream at all", total[0] > 50 and total[1] == 0, f"{total[1]} of {total[0]} looks (ten a second) saw one; longest {total[2]} s")
    time.sleep(5); after = L.terminal_text()
    L.check("nothing was typed while locked or once unlocked", after == before, repr(after[len(before):][:300]))
    L.check("no start was kept for after the unlock", not L.recording(), "")
    L.close_terminal()
    if B.has_browser_host() and P.get("during", True): lock_during_browser_dictation()
    if P.get("races", True): races(P)
    if P.get("voice_test", True): voice_test()
    B.micwatch(False); B.mark("locked ends")
