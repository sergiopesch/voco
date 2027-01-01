"""Where VOCO's window is when the person isn't looking at it. In an X11 session the hidden window stays mapped:
its size, place and hints as the window manager sees them; whether it shows in the task bar, the pager or Alt+Tab;
whether it paints anything on the screen, with the compositor on and off; whether a click passes through it. On
every desktop: a dictation never moves the keyboard out of the terminal; when the window in front closes after
the popover was used, the keyboard goes to the other real window and not to VOCO's hidden one; a VOCO that starts takes
the keyboard from nobody; GNOME's overview finds VOCO by name and opens it. params: fallback (3 rounds after the
popover), overview (3), starts (3), parts (names of the parts to run; default all of this desktop's)."""
import time
import vmlib as L
from scenarios import ui_common as C

SHELLS = "gnome-shell,xfce4-panel,mate-panel,plasmashell,cinnamon,xfwm4,marco,kwin"
X11 = L.SESSION == "x11"


def switcher(label):
    """Holds Alt, presses Tab, and reads what the switcher lists."""
    L.q.key("alt", True); time.sleep(.1); L.q.chord("tab", .05); time.sleep(1.2)
    words = L.screen_words(); found = [(n["app"], n["role"], n["name"]) for n in C.find("VOCO", SHELLS) if "showing" in n["states"]]; C.shot(f"windows-alt-tab-{label}")
    L.q.key("alt", False); time.sleep(.8); return words, found


def hidden_facts():
    s = C.state(); x = s.get("x") or {}; w = C.voco_window(s)
    L.log("VOCO's windows:", x.get("voco")); L.log("active", x.get("active"), "focus", x.get("focus"), "work area", x.get("work"), "screen", x.get("screen"))
    L.log("clients:", x.get("clients")); L.me("wmctrl -l -x -G 2>&1 | head -20", quiet=False)
    if not w: return L.check("the hidden window is known to the X server", False, x.get("voco"))
    # It keeps a small see-through square at the corner that lets clicks through (Mutter keeps it below its top bar); painted() clicks and looks there.
    L.check("hidden, VOCO's window is no more than a 200 pixel square in the screen's corner", w["w"] <= 200 and w["h"] <= 200 and w["x"] <= 0 and w["y"] <= 40, f"{w['w']}x{w['h']} at {w['x']},{w['y']}, {w['map']}")
    L.check("hidden, it asks to be left out of the task bar and the pager", "SKIP_TASKBAR" in w["state"] and "SKIP_PAGER" in w["state"], f"state {w['state']!r} type {w['type']!r} desktop {w['desktop']!r}")
    act = (x.get("active") or {}).get("id"); foc = (x.get("focus") or {}).get("id")
    L.check("hidden, it is neither the active window nor the one with the keyboard", w["id"] not in (act, foc) and int(w["id"], 16) not in (int(act or "0", 16), int(foc or "0", 16)), f"window {w['id']} active {x.get('active')} focus {x.get('focus')}")
    return w


def lists():
    """The task bar, the pager and Alt+Tab with a terminal and an editor open."""
    bar = [(n["app"], n["role"], n["name"], n["at"]) for n in C.find("VOCO", SHELLS) if "showing" in n["states"]]
    L.log("what the panels call VOCO:", bar); C.shot("windows-panel")
    second_window(); words, found = switcher("hidden"); close_second(); C.click(640, 420); time.sleep(.5)
    L.check("Alt+Tab doesn't list VOCO's hidden window", "VOCO" not in words.split() and not any(r in ("push button", "list item", "icon", "label") and n == "VOCO" for _, r, n in found), f"on the screen: {' '.join(w for w in words.split() if 'VOCO' in w.upper())!r}; assistive technology: {found}")
    tasks = [b for b in bar if b[1] in ("toggle button", "push button", "list item") and b[2] == "VOCO"]
    L.note("a panel button called exactly VOCO (the tray icon may be one)", tasks)


def reaches(label, letter, under=(50, 92)):
    """A click in the screen's corner, where the hidden window lies, must reach the terminal moved there."""
    C.click(640, 720); time.sleep(.5); away = C.typed(C.term_text, "z"); C.click(*under); time.sleep(.5); got = C.typed(C.term_text, letter)
    L.check(f"{label}: a click in the screen's corner reaches the window there", letter in got, f"typed after a click elsewhere: {away!r}; after the click in the corner: {got!r}; focus {(C.state().get('x') or {}).get('focus')}")


