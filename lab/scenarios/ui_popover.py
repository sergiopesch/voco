"""The popover opened and closed again and again, by every route a person has (the launcher, a second start of the
program, the tray's Open VOCO, GNOME's overview) and closed by Escape, by Hide to tray and by a click elsewhere,
with a terminal behind it that says when it has the keyboard: after every close a typed letter must arrive there.
Then the bad moments: two launches at once, a close on the heels of an open, a click elsewhere at each delay after
the popover came, the shortcut pressed while it shows, and the launcher clicked as a dictation starts, runs and ends.
params: cycles (60), settings (40 opens of Settings measured), delays (seconds after the launch for each click elsewhere), hasty (seconds after
the launch for each Escape), parts (names of the parts to run; default all)."""
import json, statistics, time
import vmlib as L
from scenarios import ui_common as C

LETTERS = "abcdefghijklmnopqrstuvwxyz"


def away_point(tbox, pbox):
    """A place in the terminal that the popover doesn't cover."""
    if not tbox: return None
    x, y, w, h = tbox
    for px, py in ((x + 40, y + h - 40), (x + w - 40, y + h - 40), (x + 40, y + 70), (x + w - 40, y + 70)):
        if not pbox or not (pbox[0] - 25 <= px <= pbox[0] + pbox[2] + 25 and pbox[1] - 25 <= py <= pbox[1] + pbox[3] + 25): return (px, py)
    return None


def close(how, point):
    if how == "away" and point: C.click(*point)
    elif how == "escape": L.q.chord("esc")
    else: C.press("Hide to tray")


def wait_hidden(n, seconds=6):
    """Waits for VOCO to say its window is dismissed (more often than n times). Returns whether it did."""
    return C.wait_count("interactive_surface_dismissed", n, seconds) is not None


