"""The snap's two permissions taken away and given back: audio-record and login-session-observe, while VOCO runs,
in the middle of a dictation (then the screen locked as well), and before VOCO starts. VOCO must say which one it needs with the documented words
(docs/troubleshooting.md, The VOCO snap), type nothing meanwhile, and work again once it is connected: on Wayland
with no restart."""
import re, time
import vmlib as L
from scenarios import snap_lib as S, toggle_lib as T

MIC = "snap connect voco:audio-record"
SESSION = "snap connect voco:login-session-observe"


def refused(label, plug, command, restart_needed=False):
    """With `plug` away: a press of the shortcut, what VOCO says, and whether connecting it again is enough."""
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(3.5); live = L.recording()
    if live: L.say(L.SHORT); time.sleep(.7); L.toggle()
    got = L.settle(L.terminal_text, before, 10)[len(before):]; time.sleep(1.5); n = S.notes(t); L.q.shot(f"{label}-refused")
    L.note(f"{label}: what a press did", f"microphone opened={live} typed={got!r} notifications={n} typing sessions={S.typing_sessions()}")
    L.check(f"{label}: nothing is typed", got == "", repr(got))
    L.check(f"{label}: VOCO names the permission and its command", S.said(t, command), repr(n))
    if plug == "audio-record": L.check(f"{label}: no microphone opens", not live, "")
    S.rest()
    L.sh(f"snap connect voco:{plug}", quiet=False); time.sleep(3.5)
    if restart_needed: return
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); time.sleep(1)
    L.check(f"{label}: connected again, the next dictation works with no restart", live and L.good(ref, got), f"live={live} got={got!r} notifications={S.notes(t)[len(n):]}")
    S.rest()


def lock_unseen():
    """The session permission goes in the middle of a dictation, so VOCO can no longer see the lock; then the person
    locks the screen. "Locking your screen stops a dictation" (docs/everyday-use.md): does the microphone close?"""
    for plugged in (True, False):
        t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(1); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(3)
        if not plugged: L.sh("snap disconnect voco:login-session-observe"); time.sleep(2)
        locked = L.lock(); time.sleep(4); behind = L.recording(); sessions = S.typing_sessions(); speech.wait(); time.sleep(3); later = L.recording(); L.q.shot(f"locked-{'with' if plugged else 'without'}-permission")
        L.unlock(); time.sleep(1); back = L.recording(); typed = L.terminal_text()[len(before):]
        how = "with the session permission" if plugged else "with the session permission taken away in the middle"
        L.note(f"locked while dictating, {how}", f"locked={locked} recording before={live}, 4 s into the lock={behind}, 15 s in={later}, after the unlock={back}; typing sessions={sessions}; typed={typed!r}; notifications={S.notes(t)}")
        L.check(f"locked while dictating, {how}: the microphone closes", live and locked and not behind and not later, f"4 s in: {behind}, 15 s in: {later}")
        L.q.click(640, 420); time.sleep(.5); S.rest(); L.sh("snap connect voco:login-session-observe"); time.sleep(3.5)


MICROPHONE = "Built-in Audio Analog Stereo"   # the only microphone of the lab's computers


def settings_page(label):
    """Opens VOCO's Settings from its tray menu, or its launcher where the desktop has no tray, and reads the page."""
    if not T.tray("Settings", True)[0]: S.click_launcher(); time.sleep(3); L.press("Settings", 12)
    time.sleep(3); return S.eyes(label)


def picked(words):
    """Settings' own line "Selected: ...": the list's names alone would match without a pick."""
    return bool(re.search(r"selected\W{0,4}built", words.lower()))
def settings_leave(): L.q.chord("esc"); time.sleep(1); L.press("Hide to tray", 5); time.sleep(1); L.q.click(640, 420); time.sleep(.6)


def choice():
    """A microphone picked in Settings, its permission away and back: the pick must hold, with nothing to choose again."""
    settings_page("microphone-list"); L.press("System default", 12); time.sleep(1.5); L.q.shot("microphone-list-open")
    # The list also names the monitors of the outputs, "Monitor of Built-in Audio Analog Stereo (output monitor)".
    place = next((f for f in S.find_words(MICROPHONE, ("(", "output")) if not f[2].startswith(("(", "output"))), None)
    if place: L.q.click(*place[:2]); time.sleep(2)
    words = S.eyes("microphone-chosen"); settings_leave()
    if not picked(words): L.note("no microphone could be picked in Settings, so nothing was asked about the pick", words[:700]); return
    L.sh("snap disconnect voco:audio-record"); time.sleep(3)
    t = S.clock(); L.toggle(); time.sleep(3.5); live = L.recording()
    if live: L.toggle()
    n = S.notes(t); S.rest(); away = settings_page("microphone-chosen-permission-away"); settings_leave()
    L.note("a microphone picked in Settings, then its permission taken away", f"recording={live} notifications={n} | Settings: {away[:700]}")
    L.sh("snap connect voco:audio-record"); time.sleep(3.5)
    back = settings_page("microphone-chosen-permission-back"); settings_leave()
    L.check("the microphone picked in Settings is still the pick once its permission is back", picked(back) and "list changed" not in (away + back).lower(), back[:700])
    got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check("dictation then works without picking the microphone again", live and L.good(ref, got), f"live={live} got={got!r} notifications={S.notes(t)[len(n):]}"); S.rest()


