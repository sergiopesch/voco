"""First-run setup, interrupted. VOCO is taken back to the day it was installed (no settings, no state) and opened
from the launcher; setup is walked to one of its steps and then cut short: VOCO killed, Quit VOCO from its menu,
Hide to tray, the window closed with Alt+F4, the screen locked, the launcher clicked again. After each: is the
microphone closed, does setup come back, and at which step. Then the voice test with silence, with noise, with no
microphone, with Finish on the heels of Start; each step read as assistive technology reads it and walked with Tab;
setup left open for a while, when no notice may come down over it; and at the end setup is finished for good and a
dictation must arrive.
params: cases (list of [step, cut] pairs; default CASES), parts (default all of PARTS)."""
import random, struct, time, wave
import vmlib as L
from scenarios import ui_common as C

CASES = [("spelling", "kill"), ("listening", "kill"), ("words", "kill"), ("done", "kill"), ("listening", "quit"), ("words", "quit"),
         ("spelling", "hide"), ("tested", "hide"), ("words", "hide"), ("done", "hide"), ("listening", "hide"),
         ("listening", "close"), ("words", "close"), ("listening", "lock"), ("words", "lock"), ("test", "launch again")]


def first_run():
    """VOCO as on the day it was installed, opened from the launcher. Returns which window it shows."""
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); time.sleep(1)
    L.me(f"rm -rf {L.CONFIG_DIR} {L.STATE_DIR}"); L.launch(seconds=40); L.ready(90); time.sleep(6); return C.surface()


def to_step(step):
    """Walks setup from its first screen to a step. Returns whether every press on the way was taken."""
    if step == "spelling": return True
    ok = C.press("Continue"); time.sleep(1.5)
    if step == "test": return ok
    ok = ok and C.press("Start test"); time.sleep(1.5)
    if step == "listening": return ok and L.recording()
    L.play(L.clip(L.LONGER[0])).wait(); time.sleep(.5); ok = ok and C.press("Finish test"); time.sleep(4)
    if step == "tested": return ok
    ok = ok and C.press("Continue"); time.sleep(1.5)
    if step == "words": return ok
    return ok and C.press("Skip for now") and (time.sleep(1.5) or True)


def where(words=None):
    """Which step of setup the window shows, from its words."""
    w = " | ".join(C.texts() if words is None else words)
    for mark, step in (("Your voice, ready", "done"), ("Skip for now", "words"), ("Finish test", "listening"), ("Listening", "listening"), ("VOCO heard you", "tested"), ("Voice test complete", "tested"), ("No speech detected", "tested without speech"),
                       ("icrophone is available", "no microphone"), ("Ready when you are", "test"), ("Test again", "test again"), ("Check desktop setup", "done"), ("Start test", "test")):
        if mark in w: return step
    return "spelling" if "Continue" in w else "?"


def cut(step, how):
    """One interruption. Returns a row for the log: what was shown before, what happened, what is shown after."""
    surf = first_run(); reached = to_step(step); before = where(); mic_before = L.recording(); row = {"step": step, "cut": how, "reached": bool(reached) and surf == "setup", "shown before": before}
    if how == "kill": L.me("pkill -9 -x voco"); time.sleep(4)
    elif how == "quit": row["chosen"] = C.panel_menu("Quit VOCO"); row["gone"] = bool(L.wait("VOCO to quit", lambda: not L.voco_pid(), 10, .5)); time.sleep(2)
    elif how == "hide": row["pressed"] = C.press("Hide to tray"); time.sleep(2); row["hidden"] = C.hidden(); row["refused"] = not row["pressed"]
    elif how == "close": L.q.chord("alt+f4"); time.sleep(2.5); row["hidden"] = C.hidden(); row["runs"] = bool(L.voco_pid()); row["refused"] = not row["hidden"] and row["runs"]
    elif how == "lock": row["locked"] = L.lock(); time.sleep(4); row["microphone open while locked"] = L.recording(); row["unlocked"] = L.unlock(); time.sleep(2)
    elif how == "launch again": C.open_popover("launcher"); time.sleep(3)
    if how == "quit" and not row["gone"]:
        # While the voice test listens the menu's Quit VOCO is greyed out, and the window asks to finish the test first.
        row["refused"] = True; row["window says"] = [w for w in C.texts() if "inish the test" in w]; L.q.chord("esc"); time.sleep(.5)
    time.sleep(1); row["microphone open after"] = L.recording(); row["was open"] = mic_before
    if how == "kill" or not L.voco_pid():
        left = L.me("pgrep -af stream_worker | grep -v pgrep | cut -c1-80")[1]; row["worker left"] = bool(left)
        L.me("pkill -9 -f stream_worker.py; true"); L.launch(seconds=40); L.ready(90); time.sleep(6)
    elif C.hidden(): C.open_popover("launcher"); time.sleep(3.5)
    words = C.texts(); row["window after"] = C.surface(); row["shown after"] = where(words); row["config"] = (L.config() or {}).get("onboardingCompleted")
    if row["window after"] != "setup" or row["microphone open after"]: C.shot(f"setup-{step}-{how}"); L.log("after", step, how, ":", words[:14])
    # Can the person go on from here? The step's own button must be there and take a press.
    go = {"spelling": "Continue", "test": "Start test", "tested": "Continue", "tested without speech": "Test again", "test again": "Test again", "no microphone": "Test again", "words": "Skip for now", "done": None, "listening": "Finish test"}.get(row["shown after"])
    row["goes on"] = C.press(go) if go else row["shown after"] == "done"
    time.sleep(1.5)
    if L.recording(): C.press("Finish test"); time.sleep(3)
    return row


