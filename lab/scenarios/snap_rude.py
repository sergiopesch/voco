"""The rudest ways a dictation in the snap can end: VOCO told to end as a logout tells it, VOCO killed outright,
the desktop's portal service killed under it, the person switched to a text console, and the computer put to sleep.
After each: the microphone must be closed, nothing may be typed afterwards, GNOME must hold no typing session and
no extra shortcut of VOCO's, and the next VOCO must dictate. Words said are typed, copied or kept in Review."""
import time
import vmlib as L
from scenarios import snap_lib as S

def portal(): return S.gnome_wayland()   # asked each time: a computer can sign in to another session between scenarios


def speak(seconds=5.0):
    """Starts a dictation of the long clip and returns (text before, the playing clip, whether it records)."""
    before = L.terminal_text(); L.toggle(); time.sleep(.9); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(seconds)
    return before, speech, live


def left(label, before, speech):
    """What stays behind once VOCO is gone in the middle of a dictation."""
    gone = L.wait("VOCO to end", lambda: not L.voco_pid(), 8); time.sleep(1.2)
    open_ = L.recording(); at = L.terminal_text()[len(before):]; sessions = S.typing_sessions(); scope = S.scope().strip(); keys = S.shortcuts()
    speech.wait(); time.sleep(2); later = L.terminal_text()[len(before):]
    L.check(f"{label}: VOCO ends and the microphone closes", gone and not open_, f"ended={gone} recording={open_} {L.me('pactl list source-outputs short')[1][:200]}")
    L.check(f"{label}: nothing is typed afterwards", later == at, f"then {at[-60:]!r}, later {later[-60:]!r}")
    if portal(): L.check(f"{label}: GNOME holds no typing session of VOCO's", sessions <= 0, f"sessions={sessions}")
    return at, scope, keys


def again(label, clean):
    """The next VOCO: starts, drops what the last one left in GNOME, and dictates."""
    L.start_voco(); pid = L.ready(90); time.sleep(6)
    if portal(): L.check(f"{label}: the next start leaves only VOCO's own shortcut in GNOME", "voco-shift" not in S.shortcuts() and "voco/" in S.shortcuts(), S.shortcuts()[-500:])
    kept = L.me(f"find {L.STATE_DIR} -maxdepth 3 \\( -name recovered.json -o -name active.json \\) -exec wc -c {{}} \\;")[1]
    L.note(f"{label}: what the crash journal holds at the next start (sizes only)", kept.strip() or "nothing")
    got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{label}: the next VOCO dictates", bool(pid) and live and L.good(ref, got), f"pid={pid} live={live} got={got!r}"); S.rest()


def told_to_end(times):
    """SIGTERM, which a logout or a shutdown sends."""
    shifted = scopes = 0
    for i in range(times):
        before, speech, live = speak(3.5 + 1.3 * (i % 3))
        L.me("pkill -TERM -x voco"); at, scope, keys = left(f"told to end, {i + 1}", before, speech)
        if "voco-shift" in keys: shifted += 1
        if scope: scopes += 1; L.log("still in the snap's scope:\n" + scope)
        if i == 0:
            # With no VOCO, its shortcut in GNOME must do nothing at all.
            L.toggle(); time.sleep(3); L.check("with VOCO gone, its GNOME shortcut starts nothing", not L.voco_pid() and not L.recording(), L.me("pgrep -a voco")[1])
        again(f"told to end, {i + 1}", True)
    if portal(): L.check("told to end while dictating: the second GNOME shortcut (with Shift) isn't left behind", shifted == 0, f"left in {shifted} of {times}")
    L.check("told to end while dictating: no process of the snap stays behind", scopes == 0, f"stayed in {scopes} of {times}")


def killed(times):
    """SIGKILL: no code of VOCO's runs."""
    for i in range(times):
        before, speech, live = speak(4.0 + 1.5 * (i % 2))
        L.me("pkill -KILL -x voco"); at, scope, keys = left(f"killed, {i + 1}", before, speech)
        L.note(f"killed, {i + 1}: what stays", f"in the snap's scope: {scope!r}; second shortcut left={'voco-shift' in keys}")
        again(f"killed, {i + 1}", False)