def painted():
    """With VOCO hidden, is anything of it on the screen? Compared with VOCO gone, the compositor on and then off."""
    off = {"xfce": "xfconf-query -c xfwm4 -p /general/use_compositing -s false", "mate": "gsettings set org.mate.Marco.general compositing-manager false", "kde": "qdbus org.kde.KWin /Compositor suspend || qdbus-qt5 org.kde.KWin /Compositor suspend"}.get(L.DE)
    on = {"xfce": "xfconf-query -c xfwm4 -p /general/use_compositing -s true", "mate": "gsettings set org.mate.Marco.general compositing-manager true", "kde": "qdbus org.kde.KWin /Compositor resume || qdbus-qt5 org.kde.KWin /Compositor resume"}.get(L.DE)
    C.click(640, 420); time.sleep(.4); L.me("xdotool getactivewindow windowmove 0 0 2>&1; sleep 1; xdotool getactivewindow getwindowgeometry", quiet=False); time.sleep(1)
    corner = (0, 0, 260, 260); reaches("with the compositor", "k"); a2 = b2 = None
    if off:
        L.me(off, quiet=False); time.sleep(3); reaches("without a compositor", "m")
        # The windows people see, with no compositor to blend their see-through edges.
        C.show("launcher"); C.park(); time.sleep(.6); C.shot("windows-popover-no-compositor"); C.press("Settings"); time.sleep(2.5); C.park(); C.shot("windows-settings-no-compositor"); C.ensure_hidden(); time.sleep(1.5)
        C.park(); a2 = C.dump("painted-a2"); C.shot("windows-corner-no-compositor", corner, 300); L.me(on, quiet=False); time.sleep(3)
    C.park(); a1 = C.dump("painted-a1"); C.shot("windows-corner-composited", corner, 300)
    w = C.voco_window(C.state()); L.log("hidden window now", w)
    L.quit_voco(); time.sleep(2.5); C.park(); b1 = C.dump("painted-b1")
    if off: L.me(off, quiet=False); time.sleep(3); C.park(); b2 = C.dump("painted-b2"); L.me(on, quiet=False); time.sleep(3)
    d1 = C.differs(a1, b1, corner); L.check("hidden, VOCO paints nothing in the screen's corner", d1 == 0, f"{d1} pixels of the corner differ between VOCO hidden and VOCO gone; box {C.bbox(b1, a1, corner)}")
    if off:
        d2 = C.differs(a2, b2, corner); L.check("hidden, VOCO paints nothing in the screen's corner with the compositor off", d2 == 0, f"{d2} pixels differ; box {C.bbox(b2, a2, corner)}")
        if d2: C.shot("windows-corner-no-compositor-voco-gone", corner, 300)
    L.start_voco(); L.ready(90); time.sleep(8)


def steady(n=5):
    """Plain dictations: the terminal must not lose the keyboard at any moment of them."""
    rows = []
    for i in range(n):
        t = C.guest_time(); got, ref, live = L.dictate(C.term_text, L.SHORT); time.sleep(1); f = C.term_focus(t)
        rows.append((live, round(L.wer(ref, got), 2), [g for _, g in f]))
    # In an X11 session the shortcut's own grab takes the keyboard for a moment at each press and gives it back.
    kept = [r[0] and (False not in r[2] if not X11 else not r[2] or r[2][-1] is True and r[2].count(False) <= 2) for r in rows]
    L.check(f"{n} dictations: the terminal keeps the keyboard", all(kept), rows)
    L.check(f"{n} dictations: the words arrive", all(r[1] <= .34 for r in rows), rows)


def second_window():
    t, run = L.terminal_command("sleep 98765"); L.app(run, "lab-term2"); time.sleep(4); return t
def close_second(): L.me("pkill -f '[s]leep 98765'; true"); time.sleep(3)     # its program ends, so its window closes; Ptyxis is one program for all its windows