def cuts(P):
    rows = []
    for step, how in P.get("cases", CASES):
        try: rows.append(cut(step, how))
        except Exception as e: rows.append({"step": step, "cut": how, "error": repr(e)[:200]}); C.shot(f"setup-{step}-{how}-exception")
        L.log("cut:", rows[-1])
    ran = [r for r in rows if r.get("reached") and not r.get("refused")]
    L.check("setup could be walked to each step before it was cut", all(r.get("reached") for r in rows), [(r["step"], r["cut"], r.get("shown before"), r.get("error")) for r in rows if not r.get("reached")])
    L.note("cuts the window did not take (Hide to tray is off while the test listens; a window that stays at Alt+F4)", [(r["step"], r["cut"], r.get("shown after"), "microphone open" if r.get("microphone open after") else "", r.get("window says", "")) for r in rows if r.get("refused")])
    L.check("after every cut the microphone is closed", not [r for r in ran if r["microphone open after"]], [(r["step"], r["cut"]) for r in ran if r["microphone open after"]])
    L.check("while the screen is locked the voice test's microphone is closed", not [r for r in ran if r.get("microphone open while locked")], [(r["step"], r["cut"]) for r in ran if r.get("microphone open while locked")])
    L.check("after every cut setup comes back, and its step's button takes a press", not [r for r in ran if r["window after"] != "setup" or not r["goes on"]], [(r["step"], r["cut"], r["window after"], r["shown after"], r["goes on"]) for r in ran if r["window after"] != "setup" or not r["goes on"]])
    L.check("a killed or quit VOCO leaves no speech worker behind", not [r for r in ran if r.get("worker left")], [(r["step"], r["cut"]) for r in ran if r.get("worker left")])
    kept = [(r["step"], r["cut"], r["shown after"]) for r in ran if r["cut"] in ("hide", "close", "lock", "launch again")]
    L.check("hidden, closed, locked or launched again, setup is where the person left it", all(a == b or (a == "listening" and b in ("test", "test again", "tested", "tested without speech", "listening")) for a, _, b in kept), kept)
    L.note("where setup begins again after VOCO was killed or quit", [(r["step"], r["cut"], r["shown after"]) for r in ran if r["cut"] in ("kill", "quit")])
    L.check("no cut marks setup as finished", not [r for r in ran if r["config"]], [(r["step"], r["cut"]) for r in ran if r["config"]])


def noise(path, seconds=6):
    r = random.Random(7)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(b"".join(struct.pack("<h", int(r.gauss(0, 2500))) for _ in range(48000 * seconds)))
    return path


