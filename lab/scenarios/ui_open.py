"""Settings opened straight from VOCO's place in the panel (GNOME's top-bar button, or the tray menu's Settings), again
and again, at the moments a person does it: the first time after VOCO started and showed its popover, on the heels of
a popover, after a dictation, and once more a little later. Seen once on Fedora 44 GNOME Wayland: the page came
squeezed to the popover's 420x380 in the screen's top-left corner; seen each time on Debian 13 GNOME X11: the page
came scrolled to its bottom, "Hide to tray" cut off. For each opening: how large the page is, for assistive technology
and on the screen itself, and whether it shows its top, after 1.5 s and, when it is wrong, again after 6 s. In a
Wayland session the second half runs with WAYLAND_DEBUG, and a wrong one's sizes as GTK and the compositor agreed them
go to the log. params: times (32), wire (True: the half with WAYLAND_DEBUG), size (a screen size to do it on)."""
import time
import vmlib as L
from scenarios import ui_common as C

KINDS = ("first after four popovers", "on the heels of a popover", "after a dictation", "again")
WIRE = "/tmp/voco-wayland.log"


def start_told():
    """Starts VOCO with what it and the compositor say to each other written to a file."""
    L.quit_voco(); time.sleep(1); L.me(f"rm -f {WIRE}; systemctl --user reset-failed lab-voco 2>/dev/null; systemctl --user stop lab-voco 2>/dev/null; "
        + f"systemd-run --user --collect -q --unit={L.free_unit('lab-voco')} " + (f"-p KillMode=process -p StandardOutput=append:{WIRE} -p StandardError=append:{WIRE} -E WAYLAND_DEBUG=1 -E VOCO_PERFORMANCE_LOG=1 -- voco"), quiet=False)
    L.ready(90); time.sleep(6)


def popover_once(settle=.5):
    d = C.count(C.state(), "interactive_surface_dismissed"); ok = C.show("command", settle=.4) is not None
    L.q.chord("esc"); C.wait_count("interactive_surface_dismissed", d, 3, .1); time.sleep(settle); return ok


def ask():
    """A click on the top-bar button, or the tray menu's Settings. Returns whether VOCO says it showed a window."""
    n = C.count(C.state(), "interactive_surface_shown"); p = C.pill() if L.DE == "gnome" else None
    if p: C.click(*C.centre(p))
    else: C.menu("Settings")
    ok = C.wait_count("interactive_surface_shown", n, 8, .15) is not None; C.park(); return ok


def measure(bare):
    """The page's size for assistive technology, the window's, and the box of what changed on the screen."""
    nodes = C.tree(); doc = next((n["at"] for n in nodes if n["role"] == "document web" and n.get("at")), None); top = 36 * C.SCALE
    w = C.voco_window(C.state()) if L.SESSION == "x11" else None
    return {"surface": C.surface(nodes), "frame": C.frame(nodes), "page": doc, "x11": w and (w["w"], w["h"], w["x"], w["y"]), "screen": C.bbox(bare, C.dump("open-now"), (0, top, C.W, C.H - top)), "top": C.at_top(nodes)}


def right(m):
    s, d, f = m["screen"], m["page"], m["frame"]
    if m["x11"]: f = (0, 0, *m["x11"][:2])      # on GNOME X11 the frame assistive technology tells of is a title bar higher than the window
    return m["surface"] == "settings" and bool(s and d and f) and d[2] >= 1000 and d[3] >= 700 and abs(d[2] - f[2]) <= 2 and abs(d[3] - f[3]) <= 2 and s[2] >= 900 * C.SCALE and s[3] >= 600 * C.SCALE


def run(P):
    """On a screen of another size if params ask for one (size): GNOME on Wayland maximises Settings on the lab's own 1280x800, and a page that fits can't come scrolled."""
    if P.get("size"): L.log("screen:", {k: v for k, v in C.screen(P["size"], 1).items() if k not in ("modes", "scales")})
    try: openings(P)
    finally:
        if P.get("size"): L.log("screen back:", {k: v for k, v in C.screen("1280x800", 1).items() if k not in ("modes", "scales")})


def openings(P):
    C.trace(); C.ensure_hidden(); L.me("gsettings set org.gnome.desktop.interface cursor-blink false 2>/dev/null; true")
    n = int(P.get("times", 32)); rows, told = [], False; C.open_term()
    for i in range(n):
        kind = KINDS[i % 4]; C.ensure_hidden()
        if P.get("wire", True) and L.SESSION == "wayland" and i == n // 2: start_told(); told = True
        if kind == KINDS[0]:
            if i and i != n // 2: start_told() if told else C.restart_voco()
            for _ in range(4): popover_once(); time.sleep(.3)
            time.sleep(1.5)
        elif kind == KINDS[2]: C.term_has_keyboard() or C.click(640, 420); time.sleep(.4); L.dictate(C.term_text, L.SHORT); time.sleep([.5, 3][i // 4 % 2])
        C.park(); bare = C.dump("open-bare")
        if kind == KINDS[1]: popover_once([0, .3, .8, 1.6][i // 4 % 4])
        if told: L.me(f": > {WIRE}")
        shown = ask(); time.sleep(1.5); m = measure(bare); ok = shown and right(m); rows.append((i, kind, ok, m))
        if not ok:
            bad = sum(not r[2] for r in rows); bad <= 4 and C.shot(f"open-wrong-{i}"); time.sleep(4.5); m2 = measure(bare); rows[-1] += (m2,); L.log("WRONG", i, kind, "shown", shown, "after 1.5 s", m, "after 6 s", m2)
            L.log("VOCO's own trace:", L.me(f"tail -12 {L.STATE_DIR}/hotkey-trace.jsonl | cut -c1-260")[1])
            if told: L.log("between VOCO and the compositor:\n" + L.me(f"grep -aE 'xdg_|geometry|wl_surface.*(attach|enter|scale)|viewport|configure' {WIRE} | cut -c1-170 | head -120", keep=16000)[1])
            bad <= 2 and C.shot(f"open-wrong-{i}-later")
            if m2["surface"] == "settings": C.click(C.W // 2, C.H // 2); time.sleep(1); L.log("after a click in the middle of the screen:", measure(bare))
        elif i < 2: C.shot(f"open-right-{i}"); L.log("a right one:", m)
        if m["surface"] == "settings" and m["top"] is False and sum(r[3]["top"] is False for r in rows) <= 2: C.shot(f"open-scrolled-{i}")
    wrong = [r for r in rows if not r[2]]
    L.log("every opening:\n" + "\n".join(map(str, rows)))
    L.check(f"Settings opened {n} times straight from the panel: the page fills its window each time", not wrong, f"{len(wrong)} of {n} wrong: {[(r[0], r[1], r[3]['page'], r[3]['screen']) for r in wrong][:10]}; by moment {({k: sum(r[1] == k for r in wrong) for k in KINDS})}")
    stays = [r for r in wrong if len(r) > 4 and not right(r[4])]
    L.note("of the wrong ones, still wrong six seconds later", f"{len(stays)} of {len(wrong)}")
    C.ensure_hidden(); C.close_term()
    down = [(r[0], r[1]) for r in rows if r[3]["surface"] == "settings" and r[3]["top"] is not True]
    L.check(f"Settings opened {n} times straight from the panel: it shows its page from the top", not down, f"{len(down)} of {n} scrolled down: {down[:12]}")
    if told: C.restart_voco()