def portal_killed():
    """The desktop's portal service dies while VOCO types through it."""
    for name in ("xdg-desktop-portal", "xdg-desktop-portal-gnome"):
        t = S.clock(); before, speech, live = speak(4.5)
        L.me(f"pkill -KILL -x {name[:15]}; sleep .5; pgrep -a xdg-desktop-por | head -5", quiet=False); time.sleep(5)
        mid = L.terminal_text()[len(before):]; live2 = L.recording(); speech.wait(); time.sleep(1.5)
        if L.recording(): L.toggle()
        time.sleep(4); open_ = L.recording(); typed = L.settle(L.terminal_text, before, 6)[len(before):]; n = S.notes(t); rest = S.paste_clipboard()
        e = L.wer(L.reference(L.LONGER), (typed + " " + rest).strip()) if not typed.rstrip().endswith(rest.strip()) or not rest.strip() else L.wer(L.reference(L.LONGER), typed)
        L.note(f"{name} killed: what happened", f"recording before={live} after the kill={live2}; typed {len(L.words(typed))} words ({len(L.words(mid))} by 5 s after); clipboard {rest[:80]!r}; notifications {n}")
        L.check(f"{name} killed while dictating: the microphone closes at Stop", not open_, "")
        L.check(f"{name} killed while dictating: the words are typed or copied", e <= .34, f"wer {e:.2f}; typed={typed!r} clipboard={rest!r}")
        S.rest(); time.sleep(3)
        got, ref, live = L.dictate(L.terminal_text, L.SHORT)
        ok = live and L.good(ref, got)
        L.check(f"{name} killed: the next dictation types, with no dialog", ok and not S.has_dialog(), f"live={live} got={got!r} dialog={S.has_dialog()} notifications={S.notes(t)}"); S.rest()
        if S.has_dialog(): L.q.shot(f"dialog-after-{name}"); S.dialog_allow(); L.q.click(640, 420); S.rest()


def console():
    """The person switches to a text console and back: the session isn't active there, and its keys must not reach it."""
    vt = L.me("loginctl show-session $(loginctl list-sessions --no-legend | awk '/seat0/ && /tester/ {print $1; exit}') -p VTNr --value")[1].strip() or "2"
    other = "5" if vt != "5" else "6"; t = S.clock(); before, speech, live = speak(4.5)
    L.sh(f"chvt {other}"); time.sleep(3.5); away = L.recording(); L.q.shot("on-console"); sessions = S.typing_sessions()
    speech.wait(); time.sleep(1); L.sh(f"chvt {vt}"); time.sleep(4); back = L.recording(); typed = L.terminal_text()[len(before):]
    L.check("switched to a console while dictating: the dictation stops and the microphone closes", live and not away, f"recording before={live}, on the console={away}, back={back}, typing sessions on the console={sessions}")
    L.q.click(640, 420); time.sleep(.5); S.rest(); rest = S.paste_clipboard(); n = S.notes(t)
    both = (typed + " " + rest).strip(); k = max(1, len(L.words(both))); e = L.wer(" ".join(L.reference(L.LONGER).split()[:k]), both)
    L.check("switched to a console while dictating: the words up to then are typed or copied", bool(both) and e <= .4, f"typed={typed!r} clipboard={rest!r} wer against the first {k} words={e:.2f} notifications={n}")
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("back from the console: VOCO dictates", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest()


def sleep():
    """The lid closes during a dictation and opens again."""
    t = S.clock(); before, speech, live = speak(4.0)
    L.sh("systemctl suspend", timeout=20); L.q.suspend_resume(10); time.sleep(8)
    up = L.sh("true", timeout=20)[0] == 0; speech.wait()
    if not up: L.wait("the computer to answer after sleep", lambda: L.sh("true", timeout=10)[0] == 0, 60, 3)
    L.q.shot("after-sleep"); locked = L.locked()
    if locked: L.unlock(); time.sleep(2)
    L.q.click(640, 420); time.sleep(.5); live2 = L.recording()
    L.note("after sleep", f"slept: {L.sh('journalctl -b --no-pager -o cat | grep -ciE \"PM: suspend (entry|exit)\"')[1].strip()} suspend lines; locked={locked}; recording={live2}; typing sessions={S.typing_sessions()}; notifications={S.notes(t)}")
    S.rest(); L.check("after sleep during a dictation: the microphone can be closed", not L.recording(), "")
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("after sleep: VOCO dictates", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest()


def run(P):
    if not L.SNAP: return L.note("snap_rude", "for the snap")
    S.notes_start()
    if not L.open_terminal(): return
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("rude: VOCO dictates before", live and L.good(ref, got), repr(got)); S.rest()
    told_to_end(int(P.get("ended", 5)))
    killed(int(P.get("killed", 3)))
    if portal() and P.get("portal", True): portal_killed()
    if P.get("console", True): console()
    if P.get("sleep", False): sleep()
    L.close_terminal()