def run(P):
    S.notes_start()
    if not L.open_terminal(): return
    L.sh("snap connections voco", quiet=False)
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("before anything is taken away, dictation works", live and L.good(ref, got), repr(got)); S.rest()

    # While VOCO runs.
    L.sh("snap disconnect voco:audio-record", quiet=False); time.sleep(2)
    refused("audio-record away while VOCO runs", "audio-record", MIC, restart_needed=L.SESSION == "x11" and P.get("x11_restart", False))
    L.sh("snap disconnect voco:login-session-observe", quiet=False); time.sleep(3)
    L.me("voco --check-desktop-input; echo check-desktop-input=$?", quiet=False)
    refused("login-session-observe away while VOCO runs", "login-session-observe", SESSION)

    # In the middle of a dictation: what was said must not be lost silently, and the microphone must close. Without
    # login-session-observe VOCO can't see the lock, so it ends the dictation itself and says so (snapd takes a second or
    # two to tell it); without audio-record the open microphone stays the dictation's until Stop.
    for plug in ("audio-record", "login-session-observe"):
        t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); at = S.clock(); time.sleep(5)
        L.sh(f"snap disconnect voco:{plug}"); speech.wait(); time.sleep(.8); still = L.recording()
        if still: L.toggle(); time.sleep(1)
        got = L.settle(L.terminal_text, before, 14)[len(before):]; time.sleep(1.5); open_ = L.recording(); n = S.notes(t)
        rest = S.paste_clipboard() if plug == "login-session-observe" else ""
        L.note(f"{plug} taken away in the middle of a dictation", f"started={live} recording until Stop={still} typed={got!r} then on the clipboard={rest!r} notifications={n}")
        L.check(f"{plug} taken away in the middle: the microphone is closed after it", not open_, "")
        if plug == "audio-record": e = L.wer(L.reference(L.LONGER), got); L.check("audio-record taken away in the middle: the dictation goes on to its end", live and still and e <= .34, f"wer={e:.2f} typed={got!r}")
        else:
            ended = next((s for s, a, b in S.notes(at) if "stopped" in (a + b).lower()), None); said = len(L.words(L.reference(L.LONGER))) * min(1.0, (ended or 0) / 15.5)
            e, k = max((w for w in (S.beginning(L.LONGER, x) for x in (got, got + rest, got + " " + rest)) if w[0] <= .4), key=lambda w: w[1], default=(1.0, 0))
            L.check("login-session-observe taken away in the middle: VOCO ends the dictation and names the permission", live and not still and ended is not None and S.said(t, SESSION), f"ended {ended} s into the speech; {n}")
            L.check("login-session-observe taken away in the middle: the words up to there are typed or copied, none lost", ended is not None and k >= said - 5, f"{k} words right of about {said:.0f} said by then, wer={e:.2f}, typed={got!r} clipboard={rest!r}")
        S.rest(); L.sh(f"snap connect voco:{plug}"); time.sleep(3.5)
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("both connected again, dictation works", live and L.good(ref, got), repr(got)); S.rest()

    # Before VOCO starts, as after an install that connected neither.
    L.quit_voco(); L.sh("snap disconnect voco:audio-record; snap disconnect voco:login-session-observe; snap connections voco", quiet=False)
    t = S.clock(); L.start_voco(); pid = L.ready(90); time.sleep(8)
    L.check("VOCO starts with neither permission", bool(pid), L.voco_log(12))
    out = L.me("voco --check-desktop-input; echo check-desktop-input=$?")[1]
    L.check("voco --check-desktop-input names the session permission", SESSION in out, out[-700:])
    L.launch(); time.sleep(5); L.q.shot("popover-without-permissions"); L.note("VOCO's window with neither permission", L.screen_words()[:900])
    L.q.chord("esc"); time.sleep(1); L.q.click(640, 420); time.sleep(.6)
    L.note("notifications at a start with neither permission", S.notes(t))
    # The person follows what VOCO says: one press names one permission, the next press the other.
    order = []
    for turn in (1, 2):
        t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(4); live = L.recording(); n = S.notes(t); L.q.shot(f"neither-permission-press-{turn}")
        named = [p for p, c in (("audio-record", MIC), ("login-session-observe", SESSION)) if S.said(t, c)]
        L.check(f"neither permission, press {turn}: VOCO names one it needs and its command, opens no microphone and types nothing", bool(named) and not live and L.terminal_text() == before, f"named {named}, microphone={live}, {n}")
        if not named: break
        order += named; S.rest()
        for p in named: L.sh(f"snap connect voco:{p}", quiet=False)
        time.sleep(3.5)
        if len(set(order)) == 2: break
    L.note("the order in which VOCO asked for the two", order)
    L.sh("snap connect voco:audio-record; snap connect voco:login-session-observe"); time.sleep(3)
    if L.SESSION != "x11":
        got, ref, live = L.dictate(L.terminal_text, L.SHORT)
        L.check("both connected as VOCO asked: dictation works with no restart", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest()
    if L.SESSION == "x11":
        # The documented exception: an X11 VOCO that couldn't record as it started lists microphones once.
        t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(3.5); live = L.recording(); n = S.notes(t)
        L.check("X11: connected after the start, VOCO asks for a restart and opens no microphone", not live and S.said(t, "quit VOCO and open it again"), f"live={live} {n}")
        S.rest(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(8)
        got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("X11: after that restart dictation works", live and L.good(ref, got), repr(got)); S.rest()
    if P.get("lock", True): lock_unseen()
    if P.get("choice", False): S.part("a chosen microphone", choice, after=False); L.sh("snap connect voco:audio-record; true")
    L.sh("snap connections voco", quiet=False); L.close_terminal()
    # What follows starts from a VOCO that had both permissions from its start.
    L.quit_voco(); time.sleep(1); L.start_voco(); L.ready(90); time.sleep(6)
