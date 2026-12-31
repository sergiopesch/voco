"""A switch to a text console (Ctrl+Alt+F3) in the middle of a dictation: the desktop session is no longer the one
in front, so VOCO must stop, close the microphone and type nothing into the console, where the keys of its own
keyboard would land; `voco --toggle` and the shortcut must open nothing while away; and dictation must work again
after the switch back."""
import time
import vmlib as L
from scenarios import session_lib as S


def switch(to, how):
    """Switches the console as the person's keys do, or as chvt does. Returns how it happened, or '' when it didn't."""
    if how == "keys":
        L.q.chord(f"ctrl+alt+f{to}")
        if S.until(lambda: S.active_vt() == str(to), 4, .3): return "keys"
    L.sh(f"chvt {to}", timeout=20)
    return "chvt" if S.until(lambda: S.active_vt() == str(to), 4, .3) else ""


def away_trial(label, sid, home, other, how, lead):
    before = L.terminal_text(); live = S.start_dictation(); speech = S.Speech(S.TALK); time.sleep(lead)
    t0 = S.wall(); went = switch(other, how)
    inactive = bool(S.until(lambda: S.prop(sid, "Active") == "no", 6, .2)); closed = bool(S.until(lambda: not L.recording(), 8, .2))
    time.sleep(1.2); at_away = L.terminal_text()
    L.me("for i in $(seq 10); do voco --toggle; sleep 0.4; done", timeout=40); time.sleep(1); open_cli = L.recording()
    console = S.console_text(other); speech.stop()
    # The person's own keys now go to the console; pressed once, after the console was read.
    L.toggle(); time.sleep(1.5); open_key = L.recording(); L.q.shot(f"{label}-console")
    w = S.watched(t0 - .5); tr = S.trace(t0 - 1)
    said = [r["t"] for r in w if r["what"] == "Active" and r.get("value") is False]; t_said = min(said) if said else None
    m = S.measure(t0, t_said, w, tr)
    back = switch(home, how); active = bool(S.until(lambda: S.prop(sid, "Active") == "yes", 8, .2)); time.sleep(2.5)
    after = L.terminal_text(); behind = after[len(at_away):] if after.startswith(at_away) else after; idle = not L.recording()
    L.log(f"{label}: watcher {S.show(w, t0)}"); L.log(f"{label}: trace {S.show(tr, t0, 60)}")
    L.check(f"{label}: the dictation ran and the session went to the background", live and bool(went) and inactive, f"microphone opened={live} switched by {went or 'nothing'} inactive={inactive} (logind said so {m['said']} s after)")
    L.check(f"{label}: the microphone closed", closed and not open_cli and not open_key and m["reopened"] == 0,
            f"closed {m['mic']} s after the switch; VOCO's stop {m['stop']}; open after voco --toggle={open_cli}, after the shortcut={open_key}, opened again {m['reopened']} times")
    L.check(f"{label}: no keys once the session was in the background", not m["keys_late"],
            f"keys later than logind's report (s after it): {m['keys_late']}; pastes between the switch and the report: {m['pastes_in_window']}, Insert presses the kernel saw then: {m['kernel_keys_in_window']}; pastes VOCO refused: {m['refused']}")
    L.check(f"{label}: nothing typed into the console", "2~" not in console and "^[" not in console, f"console {other} shows: {console[-300:]!r}")
    L.check(f"{label}: back in front, nothing arrived behind and VOCO is at rest", bool(back) and active and idle and not behind.strip(), f"switched back by {back or 'nothing'} active={active} microphone closed={idle} arrived={behind!r}")
    L.q.click(640, 420); time.sleep(.6); got, ref, live2 = L.dictate(L.terminal_text, L.SHORT); again = live2 and L.good(ref, got)
    if not again: L.q.shot(f"{label}-back"); S.at_rest(); L.q.click(640, 420); got, ref, live2 = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{label}: dictation works again", live2 and L.good(ref, got), f"first try={again} live={live2} got={got!r}")


def run(P):
    S.prepare()
    if not L.open_terminal(): return
    sid = S.desk(); home = S.prop(sid, "VTNr") or S.active_vt(); other = "3" if home != "3" else "4"
    L.note("where the desktop is", f"session {sid} on console {home}; the kernel shows console {S.active_vt()}; keyboards VOCO can read: {L.me('ls -l /dev/input/event* 2>/dev/null | wc -l; id -nG')[1]!r}")
    trials = P.get("trials", [["keys", 4.0], ["chvt", 5.7], ["keys", 3.1]])
    for i, (how, lead) in enumerate(trials):
        away_trial(f"console switch {i + 1} ({how}, {lead} s into speech)", sid, home, other, how, lead)
        if S.active_vt() != str(home): switch(home, "chvt"); time.sleep(2)
        L.q.click(640, 420); time.sleep(.4)
    # Away and back at rest, many times: VOCO must not stay refusing.
    n = P.get("cycles", 8); opened = 0
    for i in range(n):
        switch(other, "chvt"); time.sleep(.6); L.cli_toggle(); time.sleep(.6); opened += L.recording(); switch(home, "chvt"); time.sleep(.8)
    S.until(lambda: S.prop(sid, "Active") == "yes", 8, .3); time.sleep(2); rested = not L.recording(); S.at_rest()
    L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{n} switches away and back at rest: never a microphone, and dictation works afterwards", opened == 0 and rested and live and L.good(ref, got), f"opened {opened} times; at rest={rested}; then live={live} got={got!r}")
    S.at_rest(); L.close_terminal()
