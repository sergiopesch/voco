"""The snap's two permissions taken away and given back: audio-record and login-session-observe, while VOCO runs,
in the middle of a dictation, and before VOCO starts. VOCO must say which one it needs with the documented words
(docs/troubleshooting.md, The VOCO snap), type nothing meanwhile, and work again once it is connected: on Wayland
with no restart."""
import time
import vmlib as L
from scenarios import snap_lib as S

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

    # In the middle of a dictation: what was said must not be lost silently, and the microphone must close at Stop.
    for plug in ("audio-record", "login-session-observe"):
        t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5)
        L.sh(f"snap disconnect voco:{plug}"); speech.wait(); time.sleep(.8); still = L.recording(); L.toggle(); time.sleep(1)
        got = L.settle(L.terminal_text, before, 14)[len(before):]; time.sleep(1.5); open_ = L.recording(); n = S.notes(t)
        rest = S.paste_clipboard() if plug == "login-session-observe" else ""
        e = L.wer(L.reference(L.LONGER), got + " " + rest)
        L.note(f"{plug} taken away in the middle of a dictation", f"started={live} recording until Stop={still} typed={got!r} then on the clipboard={rest!r} word error of both={e:.2f} notifications={n}")
        L.check(f"{plug} taken away in the middle: the microphone is closed after Stop", not open_, "")
        if plug == "login-session-observe":
            L.check("login-session-observe taken away in the middle: the words are typed or copied, none lost", e <= .34, f"wer={e:.2f} typed={got!r} clipboard={rest!r}")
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
    refused("login-session-observe away before VOCO started", "login-session-observe", SESSION, restart_needed=True)
    refused("audio-record away before VOCO started", "audio-record", MIC, restart_needed=L.SESSION == "x11")
    if L.SESSION == "x11":
        # The documented exception: an X11 VOCO that couldn't record as it started lists microphones once.
        t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(3.5); live = L.recording(); n = S.notes(t)
        L.check("X11: connected after the start, VOCO asks for a restart and opens no microphone", not live and S.said(t, "quit VOCO and open it again"), f"live={live} {n}")
        S.rest(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(8)
        got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("X11: after that restart dictation works", live and L.good(ref, got), repr(got)); S.rest()
    L.sh("snap connections voco", quiet=False); L.close_terminal()
    # What follows starts from a VOCO that had both permissions from its start.
    L.quit_voco(); time.sleep(1); L.start_voco(); L.ready(90); time.sleep(6)
