"""Focus during a dictation. Numbered words go out while the person switches between two windows (quickly, and
holding Alt for up to two seconds), while the target window is closed, with no window at all, with VOCO's own
window opened, and while the target app is stopped for a moment (SIGSTOP, as a busy app is). Every word must
arrive once, in order, in the window that had the keyboard at its time; the stops look for the longest pause of
an app that VOCO's pastes survive (delivery_hang.py goes on from there). On X11, also an app that keeps the X server's
keyboard to itself, as a remote desktop viewer does.

Params: parts (switch, close, none, own, stall, page, grab), stalls ({seconds: times}), words, loaded (switch once more
with every processor busy)."""
import time
import vmlib as L
from scenarios import delivery_common as C


class Both(C.Target):
    """Two logging windows read as one: what arrived in either, in the order it arrived."""
    def __init__(s, a, b): s.a, s.b = a, b; s.name = f"{a.name} and {b.name}"
    def parts(s):
        ea = [(e["t"], "a", e["b"]) for e in s.a.events() if e.get("b")]; eb = [(e["t"], "b", e["b"]) for e in s.b.events() if e.get("b")]
        return sorted(ea + eb)
    def read(s): return "".join(p[2] for p in s.parts())


def switch(hold, n):
    if L.DE == "sway": L.me("swaymsg focus " + ("left" if n % 2 == 0 else "right"))
    elif L.DE == "hyprland": L.me("hyprctl dispatch movefocus " + ("l" if n % 2 == 0 else "r"))
    else: L.q.chord("alt+tab", hold=hold)


def switching(P):
    a, b = C.RawTerm("a"), C.GtkLogger("b")
    if C.tiling(): b.focus = lambda: C.click_window((960, 400))    # side by side: the second window is on the right
    if not C.opened(a): return
    if not C.opened(b): a.close(); return
    both = Both(a, b)
    if C.tiling(): C.click_window((960, 400))
    try:
        holds = [(h, False) for h in P.get("holds", (0,) if C.tiling() else (0.08, 0.5, 1.0, 2.2))]
        for hold, loaded in holds + ([(h, True) for h, _ in holds[:2]] if P.get("loaded") else []):
            stop = C.busy() if loaded else None; how = f"Alt held {hold} s{', every processor busy' if loaded else ''}"
            words = C.many(P.get("words", 70)); count = [0]
            def during(t0, seconds):
                time.sleep(1.5)
                while time.monotonic() - t0 < seconds - 1.2:
                    switch(hold, count[0]); count[0] += 1; time.sleep(1.3)
            before = len(both.parts()); got, facts = C.dictate(words, both, every=2, during=during)
            parts = both.parts()[before:]; to_a = sum(len(p[2]) for p in parts if p[1] == "a"); to_b = sum(len(p[2]) for p in parts if p[1] == "b")
            focus = sum(1 for e in b.events() if "focus" in e)
            if stop: L.me(stop)
            ok = C.exact(f"switching windows {count[0]} times, {how}: every word once, in order", got, C.expected(words), facts)
            L.note(f"switching, {how}: where the words went", f"{to_a} characters to the terminal, {to_b} to the GTK window; its focus changed {focus} times in all")
            if not ok: L.q.shot(f"switch-{hold}"); L.log("pieces: " + " | ".join(f"{p[1]}:{p[2]}" for p in parts)[:1500])
    finally: L.me("for i in $(seq 16); do systemctl --user stop lab-busy-$i 2>/dev/null; done; true"); a.close(); b.close()


def grabbed(P):
    """An app that has the X server's keyboard to itself, as a remote desktop viewer or a virtual machine's window has:
    VOCO's keys reach it all the same, and only the first paste may wait for the keyboard to come free."""
    if not C.x11(): return
    t = C.GtkLogger("x", "grab")
    if not C.opened(t): return
    try:
        got_it = [e["grab"] for e in t.events() if "grab" in e]; L.log("the app asked for the keyboard:", got_it[-3:])
        words = C.many(60); got, facts = C.dictate(words, t, every=2)
        C.exact("an app that keeps the X server's keyboard to itself: every word once, in order", got, C.expected(words), facts)
        waits = [round(e.get("modifier_wait_ms", 0)) for e in C.native(facts["perf"]) if e.get("outcome") == "dispatched"]
        L.check("an app that keeps the X server's keyboard: at most the first paste waits for it", (max(waits[1:], default=0) < 500) if any("SUCCESS" in g for g in got_it) else None, f"the app's grab: {got_it[-1:]}; milliseconds waited before each paste: {waits[:20]}")
    finally: t.close()


def closing(P):
    b, a = C.GtkLogger("b"), C.RawTerm("a")
    if not C.opened(b): return
    if not C.opened(a): b.close(); return
    both = Both(a, b); words = C.many(50)
    try:
        def during(t0, seconds): time.sleep(3.5); a.close()
        before = len(both.parts()); got, facts = C.dictate(words, both, every=2, during=during)
        parts = both.parts()[before:]; to_a = sum(len(p[2]) for p in parts if p[1] == "a"); to_b = sum(len(p[2]) for p in parts if p[1] == "b")
        miss, extra = C.losses(got, C.expected(words))
        L.check("the target window closed mid-dictation: VOCO goes on, nothing doubled or out of order", extra == 0 and bool(facts["closed"]) and bool(L.voco_pid()),
                f"{miss} of 50 words lost at the closing, {extra} extra; {to_a} characters reached the terminal, {to_b} the window behind it | {facts['summary']} | {C.explain(got, C.expected(words))[:500]}")
        L.note("the target window closed mid-dictation: words lost", f"{miss} of 50; VOCO said nothing about them" if miss else "none")
    finally: a.close(); b.close()