def voice_tests(P):
    first_run(); ok = to_step("test"); C.shot("setup-test-ready"); rows = {}
    def one(label, sound=None, wait=5):
        C.press("Start test") or C.press("Test again"); time.sleep(1.5); live = L.recording()
        if sound: L.play(sound).wait()
        else: time.sleep(wait)
        time.sleep(.5); C.shot(f"setup-test-{label}-listening") if label in ("speech", "noise") else None
        C.press("Finish test"); time.sleep(5); words = C.texts(); rows[label] = (live, where(words), [w for w in words if len(w) > 12][:6]); C.shot(f"setup-test-{label}")
        return words
    w = one("silence"); L.check("voice test with silence: it says no speech was heard and offers another try", any("No speech detected" in x for x in w) and C.has("Test again"), rows["silence"])
    w = one("noise", noise(f"{L.W}/noise.wav")); L.note("voice test with noise only", rows["noise"])
    w = one("speech", L.clip(L.LONGER[0])); L.check("voice test with speech: it says the test is complete and shows the words", any("Voice test complete" in x or "VOCO heard you" in x for x in w), rows["speech"])
    # Finish on the heels of Start, five times: the window must end in a state it can leave.
    hasty = []
    for gap in (0, .15, .3, .6, 1.0):
        C.press("Test again") or C.press("Start test"); time.sleep(gap); C.press("Finish test"); time.sleep(4); hasty.append((gap, where(), L.recording()))
    L.check("Finish on the heels of Start: the microphone closes and the test can be run again", all(not m and s in ("tested", "tested without speech", "test", "test again") for _, s, m in hasty), hasty)
    if L.recording(): C.press("Finish test"); time.sleep(3)
    # No microphone at all.
    card = L.me("pactl list cards short | awk '{print $2}' | head -1")[1].strip(); prof = L.me("pactl list cards | grep -m1 'Active Profile' | sed 's/.*Active Profile: //'")[1].strip()
    if card and prof:
        L.me(f"pactl set-card-profile {card} off; sleep 2; pactl list short sources", quiet=False); time.sleep(3)
        try:
            t = C.guest_time(); C.press("Test again") or C.press("Start test"); time.sleep(5); words = C.texts(); C.shot("setup-test-no-microphone"); rec = L.recording()
            L.check("voice test with no microphone: the window says so in words", any("icrophone" in x and len(x) > 20 for x in words), f"recording {rec}; shows {words[:12]}; notifications {C.said(t)}")
            if rec: C.press("Finish test"); time.sleep(3)
        finally: L.me(f"pactl set-card-profile {card} '{prof}'; sleep 2; pactl list short sources", quiet=False); time.sleep(5)
        w = one("speech-after-no-microphone", L.clip(L.LONGER[0])); L.check("the microphone back: the voice test passes without VOCO being started again", any("Voice test complete" in x or "VOCO heard you" in x for x in w), rows["speech-after-no-microphone"])
    L.log("voice tests:", rows)


def steps_read(P):
    """Each step as assistive technology reads it, and walked with Tab."""
    first_run(); C.park(); bare = None
    for step in ("spelling", "test", "tested", "words", "done"):
        ok = to_step(step) if step == "spelling" else {"test": lambda: C.press("Continue"), "tested": lambda: C.press("Start test") and (time.sleep(1.5) or L.play(L.clip(L.LONGER[0])).wait() or time.sleep(.5) or C.press("Finish test")),
                                                        "words": lambda: C.press("Continue"), "done": lambda: C.press("Skip for now")}[step]()
        time.sleep(4 if step == "tested" else 1.5); C.park(); nodes = C.tree(); L.log(f"setup step {step}: reached {bool(ok)}, shows {where()}\n" + C.describe(nodes)); C.shot(f"setup-step-{step}")
        order = C.walk(f"setup-{step}", nodes, None); C.judge(f"setup {step}", nodes, order, None)
    return bare


def left_open(P):
    """Setup open for three quarters of a minute, as by a person who reads: VOCO's notices about its shortcut or its place in the panel wait."""
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); time.sleep(1); L.me(f"rm -rf {L.CONFIG_DIR} {L.STATE_DIR}")
    t = C.guest_time(); L.launch(seconds=40); L.ready(90); time.sleep(45); said = C.said(t); C.shot("setup-left-open")
    L.check("while first-run setup is open no notice comes down over it", C.surface() == "setup" and not said, f"{C.surface()}; {said}")


def finish(P):
    """Setup from the first screen to Done, and a dictation after it."""
    surf = first_run(); ok = to_step("done"); C.shot("setup-last-screen"); words = C.texts()
    done = C.press("Done") or (C.press("Check desktop setup") and C.press("Done")); time.sleep(3)
    cfg = L.config() or {}; L.check("setup from the first screen to Done", surf == "setup" and ok and done and cfg.get("onboardingCompleted") is True, f"first window {surf}; last screen {words[:10]}; settings {cfg}")
    if not cfg.get("onboardingCompleted"): L.quit_voco(); L.seed_config(); L.start_voco(); L.ready(90); time.sleep(6)
    C.ensure_hidden(); time.sleep(2); C.open_term(); got, ref, live = L.dictate(C.term_text, L.SHORT)
    L.check("after setup the shortcut dictates", live and L.good(ref, got), f"live={live} wer={L.wer(ref, got):.2f} got={got!r}"); C.close_term()


PARTS = {"cuts": cuts, "voice tests": voice_tests, "steps read": steps_read, "left open": left_open, "finish": finish}
def run(P):
    L.me("mkdir -p ~/.config/environment.d; echo VOCO_HOTKEY_TRACE=1 > ~/.config/environment.d/voco-ui.conf; systemctl --user set-environment VOCO_HOTKEY_TRACE=1"); C.TRACED = True
    C.watch_notifications()
    for name in P.get("parts", list(PARTS)): C.part(name, PARTS[name], P)
    if not (L.config() or {}).get("onboardingCompleted"):
        L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); L.seed_config(); L.start_voco(); L.ready(90); time.sleep(6)
    C.ensure_hidden()