def fallback(P):
    """The window in front closes: where does the keyboard go? Once plainly, then again and again after the popover was shown and hidden over that window."""
    rows = {}
    for label in ("plain", *(f"after the popover, {i + 1}" for i in range(P.get("fallback", 3)))):
        C.click(640, 420); time.sleep(.5); a = C.typed(C.term_text, "a")
        second_window(); b = C.typed(C.term_text, "b")          # goes to the second window
        if label != "plain":
            shown = C.show("launcher"); L.q.chord("esc"); time.sleep(1.5); hid = C.hidden(); C.ensure_hidden(); c = C.typed(C.term_text, "c"); L.log("popover over the second window: shown", shown, "hidden by Escape", hid, "typed c reached the first terminal:", c)
        close_second(); x = C.state().get("x") or {}; d = C.typed(C.term_text, "d")
        got, ref, live = L.dictate(C.term_text, L.SHORT)
        rows[label] = {"first terminal had the keyboard": "a" in a, "second window took it": "b" not in b, "after the second closed, a letter reached the first": "d" in d, "then a dictation arrived there": live and L.good(ref, got),
                       "active": (x.get("active") or {}).get("WM_CLASS"), "focus": (x.get("focus") or {}).get("WM_CLASS"), "focus events": [g for _, g in C.term_focus()][-4:]}
        if "d" not in d: C.shot(f"windows-fallback-{label.replace(' ', '-')}")
        C.ensure_hidden(); C.click(640, 420); time.sleep(.5)
    L.log("focus fallback:", rows)
    plain = rows["plain"]; pop = [r for k, r in rows.items() if k != "plain"]
    if not (plain["second window took it"] and plain["after the second closed, a letter reached the first"]):
        return L.note("where the keyboard goes when the window in front closes", f"this desktop doesn't hand it to the other window even without VOCO's popover: {rows}")
    L.check("after the popover was used, the keyboard still goes to the other window when the one in front closes", all(r["after the second closed, a letter reached the first"] for r in pop), f"{sum(r['after the second closed, a letter reached the first'] for r in pop)} of {len(pop)}; {rows}")
    L.check("and the next dictation arrives there", all(r["then a dictation arrived there"] for r in pop), f"{sum(r['then a dictation arrived there'] for r in pop)} of {len(pop)}")


def starts(P):
    """VOCO started while the person types in a terminal, as at sign-in or after an update: the keyboard must stay where it is."""
    rows = []
    for i in range(P.get("starts", 3)):
        C.ensure_hidden(); L.quit_voco(); time.sleep(1.5); C.term_has_keyboard() or C.click(640, 420); time.sleep(.6); t = C.guest_time(); before = C.term_text(); L.start_voco()
        for c in "abcdefghij" * 2: L.q.chord(c, .03); time.sleep(.5)
        L.ready(60); time.sleep(4); got = C.term_text()[len(before):]; rows.append((got, [g for _, g in C.term_focus(t)]))
    L.check(f"{len(rows)} starts of VOCO while the person types: every letter stays in the terminal", all(r[0] == "abcdefghij" * 2 and False not in r[1] for r in rows), rows)


def overview(P):
    for i in range(P.get("overview", 3)): overview_once(i)


def overview_once(i):
    """GNOME's overview: VOCO by name, and no window of VOCO's among the windows."""
    C.ensure_hidden(); L.q.chord("meta_l"); time.sleep(2); i == 0 and C.shot("windows-overview")
    seen = [(n["role"], n["name"], n["at"]) for n in C.find("VOCO", "gnome-shell") if "showing" in n["states"]]
    L.note("the overview before a search (a window or a running app called VOCO would be a fault)", seen)
    L.q.type("voco"); time.sleep(2.2); i == 0 and C.shot("windows-overview-search")
    hits = [(n["role"], n["name"]) for n in C.find("VOCO", "gnome-shell") if "showing" in n["states"]]
    n = C.count(C.state(), "interactive_surface_shown"); L.q.chord("ret"); s = C.wait_count("interactive_surface_shown", n, 10); time.sleep(1); surf = C.surface()
    L.check("GNOME's overview finds VOCO by name and opens it", s is not None and surf == "popover", f"search shows {hits}; then {surf}")
    if surf != "popover": C.shot("windows-overview-after"); L.q.chord("esc"); time.sleep(.5); L.q.chord("esc"); time.sleep(1)
    f = C.focus(); L.note("the popover opened from the overview has the keyboard focus on", f and (f["role"], f["name"]))
    L.q.chord("esc"); time.sleep(1.2); L.check("Escape closes the popover opened from the overview", C.hidden(), C.surface()); C.ensure_hidden()


def run(P):
    C.trace(); C.ensure_hidden(); time.sleep(1); L.me("gsettings set org.gnome.desktop.interface cursor-blink false 2>/dev/null; true")
    C.open_term(); C.park()
    parts = {"hidden": ("hidden window", hidden_facts), "lists": ("task bar and Alt+Tab", lists), "steady": ("dictations keep the keyboard where it is", steady),
             "fallback": ("focus when the window in front closes", fallback, P), "starts": ("starts keep the keyboard where it is", starts, P), "overview": ("overview", overview, P), "painted": ("painted", painted)}
    for name in P.get("parts", [n for n in parts if (X11 or n not in ("hidden", "painted")) and (L.DE == "gnome" or n != "overview")]): C.part(*parts[name])
    C.ensure_hidden(); close_second(); C.close_term()
