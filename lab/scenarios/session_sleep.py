"""Sleep and wake, as a laptop lid does (`systemctl suspend`, then the machine's wake-up): at rest, several
times, and in the middle of a dictation. Afterwards the shortcut must still start a dictation and its words
arrive, no microphone stream may be left open, and a dictation that slept either goes on or has stopped: VOCO
must not sit listening while nothing is recognized."""
import subprocess, time
import vmlib as L
from scenarios import session_lib as S


def status():
    try: return L.q.q("query-status")["status"]
    except Exception as e: return f"? {e}"


def sleep_and_wake(seconds=6):
    """Puts the computer to sleep and wakes it. Returns how long it slept, or None when it never slept."""
    L.sh("systemd-run -q --collect --on-active=1 --timer-property=AccuracySec=100ms systemctl suspend", timeout=20)
    if not S.until(lambda: status() == "suspended", 45, .5): return None
    time.sleep(seconds); L.q.q("system_wakeup"); S.until(lambda: status() == "running", 30, .5)
    for u in ("root", "tester"): subprocess.run(L.SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    time.sleep(3); L.up(180); time.sleep(4); return seconds


def awake(label):
    """After a wake: unlock if the desktop locked, and say what state VOCO is in."""
    L.q.shot(f"{label}-woke"); locked = S.is_locked()
    if locked: S.unlock(); time.sleep(1)
    return locked


def run(P):
    S.prepare()
    if not L.open_terminal(): return
    pid = L.voco_pid(); L.q.click(640, 420)
    # 1. Asleep and awake at rest.
    t0 = S.wall(); slept = sleep_and_wake(P.get("seconds", 6))
    if slept is None:
        L.note("sleep", f"this computer didn't go to sleep (the machine reports {status()!r}), so nothing about sleep was tried: " + L.sh("journalctl -b --no-pager -u systemd-suspend -u systemd-logind | tail -8 | cut -c1-200; cat /sys/power/state")[1])
        L.close_terminal(); return
    locked = awake("rest"); w = S.watched(t0)
    L.note("after a sleep at rest", f"the desktop had locked={locked}; watcher {S.show(w, t0)}")
    L.q.click(640, 420); time.sleep(.6); got, ref, live = L.dictate(L.terminal_text, L.SHORT); first = live and L.good(ref, got)
    if not first: L.q.shot("rest-first-try"); S.at_rest(); L.q.click(640, 420); got2, ref, live2 = L.dictate(L.terminal_text, L.SHORT)
    L.check("after a sleep at rest: the same VOCO runs, at rest, and the first dictation arrives", L.voco_pid() == pid and first, f"pid {pid} -> {L.voco_pid()}; first try live={live} got={got!r}" + ("" if first else f"; second try live={live2} got={got2!r}"))

    # 2. Asleep in the middle of a dictation.
    before = L.terminal_text(); live = S.start_dictation(); speech = S.Speech(S.TALK[:1]); time.sleep(5); mid = L.terminal_text()[len(before):]
    t0 = S.wall(); slept = sleep_and_wake(P.get("seconds", 6)); speech.stop()
    locked = awake("mid") if slept else False; time.sleep(2)
    listening = L.recording(); woke = L.terminal_text(); w = S.watched(t0); tr = S.trace(t0 - 1, "session_locked|dictation_trigger|dictation_interrupted|dictation_capture|dictation_recording_stopped|dictation_audio_teardown|paste:|dictation_desktop_remainder")
    L.log(f"mid-dictation sleep: watcher {S.show(w, t0)}"); L.log(f"mid-dictation sleep: trace {S.show(tr, t0, 60)}")
    if listening:
        # It still listens: then it must hear. Say something, stop, and the words must arrive.
        L.q.click(640, 420); time.sleep(.5); L.say(L.LONGER); time.sleep(1); L.toggle(); closed = bool(S.until(lambda: not L.recording(), 8, .3))
        said = L.settle(L.terminal_text, woke)[len(woke):]; heard = L.wer(L.reference(L.LONGER), said) <= .5
        L.check("a dictation that slept and still listens does hear, and stops when asked", heard and closed, f"slept {slept} s; desktop locked={locked}; after waking it heard {said!r}; microphone closed after the stop={closed}")
    else:
        L.check("a dictation that slept has stopped and closed its microphone", live and slept is not None, f"listening before={live} typed before the sleep={mid!r}; desktop locked={locked}; VOCO said: {[r[2] for r in tr][-8:]}")
    S.at_rest(); time.sleep(1); streams = L.me("pactl list source-outputs short 2>/dev/null")[1]
    L.check("no microphone stream is left after the sleep", not streams.strip(), streams[:300])
    L.q.click(640, 420); time.sleep(.6); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check("after a sleep mid-dictation: the next dictation arrives", live and L.good(ref, got), f"live={live} got={got!r}")

    # 3. Several sleeps in a row at rest, the shortcut pressed straight after each wake.
    n = P.get("times", 3); bad = []
    for i in range(n):
        if sleep_and_wake(3) is None: bad.append((i, "did not sleep")); break
        awake(f"again-{i}"); L.q.click(640, 420); time.sleep(.4); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
        if not (live and L.good(ref, got)): bad.append((i, live, got)); S.at_rest()
    L.check(f"{n} more sleeps: a dictation arrives straight after each wake", not bad and L.voco_pid() == pid, f"trouble: {bad}; pid {pid} -> {L.voco_pid()}")
    S.at_rest(); L.close_terminal()
