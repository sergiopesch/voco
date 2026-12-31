"""A switch to a text console (Ctrl+Alt+F3) in the middle of a dictation: the desktop session is no longer the one
in front, so VOCO must stop, close the microphone and type nothing into the console, where the keys of its own
keyboard would land; `voco --toggle` and the shortcut must open nothing while away; and dictation must work again
after the switch back."""
import time
import vmlib as L
from scenarios import session_lib as S


def switch(to, how):
    """Switches the console as the person's keys do, or by the kernel's own call. Returns how it happened, or '' when it didn't."""
    if how == "keys":
        L.q.chord(f"ctrl+alt+f{to}")
        if S.until(lambda: S.active_vt() == str(to), 4, .3): return "keys"
    wrong = S.vt(to)
    if S.until(lambda: S.active_vt() == str(to), 4, .3): return "the kernel's call"
    L.log(f"console {to} didn't come to the front: {wrong}; the kernel shows {S.active_vt()}; logind {S.brief()}"); return ""


def typed(before, after):
    """What was typed at a console's login prompt between two looks at it. Its banner may come, or change, meanwhile."""
    a, b = (t.split("login:", 1)[1].strip() if "login:" in t else "" for t in (before, after))
    return b[len(a):].strip() if b.startswith(a) else b


def flash_trial(i, sid, home, other, lead, toggle):
    """One quick switch, for a sweep: a dictation with words flowing, away for a moment, back. Returns what went wrong."""
    empty = S.console_text(other); before = L.terminal_text(); S.at_rest(); toggle(); live = bool(S.until(L.recording, 5, .15)); speech = S.Speech(S.TALK[:2]); time.sleep(lead)
    t0 = S.wall(); wrong = S.vt(other); time.sleep(1.6); open_ = L.recording(); console = S.console_text(other); new = typed(empty, console); front = S.active_vt()
    speech.stop(); w = S.watched(t0 - .5); tr = S.trace(t0 - 1.2, "paste:|session_locked_stop")
    said = [r["t"] for r in w if r["what"] == "Active" and r.get("value") is False]; m = S.measure(t0, min(said) if said else None, w, tr)
    at_away = L.terminal_text(); S.vt(home); S.until(lambda: S.prop(sid, "Active") == "yes", 8, .2); time.sleep(1.5); after = L.terminal_text()[len(at_away):]
    row = dict(i=i, lead=round(lead, 2), live=live, front=front, said=m["said"], closed=m["mic"], keys_late=m["keys_late"], in_window=m["kernel_keys_in_window"], pastes_in_window=m["pastes_in_window"], console=new, behind=after)
    L.log(f"flash {i}: {row} typed {len(at_away[len(before):].split())} words; trace {S.show(tr, t0, 12)}" + (f" wrong={wrong}" if wrong else ""))
    bad = []
    if not live: bad.append("no microphone at the start")
    if front != str(other): bad.append("did not switch")
    if open_: bad.append("microphone open while away")
    if m["keys_late"]: bad.append(f"keys {m['keys_late']} s after the report")
    if new: bad.append(f"typed into the console: {new!r}")
    if after.strip(): bad.append(f"typed on return: {after!r}")
    L.q.click(640, 420); return (i, bad) if bad else None


def sweep(sid, home, other, n):
    """The switch at n moments across the flow of words, by the route whose keys the kernel itself carries: VOCO's own
    keyboard, whose Shift+Insert a text console would print as ^[[2~."""
    own = L.DE == "gnome" and L.SESSION == "wayland"
    if own: L.me("gnome-extensions disable voco-panel@sergiopesch.com"); time.sleep(4)
    toggle = L.cli_toggle if own else L.toggle; bad = []
    try:
        for i in range(n):
            r = flash_trial(i, sid, home, other, 2.6 + (i * .37) % 3.1, toggle)
            if r: bad.append(r)
    finally:
        if own: L.me("gnome-extensions enable voco-panel@sergiopesch.com"); time.sleep(5)
    L.check(f"{n} console switches across the flow of words{', without the GNOME companion' if own else ''}: the microphone closes and nothing is typed there or on return", not bad, f"{n - len(bad)} of {n}; trouble: {bad}")


def away_trial(label, sid, home, other, how, lead):
    empty = S.console_text(other)   # the lab's own shortcut, pressed there in an earlier trial, stands in it too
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
    L.check(f"{label}: nothing typed into the console", typed(empty, console) == "" if went else None,
            f"new on console {other} before the lab's own key: {typed(empty, console)!r}; it shows {console[-160:]!r}")
    L.check(f"{label}: back in front, nothing arrived behind and VOCO is at rest", bool(back) and active and idle and not behind.strip(), f"switched back by {back or 'nothing'} active={active} microphone closed={idle} arrived={behind!r}")
    L.q.click(640, 420); time.sleep(.6); got, ref, live2 = L.dictate(L.terminal_text, L.SHORT); again = live2 and L.good(ref, got)
    if not again: L.q.shot(f"{label}-back"); S.at_rest(); L.q.click(640, 420); got, ref, live2 = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{label}: dictation works again", live2 and L.good(ref, got), f"first try={again} live={live2} got={got!r}")


def run(P):
    S.prepare()
    if not L.open_terminal(): return
    sid = S.desk(); home = S.prop(sid, "VTNr") or S.active_vt(); other = "3" if home != "3" else "4"
    L.note("where the desktop is", f"session {sid} on console {home}; the kernel shows console {S.active_vt()}; keyboards VOCO can read: {L.me('ls -l /dev/input/event* 2>/dev/null | wc -l; id -nG')[1]!r}")
    trials = P.get("trials", [["keys", 4.0], ["kernel", 5.7], ["keys", 3.1]])
    for i, (how, lead) in enumerate(trials):
        away_trial(f"console switch {i + 1} ({how}, {lead} s into speech)", sid, home, other, how, lead)
        if S.active_vt() != str(home): switch(home, "kernel"); time.sleep(2)
        L.q.click(640, 420); time.sleep(.4)
    if P.get("sweep"): sweep(sid, home, other, P["sweep"])
    if P.get("storm"): S.storm(P["storm"], "vt", home, other, seed=2); L.q.click(640, 420); time.sleep(.5)
    # Away and back at rest, many times: VOCO must not stay refusing.
    n = P.get("cycles", 8); opened = 0
    for i in range(n):
        switch(other, "kernel"); time.sleep(.6); L.cli_toggle(); time.sleep(.6); opened += L.recording(); switch(home, "kernel"); time.sleep(.8)
    S.until(lambda: S.prop(sid, "Active") == "yes", 8, .3); time.sleep(2); rested = not L.recording(); S.at_rest()
    L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{n} switches away and back at rest: never a microphone, and dictation works afterwards", opened == 0 and rested and live and L.good(ref, got), f"opened {opened} times; at rest={rested}; then live={live} got={got!r}")
    S.at_rest(); L.close_terminal()