def cycles(P, point, routes):
    n = int(P.get("cycles", 60)); closes = ("escape", "hide", "away") if point else ("escape", "hide")
    took, bad, leaks, lost, nofocus = [], [], 0, [], 0
    def web(): return sum(v[2] for v in L.procs().values() if v[0].startswith("WebKitWeb"))
    def fallen(): return [l for l in L.crashes(began) if "voco" not in l]
    began = L.now(); mem0 = L.procs(); t0 = time.monotonic(); memory = [(0, web())]; crashed = []
    for i in range(n):
        route, how = routes[i % len(routes)], closes[(i // len(routes)) % len(closes)]
        if route == "overview" and i % 10: route = "launcher"      # the slow, true click: every tenth time
        ms = C.show(route, settle=.5)
        if ms is None:
            bad.append((i, route, "did not open", C.surface())); len(bad) <= 3 and C.shot(f"popover-noopen-{i}"); C.ensure_hidden(); continue
        took.append(ms)
        if C.term_has_keyboard() is True: nofocus += 1
        d = C.count(C.state(), "interactive_surface_dismissed"); before = C.term_text(); close(how, point)
        if not wait_hidden(d):
            bad.append((i, route, f"{how} did not close it", C.surface())); len(bad) <= 3 and C.shot(f"popover-noclose-{i}-{how}"); C.ensure_hidden(); time.sleep(.5)
            if not C.term_has_keyboard(): point and C.click(*point)
            continue
        time.sleep(.35); mid = C.term_text()
        if "\x1b" in mid[len(before):]: leaks += 1
        got = C.typed(C.term_text, LETTERS[i % 26], .5)
        if LETTERS[i % 26] not in got:
            lost.append((i, route, how)); len(lost) <= 3 and C.shot(f"popover-keyboard-lost-{i}-{how}"); L.log("keyboard lost", i, route, how, "focus now", C.term_has_keyboard(), (C.state().get("x") or {}).get("focus"))
            point and C.click(*point); time.sleep(.4)
        if i % 20 == 19:
            memory.append((i + 1, web())); now = fallen()
            if len(now) > len(crashed): L.log(f"another program crashed by cycle {i + 1}:", now[len(crashed):]); crashed = now
            L.log(f"cycle {i + 1}: bad={len(bad)} lost={len(lost)} last took {took[-5:]}, window process {memory[-1][1]} MB, crashes of other programs so far {len(crashed)}")
    secs = time.monotonic() - t0; mem1 = L.procs()
    L.check(f"{n} times opened and closed: it opened and closed every time", not bad, f"{len(bad)} failures: {bad[:12]}")
    L.check(f"{n} times opened and closed: the keyboard was back in the terminal after every close", not lost, f"{len(lost)} of {n - len(bad)} closes left a typed letter out of the terminal: {lost[:12]}")
    L.check(f"{n} times opened and closed: Escape never reached the terminal", leaks == 0, f"{leaks} Escape presses arrived in the terminal")
    L.note("the terminal kept the keyboard while the popover showed", f"{nofocus} of {len(took)} opens")
    if took: L.note("time to show, by VOCO's own count", f"median {statistics.median(took):.0f} ms, max {max(took)} ms, over 500 ms: {sum(t > 500 for t in took)} of {len(took)}; {secs / n:.1f} s a cycle")
    def total(m): return sum(v[2] for v in m.values())
    L.note("the window process's memory by cycles (MB)", memory)
    L.note("programs of the desktop that crashed during the cycles", f"{len(crashed)} in {n} cycles: {crashed[:6]}")
    late = [m for m in memory if m[0] >= n // 2]; grew = (late[-1][1] - late[0][1]) / max(1, late[-1][0] - late[0][0]) if len(late) > 1 else 0
    L.check(f"{n} times opened and closed: the window process's memory levels off", grew < .25, f"{grew:.2f} MB a cycle over the second half; {memory}")
    L.note("VOCO's memory before and after", f"{total(mem0)} MB before, {total(mem1)} MB after; {sorted((v[0], v[2]) for v in mem0.values())} then {sorted((v[0], v[2]) for v in mem1.values())}")


def sizes(P):
    """The popover and then Settings, again and again: each must come at its own size and in the middle of the screen,
    never squeezed into the hidden window's square, never shrunk to its minimum."""
    n = int(P.get("settings", 40)); rows, bad = [], []
    def size(nodes):
        w = C.voco_window(C.state()) if L.SESSION == "x11" else None; f = C.frame(nodes)
        return ((w["w"], w["h"], w["x"], w["y"]) if w else None, (f[2], f[3]) if f else None)
    for i in range(n):
        C.ensure_hidden(); time.sleep(.3)
        direct = i % 4 == 3 and bool(C.menu().get("voco"))
        if direct: m0 = C.count(C.state(), "interactive_surface_shown"); C.menu("Settings"); ok = C.wait_count("interactive_surface_shown", m0, 8) is not None; pop = (None, None)
        else:
            ok = C.show("launcher", settle=.4) is not None; pop = size(C.tree()); C.press("Settings")
        time.sleep(1.8); nodes = C.tree(); st = size(nodes); surf = C.surface(nodes); rows.append((pop, st))
        # GNOME maximises a window that nearly fills the screen, as Settings does on this one.
        full = (C.W // C.SCALE, C.H // C.SCALE - 32); seen = st[1] or (st[0] or (0, 0))[:2]
        want_p, want_s = C.POPOVER, full if L.DE == "gnome" and abs(seen[0] - full[0]) <= 2 and abs(seen[1] - full[1]) <= 2 else C.PANEL
        wrong = []
        if not ok or surf != "settings": wrong.append(f"opened {ok}, shows {surf}")
        for label, got, want in (("popover", pop, want_p), ("Settings", st, want_s)):
            x, f = got
            if x and (abs(x[0] - want[0] * C.SCALE) > 2 or abs(x[1] - want[1] * C.SCALE) > 2): wrong.append(f"{label} window {x[0]}x{x[1]}")
            if x and (abs((x[2] + x[0] / 2) - C.W / 2) > 40 or x[2] < 0 or x[3] < 0): wrong.append(f"{label} at {x[2]},{x[3]}")
            if f and (abs(f[0] - want[0]) > 2 or abs(f[1] - want[1]) > 2): wrong.append(f"{label} frame {f[0]}x{f[1]}")
        if wrong: bad.append((i, "from the tray" if direct else "from the popover", wrong)); len(bad) <= 3 and C.shot(f"popover-size-wrong-{i}")
    L.log("sizes (popover, Settings), each as (X11 window w h x y, frame w h):", rows[:6], "...")
    L.check(f"{n} times the popover and Settings: each at its own size, in the middle of the screen", not bad, f"{len(bad)} of {n} wrong: {bad[:10]}; a good one: {rows[0] if rows else None}")
    C.ensure_hidden()


def twice():
    """Two launcher clicks at once, then one Escape."""
    C.ensure_hidden(); s = C.state(); n = C.count(s, "interactive_surface_shown")
    L.me(f"for i in 1 2 3; do systemd-run --user --collect -q -p KillMode=process -- gio launch {L.ENTRY}; done"); time.sleep(3)
    s2 = C.state(); L.check("three launches at once open one popover", C.surface() == "popover" and C.count(s2, "interactive_surface_shown") - n >= 1, f"shown {C.count(s2, 'interactive_surface_shown') - n} times; surface {C.surface()}; voco processes {L.me('pgrep -xc voco')[1]}")
    L.q.chord("esc"); time.sleep(1.5); L.check("one Escape closes it", C.hidden(), C.surface())


def hasty(P):
    """Escape pressed at each delay after the launch: whatever wins, VOCO's window and what VOCO says of it must agree."""
    out = []
    for delay in P.get("hasty", [0, .1, .2, .3, .5, .8]):
        for _ in range(2):
            C.ensure_hidden(); time.sleep(.5); C.open_popover("launcher"); time.sleep(delay); L.q.chord("esc"); time.sleep(2.5)
            s = C.state(); surf = C.surface(); w = C.voco_window(s)
            out.append((delay, surf, s["trace"]["last"], (w["w"], w["h"]) if w else None))
            if surf not in ("hidden", "popover"): C.shot(f"popover-hasty-{delay}")
    wrong = [o for o in out if (o[1] == "hidden") != (o[2] != "interactive_surface_shown") or o[1] not in ("hidden", "popover")]
    L.check("Escape on the heels of a launch: the window and VOCO's account of it agree", not wrong, f"{out}")
    C.ensure_hidden()


def click_away(P, point):
    """A click in the terminal at each moment after the popover came, timed inside the computer: the popover's shown
    time is VOCO's own, the click's is the moment the terminal says it got the keyboard back. Does the popover close;
    if not, does a second click close it?"""
    if not point: return L.note("click elsewhere at each delay", "no place in the terminal is clear of the popover")
    rows = []
    for planned in P.get("delays", [0, .05, .1, .15, .2, .25, .3, .35, .4, .5, .7, 1.0] * 3):
        C.ensure_hidden(); time.sleep(.4)
        if not C.term_has_keyboard(): C.click(*point); time.sleep(.4)
        d = C.count(C.state(), "interactive_surface_dismissed")
        L.me(f"rm -f /tmp/ui-shown.json; systemd-run --user --collect -q -- python3 /home/tester/guest/ui_launch.py {L.ENTRY} {L.STATE_DIR} /tmp/ui-shown.json")
        time.sleep(planned); C.click(*point); once = wait_hidden(d, 2.5)
        try: r = json.loads(L.me("cat /tmp/ui-shown.json")[1])
        except ValueError: r = {"launched": 0, "shown": None}
        gained = [t for t, g in C.term_focus(r["launched"]) if g]; lost = [t for t, g in C.term_focus(r["launched"]) if not g]
        after = round((gained[-1] - r["shown"]) * 1000) if gained and r["shown"] else None
        second = None
        if not once and C.surface() == "popover":
            C.click(point[0] + 8, point[1]); second = wait_hidden(d, 2.5)
            if not second and not any(x[3] is False for x in rows):
                # The first time: does time alone, the launcher again, or Escape after a click into it take it away?
                C.shot(f"popover-stays-open-{planned}"); time.sleep(20); later = C.surface(); C.open_popover("command"); time.sleep(2); again = C.surface()
                C.click(point[0], point[1]); time.sleep(2.5); clicked = C.surface(); L.q.chord("esc"); time.sleep(1.5)
                L.note("a popover left open by a click elsewhere", f"20 s later: {later}; asked for again with the launcher: {again}; then one more click elsewhere: {clicked}; then Escape: {C.surface()}")
        rows.append((planned, after, once, second, len(lost), len(gained)))
    L.log("click elsewhere: (planned s after the launch, ms from shown to the terminal regaining the keyboard, closed, closed by a second click, terminal focus lost, gained)\n" + "\n".join(map(str, rows)))
    timed = sorted((r[1], r[2], r[3]) for r in rows if r[1] is not None and r[1] > 0)
    stay = [t for t in timed if not t[1]]; stuck = [t for t in timed if not t[1] and t[2] is False]
    L.note("focus losses VOCO's own trace says it ignored", C.count(C.state(), "popover_focus_loss_ignored"))
    L.note("a click elsewhere after the popover showed", f"{len(timed)} timed clicks; stayed open after clicks at {[t[0] for t in stay]} ms; closed after clicks at {[t[0] for t in timed if t[1]]} ms")
    late = [t for t in stay if t[0] >= 1000]
    L.check("a click elsewhere a second or more after the popover showed closes it", not late, late or f"{sum(t[0] >= 1000 for t in timed)} such clicks")
    L.check("a popover that a click elsewhere didn't close closes on the next click elsewhere", not stuck, f"stayed open through two clicks: {stuck}" if stuck else f"{len(stay)} stayed open after the first click")
    C.ensure_hidden()


def shortcut_while_open(point):
    C.ensure_hidden(); t = C.guest_time()
    if C.show("launcher") is None: return L.check("the shortcut while the popover shows", False, "the popover did not open")
    L.toggle(); time.sleep(2.5); rec = L.recording(); surf = C.surface(); said = C.said(t)
    L.check("the shortcut while the popover shows hides it and says so, and starts no dictation", surf == "hidden" and not rec and any("hidden" in a.lower() for a, _ in said), f"surface {surf}, recording {rec}, notifications {said}")
    if rec: L.toggle(); time.sleep(3)
    point and C.click(*point); time.sleep(.5)
    got, ref, live = L.dictate(C.term_text, L.SHORT); L.check("the next press dictates into the terminal", live and L.good(ref, got), f"live={live} wer={L.wer(ref, got):.2f} got={got!r}")


def during_dictation(point):
    """The launcher, a second start and the tray's Open VOCO while a dictation starts, runs and ends: the words still arrive in the terminal, and no window comes."""
    rows = []
    for moment, route in (("recording", "launcher"), ("recording", "command"), ("recording", "tray"), ("starting", "launcher"), ("stopping", "launcher"), ("stopping", "command"), ("after-stop-0.4", "launcher"), ("after-stop-1.0", "launcher")):
        C.ensure_hidden(); point and C.click(*point); time.sleep(.5)
        s0 = C.state(); before = C.term_text(); f0 = C.guest_time()
        L.toggle()
        if moment == "starting": C.open_popover(route)
        time.sleep(.9); live = L.recording()
        if moment == "recording": C.open_popover(route); time.sleep(.6)
        L.say(L.SHORT); time.sleep(.7); L.toggle()
        if moment == "stopping": C.open_popover(route)
        if moment.startswith("after-stop"): time.sleep(float(moment.rsplit("-", 1)[1])); C.open_popover(route)
        after = L.settle(C.term_text, before); got = after[len(before):] if after.startswith(before) else after
        time.sleep(1.5); s1 = C.state(); surf = C.surface()
        kept = C.count(s1, "launcher_activation_preserved_capture") - C.count(s0, "launcher_activation_preserved_capture")
        shown = C.count(s1, "interactive_surface_shown") - C.count(s0, "interactive_surface_shown")
        focus = [g for _, g in C.term_focus(f0)]
        ok = live and L.good(L.reference(L.SHORT), got)
        rows.append((moment, route, "words ok" if ok else f"WORDS {got!r}", f"window {surf}", f"shown {shown}", f"kept {kept}", focus))
        if not ok: C.shot(f"popover-dictating-{moment}-{route}")
        C.ensure_hidden()
    L.log("launcher during dictation:\n" + "\n".join(map(str, rows)))
    L.check("a launcher click while a dictation starts, runs or ends never costs the words", all(r[2] == "words ok" for r in rows), [r for r in rows if r[2] != "words ok"] or f"{len(rows)} dictations, all arrived")
    L.check("no window of VOCO's comes while it records", all(r[4] == "shown 0" for r in rows if r[0] in ("recording",)), [r for r in rows if r[0] == "recording"])
    # In an X11 session the shortcut's own grab takes and returns the keyboard at each press; only a loss that lasts counts there.
    def kept_it(f): return False not in f if L.SESSION != "x11" else not f or f[-1] is True
    L.check("the terminal keeps the keyboard through a dictation with a launcher click in it", all(kept_it(r[6]) for r in rows if r[0] in ("recording", "starting")), [(r[0], r[1], "terminal focus changes", r[6]) for r in rows])


def run(P):
    C.trace(); C.watch_notifications(); C.ensure_hidden(); time.sleep(1); C.park()
    L.me("gsettings set org.gnome.desktop.interface cursor-blink false 2>/dev/null; true")
    bare = C.dump("popover-bare"); name = C.open_term(); C.park(); time.sleep(1); with_term = C.dump("popover-term")
    top = 36; tbox = C.bbox(bare, with_term, (0, top, C.W, C.H - top))
    ok = "a" in C.typed(C.term_text, "a"); L.check("the terminal takes what is typed", ok, f"{name} at {tbox}; focus {C.term_focus()[-3:]}")
    C.show("launcher"); C.park(); time.sleep(.5); shown = C.dump("popover-shown"); nodes = C.tree()
    pbox = C.bbox(with_term, shown, (0, top, C.W, C.H - top)); point = away_point(tbox, pbox)
    L.log(f"terminal {tbox}, popover {pbox} (frame {C.frame(nodes)}), click elsewhere at {point}; terminal has keyboard: {C.term_has_keyboard()}"); C.shot("popover-over-terminal")
    w = C.voco_window(C.state()); w and L.log("X11 window while shown", w)
    C.ensure_hidden(); time.sleep(.6)
    routes = ["launcher", "command"] + (["tray"] if C.menu().get("voco") else []) + (["overview"] if L.DE == "gnome" else [])
    L.log("routes", routes)
    parts = {"away": ("click elsewhere at each delay", click_away, P, point), "cycles": ("cycles", cycles, P, point, routes), "sizes": ("sizes", sizes, P), "twice": ("three launches at once", twice),
             "hasty": ("Escape on the heels of a launch", hasty, P), "shortcut": ("the shortcut while the popover shows", shortcut_while_open, point), "dictation": ("the launcher during a dictation", during_dictation, point)}
    for name in P.get("parts", list(parts)): C.part(*parts[name])
    C.ensure_hidden(); C.close_term()