class Nowhere(C.Target):
    name = "no window"
    def read(s): return ""


def nothing(P):
    L.close_targets(); time.sleep(1); C.click_window((640, 300)); words = C.many(30)
    got, facts = C.dictate(words, Nowhere(), every=2); time.sleep(1); L.q.shot("nothing-focused")
    L.check("no window has the keyboard: the dictation runs and ends cleanly", facts["live"] and facts["closed"] and bool(L.voco_pid()), facts["summary"])
    L.note("no window has the keyboard: what is left", f"clipboard {C.get_clip()!r}, primary {C.get_clip(True)!r}; VOCO counted {C.dispatched_bytes(facts['perf'])} of {len(words)} bytes as typed")
    L.q.chord("esc"); time.sleep(.5)
    t = C.RawTerm("n")
    if C.opened(t):
        try:
            got, facts = C.dictate(words, t, every=2); C.exact("after a dictation into no window, the next one arrives exactly", got, C.expected(words), facts)
        finally: t.close()


def own_window(P):
    t = C.RawTerm("o")
    if not C.opened(t): return
    try:
        words = C.many(30)
        # A click on VOCO's launcher while it runs opens its popover, which takes the keyboard.
        L.me(f"systemd-run --user --collect -q --unit={C.unit('launch')} -p KillMode=process -- gio launch {L.ENTRY}"); time.sleep(4); L.q.shot("own-window-popover")
        shown = "Hide to tray" in L.names() or "hide to tray" in L.screen_words().lower()
        L.cli_toggle(); time.sleep(2); hid = not L.recording()
        L.check("with VOCO's popover open, the shortcut hides it and starts nothing (as the guide says)", hid if shown else None, f"popover shown={shown} recording after the press={not hid}")
        if not hid: C.stop_dictation(); time.sleep(2)
        got, facts = C.dictate(words, t, every=2)
        if not C.exact("after VOCO's popover was hidden by the shortcut, the words go to the app that was used before", got, C.expected(words), facts): L.q.shot("own-window-after")
        # The launcher clicked in the middle of a dictation.
        def during(t0, seconds):
            time.sleep(3); L.me(f"systemd-run --user --collect -q --unit={C.unit('launch')} -p KillMode=process -- gio launch {L.ENTRY}"); time.sleep(2); L.q.shot("own-window-during")
        got, facts = C.dictate(words, t, every=2, during=during)
        if not C.exact("VOCO's launcher clicked mid-dictation: every word still arrives in the app", got, C.expected(words), facts): L.q.shot("own-window-launched")
        L.q.chord("esc"); time.sleep(1)
    finally: t.close()


def stalls(P):
    plan = P.get("stalls", {"0.2": 2, "0.45": 2, "1.0": 2, "3.0": 2})
    for target in (C.RawTerm("s"), C.GtkLogger("s")):
        if not C.opened(target): continue
        try:
            pids = " ".join(C.terminal_pids()) if isinstance(target, C.RawTerm) else target.pid()
            L.log("stopping", target.name, "pids", pids)
            for seconds, times in plan.items():
                for n in range(times):
                    words = C.many(36)
                    def during(t0, total): time.sleep(2.0 + .15 * n); L.me(f"kill -STOP {pids}; sleep {seconds}; kill -CONT {pids}")
                    got, facts = C.dictate(words, target, every=2, during=during, tail=4.0)
                    miss, extra = C.losses(got, C.expected(words))
                    ok = C.exact(f"{target.name} stopped for {seconds} s mid-dictation (#{n + 1}): every word once, in order", got, C.expected(words), facts, fail=C.tells() or float(seconds) <= .2)
                    if not ok: L.log(f"stall {seconds}: {miss} words missing, {extra} extra")
        finally: target.close()


def busy_page(P):
    """The same pause, made as the web makes it: the page's own script is busy for a moment every few seconds."""
    t = C.Web(P.get("browser", "firefox"))
    if not C.opened(t): return
    try:
        t.focus("textarea")
        if not L.focused(t.read, "the busy page's textarea"): return
        for ms in P.get("busy", [200, 600, 1200]):
            L.me(f"echo '{ms} 2500' > /tmp/lab-dweb.busy"); time.sleep(3)
            words = C.many(60); got, facts = C.dictate(words, t, every=2, tail=5.0); miss, extra = C.losses(got, C.expected(words))
            C.exact(f"{t.browser}, a page whose script is busy {ms} ms in every 2.5 s: every word once, in order", got, C.expected(words), facts, fail=C.tells() or ms <= 200)
            L.log(f"busy page {ms} ms: {miss} of 60 words missing, {extra} extra"); L.me("rm -f /tmp/lab-dweb.busy"); time.sleep(3)
    finally: L.me("rm -f /tmp/lab-dweb.busy"); t.close()


PARTS = {"switch": switching, "close": closing, "none": nothing, "own": own_window, "stall": stalls, "page": busy_page, "grab": grabbed}
def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    try:
        for part in P.get("parts", list(PARTS)):
            L.log("part", part)
            try: PARTS[part](P)
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"focus, {part}: ran to its end", False, repr(e)); L.q.shot(f"focus-{part}-exception")
            L.close_targets()
    finally: C.real_voco()
