"""Every way to start a dictation crossed with every way to stop it: the shortcut, `voco --toggle`, the tray menu's
Start and Stop, and on GNOME the panel's pill and its menu; Escape pressed while dictating; and two different
stops in the same moment. Each dictation's words must arrive whole, the microphone must close, and VOCO must
count one start and one stop."""
import threading, time
import vmlib as L
from scenarios import toggle_lib as T


def pill_stop():
    """A click on the GNOME panel's pill, which stops while VOCO dictates."""
    at = T.pill("Stop dictation")
    if not at: L.log("no pill that offers Stop"); return False
    L.q.click(at[0], at[1]); time.sleep(.3); L.q.move(640, 420); return True


def menu_stop():
    """The GNOME panel's menu, opened with the right button, and its Stop dictation."""
    at = T.pill("Stop dictation") or T.pill("VOCO")
    if not at: return False
    L.q.click(at[0], at[1], "right"); time.sleep(1.0); ok = L.click_words("Stop dictation", 8)
    if not ok: L.q.shot("panel-menu"); L.q.chord("esc")
    time.sleep(.3); L.q.move(640, 420); return ok


def ways():
    """The starts and stops this desktop offers: {name: function that returns False when it could not be done}."""
    start = {"shortcut": T.press, "command": lambda: T.cli([0])[1] != []}; stop = dict(start)
    found, enabled, menu = T.tray("dictation")
    L.note("the tray menu", f"found={found} {menu}")
    if found:
        start["tray Start"] = lambda: T.tray("Start dictation", True)[0]; stop["tray Stop"] = lambda: T.tray("Stop dictation", True)[0]
    if L.DE == "gnome":
        at = T.pill("VOCO"); L.note("the GNOME panel's pill", at)
        if at: stop["pill click"] = pill_stop; stop["panel menu Stop"] = menu_stop
    if L.SNAP and L.SESSION != "wayland": start.pop("command"); stop.pop("command")
    return start, stop


def crossed(P, start, stop):
    ref = L.reference(L.SHORT); table = []
    for s_name, s in start.items():
        for e_name, e in stop.items():
            bad = []
            for i in range(P.get("reps", 2)):
                before, m = L.terminal_text(), T.mark(); did = s() is not False; live = bool(L.wait("the microphone", L.recording, 8, .2))
                L.say(L.SHORT, gap=0); time.sleep(.4 + .5 * i); done = e() is not False
                got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(1.2); still = L.recording(); c = T.tally(T.quiet(m, 1.5, 12))
                if not (did and done): L.note(f"{s_name} / {e_name}: could not be done here", f"start={did} stop={done}")
                if not live or still or not L.good(ref, got) or c["starts"] != 1 or c["stops"] != 1 or T.leak(got, True): bad.append((i, f"did={did}/{done} live={live} still={still} got={got!r} {T.line(c)}"))
                if L.recording(): T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .5)
                time.sleep(2.3)
            ok = not bad or all("did=False" in b[1] or "/False" in b[1] for b in bad) and None
            L.check(f"start by {s_name}, stop by {e_name}: the words arrive whole, one start, one stop, the microphone closes", ok, f"{bad}")
            table.append((s_name, e_name, len(bad)))
    L.note("starts crossed with stops: (start, stop, wrong of the tries)", table)


def escape(P):
    """Escape pressed three times in the middle of a dictation into a terminal: it is the app's key, not VOCO's."""
    ref = L.reference(L.LONGER); before = L.terminal_text(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2))
    voice = L.play(L.clip(L.LONGER[0])); time.sleep(5)
    for _ in range(3): L.q.chord("esc"); time.sleep(1.2)
    on = L.recording(); voice.wait(); time.sleep(.7); T.press(); got = L.settle(L.terminal_text, before, 30)[len(before):]; time.sleep(1.2)
    e = L.wer(ref, got.replace("\x1b", " "))
    L.check("Escape in the app while dictating: the dictation goes on and its words arrive whole", live and on and not L.recording() and e <= .34, f"live={live} listening-after-escape={on} wer={e:.2f} got={got!r}")
    if L.recording(): T.press(); time.sleep(3)


def two_stops(P, stop):
    """Two different stops in the same moment. One start and one stop must be all VOCO makes of it, unless its own
    trace shows the second landed after it was back at rest (then it is a new start, and is counted)."""
    names = [n for n in stop if n != "shortcut" and n != "panel menu Stop"]; ref = L.reference(L.SHORT); rows, bad = [], []
    def button(down): L.q.q("input-send-event", events=[{"type": "btn", "data": {"button": "left", "down": down}}])
    for other in names:
        for i in range(P.get("both_reps", 4)):
            before, m = L.terminal_text(), T.mark(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2)); L.say(L.SHORT, gap=0); time.sleep(.5)
            if other == "pill click":
                at = T.pill("Stop dictation")
                if not at: L.note("two stops at once: no pill to click", i); T.press(); time.sleep(3); continue
                L.q.move(at[0] + 40, at[1] + 40); time.sleep(.05); L.q.move(at[0], at[1]); time.sleep(.25)
                if i % 2: T.press(); button(True); time.sleep(.05); button(False)
                else: button(True); time.sleep(.05); button(False); T.press()
                time.sleep(.2); L.q.move(640, 420)
            else:
                # The command and the tray are asked from inside the computer, which takes a few tenths of a second: the press lands around it.
                t = threading.Thread(target=stop[other]); t.start(); time.sleep(.1 + .13 * i); T.press(); t.join(30)
            got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(2.0); still = L.recording(); ev = T.quiet(m, 1.5, 12); c = T.tally(ev)
            stops_at = [t_ for e, _, t_ in ev if e in ("eval_toggle_entered", "dictation_recording_stopped")]
            rows.append((other, i, c["emitted"], c["starts"], c["stops"], int(still), stops_at[-1] - stops_at[1] if len(stops_at) > 2 else None))
            if not live or not L.good(ref, got) or (still and c["starts"] < 2) or (not still and c["starts"] > c["stops"]) or T.unhanded(c): bad.append((other, i, f"live={live} still={still} got={got!r} {T.line(c)}"))
            if L.recording(): T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .5)
            time.sleep(2.3)
    L.check(f"two stops at once (the shortcut with {', '.join(names) or 'nothing else here'}): the words arrive whole and VOCO's view matches the microphone", not bad, f"{bad}")
    L.note("two stops at once: (other stop, try, toggles, starts, stops, listening afterwards, ms between the two in VOCO's trace)", rows)
    again = [r for r in rows if r[5]]
    L.note("two stops at once that left VOCO listening (the second came after it was back at rest and started a new dictation)", f"{len(again)} of {len(rows)}: {again}")


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now(); start, stop = ways()
    L.note("ways to start and stop here", f"start: {list(start)}; stop: {list(stop)}")
    crossed(P, start, stop); escape(P); two_stops(P, stop)
    who = T.people()
    L.check("mix: one VOCO and one speech worker, no command left running", who["voco"] == 1 and who["workers"] == 1 and not who["toggles"], who)
    L.check("mix: nothing crashed", not L.crashes(since), L.crashes(since))
    L.q.click(640, 420); time.sleep(.5); T.one_dictation("mix: the next dictation is whole")
    L.close_terminal()
