"""How VOCO's windows look and fit when the desktop is not the default one: large text, high contrast, a light and a
dark desktop, animations off, a small screen, a 200 % screen. For each: the popover and Settings are shown, measured
against the screen (is the whole window on it, does anything reach past the window's edge) and photographed; every
page of Settings on the hard ones. The desktop's settings are changed while VOCO runs, as a person changes them, and
put back at the end.
params: looks (names from LOOKS to run, default all that this desktop has), pages (looks whose every page is photographed)."""
import hashlib, subprocess, time
import vmlib as L
from scenarios import ui_common as C

PAGES = ("Settings", "My words", "Shortcut", "Updates", "Help")
G = "gsettings set org.gnome.desktop.interface"
GNOME = L.DE == "gnome"
XS = "xfconf-query -c xsettings -p"
# name: (how to set it, how to undo it, screen size or None, scale)
LOOKS = {
    "large-text-125": (f"{G} text-scaling-factor 1.25" if L.DE != "xfce" else f"{XS} /Xft/DPI -n -t int -s 120", "gsettings reset org.gnome.desktop.interface text-scaling-factor" if L.DE != "xfce" else f"{XS} /Xft/DPI -n -t int -s 96", None, 1),
    "large-text-150": (f"{G} text-scaling-factor 1.5" if L.DE != "xfce" else f"{XS} /Xft/DPI -n -t int -s 144", "gsettings reset org.gnome.desktop.interface text-scaling-factor" if L.DE != "xfce" else f"{XS} /Xft/DPI -n -t int -s 96", None, 1),
    "high-contrast": ("gsettings set org.gnome.desktop.a11y.interface high-contrast true" if L.DE != "xfce" else f"{XS} /Net/ThemeName -s HighContrast", "gsettings reset org.gnome.desktop.a11y.interface high-contrast" if L.DE != "xfce" else f"{XS} /Net/ThemeName -r", None, 1),
    "dark": (f"{G} color-scheme prefer-dark", "gsettings reset org.gnome.desktop.interface color-scheme", None, 1),
    "light": (f"{G} color-scheme prefer-light", "gsettings reset org.gnome.desktop.interface color-scheme", None, 1),
    "no-animations": (f"{G} enable-animations false", "gsettings reset org.gnome.desktop.interface enable-animations", None, 1),
    "1024x768": (None, None, "1024x768", 1),
    "1024x600": (None, None, "1024x600", 1),
    "800x600": (None, None, "800x600", 1),
    "1366x768": (None, None, "1366x768", 1),
    "1920x1080-200": (None, None, "1920x1080", 2),
}
DEFAULT = ["large-text-125", "large-text-150", "high-contrast", "no-animations", "1024x768", "800x600", "1920x1080-200"] + (["1024x600"] if L.SESSION == "x11" else []) + (["dark"] if GNOME else [])


def fits(label, nodes):
    """Is the whole window on the screen, and does any control reach past the window's sides?"""
    f = C.frame(nodes); w = C.voco_window(C.state()) if L.SESSION == "x11" else None
    if not f: return L.check(f"{label}: the window is known to assistive technology", False, C.surface(nodes))
    # On GNOME X11 the frame assistive technology tells of is a title bar higher than the window, so there the X server is asked.
    size = (w["w"], w["h"]) if w else (f[2] * C.SCALE, f[3] * C.SCALE)
    if w: place = (w["x"], w["y"], w["w"], w["h"]); on = w["x"] >= 0 and w["y"] >= 0 and w["x"] + w["w"] <= C.W and w["y"] + w["h"] <= C.H
    else: place = None; on = size[0] <= C.W and size[1] <= C.H - 30 * C.SCALE
    L.check(f"{label}: the whole window is on the screen", on, f"window {size[0]}x{size[1]} pixels at scale {C.SCALE}{', at ' + str(place) if place else ''} on a {C.W}x{C.H} screen")
    if C.surface(nodes) == "settings":
        # Never squeezed: its own 1040x760, or as much of it as the screen has beside a panel.
        want = (min(C.PANEL[0] * C.SCALE, C.W) - 4, min(C.PANEL[1] * C.SCALE, C.H - 100 * C.SCALE) - 4); L.check(f"{label}: it has the size it asks for, or the screen's", size[0] >= want[0] and size[1] >= want[1], f"{size} where at least {want} fits")
        if C.SCALE == 1 and "large-text" not in label: L.check(f"{label}: the page shows its top", C.at_top(nodes) is True, C.at_top(nodes))
    wide = [(n["role"], n["name"][:30], n["in"]) for n in C.controls(nodes) if n.get("in") and n["in"][2] > 0 and (n["in"][0] < 0 or n["in"][0] + n["in"][2] > f[2] + 1)]
    L.check(f"{label}: no control reaches past the window's sides", not wide, wide[:8])
    low = [(n["name"][:30], n["in"]) for n in C.controls(nodes) if n.get("in") and n["in"][3] > 0 and n["in"][1] + n["in"][3] > f[3] + 1]
    if low: L.note(f"{label}: controls below the window's lower edge (reached by scrolling, if the page scrolls)", low[:8])
    return on


def look(name, every_page):
    C.ensure_hidden(); time.sleep(.6)
    took = C.show("launcher"); C.park(); time.sleep(.5); nodes = C.tree()
    if took is None or C.surface(nodes) != "popover":
        C.shot(f"looks-{name}-no-popover"); return L.check(f"{name}: the popover opens", False, f"{took} {C.surface(nodes)}")
    fits(f"{name} popover", nodes); C.shot(f"looks-{name}-popover")
    C.press("Settings"); time.sleep(3); C.park(); nodes = C.tree()
    if C.surface(nodes) != "settings": C.shot(f"looks-{name}-no-settings"); return L.check(f"{name}: Settings opens", False, C.surface(nodes))
    fits(f"{name} Settings", nodes); C.shot(f"looks-{name}-settings")
    if every_page:
        for page in PAGES[1:]:
            C.press(page); time.sleep(1.2); C.park(); nodes = C.tree(); fits(f"{name} {page}", nodes); C.shot(f"looks-{name}-{page.replace(' ', '-').lower()}")
        C.press("Settings"); time.sleep(.6)
    ok = C.press("Hide to tray"); time.sleep(1.2)
    L.check(f"{name}: Hide to tray can be reached and hides the window", ok and C.hidden(), C.surface())


def motion():
    """VOCO opened from the launcher shows its popover while its speech worker is still starting, with a working mark
    that turns. With the desktop's animations off (reduced motion) the mark must stand still."""
    rows = {}
    for label, cmd in (("on", "gsettings reset org.gnome.desktop.interface enable-animations"), ("off", f"{G} enable-animations false")):
        L.me(cmd); time.sleep(1.5); C.ensure_hidden(); L.quit_voco(); time.sleep(1.5); C.park(); bare = C.dump("motion-bare")
        n = C.count(C.state(), "interactive_surface_shown"); L.start_voco(); L.wait("VOCO", L.voco_pid, 20, .2); time.sleep(.4); C.open_popover("command"); s = C.wait_count("interactive_surface_shown", n, 20, .15)     # a cold start stays in the tray; the second start asks for the window
        files = [C.dump(f"motion-{label}-{i}") for i in range(10)]; words = C.texts()
        top = 36; box = C.bbox(bare, files[0], (0, top, C.W, C.H - top)); seen = set()
        for f in files:
            if box: seen.add(hashlib.md5(subprocess.run(["convert", f, "-crop", f"{box[2]}x{box[3]}+{box[0]}+{box[1]}", "+repage", "rgb:-"], capture_output=True).stdout).hexdigest())
        rows[label] = (len(seen), s is not None, box, [w for w in words if len(w) < 60][:8])
        box and C.shot(f"looks-motion-{label}", box)
        L.ready(90); time.sleep(6); C.ensure_hidden()
    L.me("gsettings reset org.gnome.desktop.interface enable-animations"); L.log("motion:", rows)
    if rows["on"][0] < 4: return L.note("reduced motion in VOCO's window", f"the starting popover showed nothing moving even with animations on, so this says nothing: {rows}")
    L.check("with the desktop's animations off, nothing turns in VOCO's starting popover", rows["off"][0] <= 2, f"different pictures in ten looks: {rows['on'][0]} with animations, {rows['off'][0]} without; {rows}")


def run(P):
    C.trace(); start = C.screen(); L.log("the screen at the start:", start)
    if L.me("gsettings get org.gnome.desktop.interface enable-animations")[0] == 0 and P.get("motion", True): C.part("motion", motion)
    names = P.get("looks", DEFAULT); pages = P.get("pages", ["large-text-150", "1920x1080-200", "1024x600" if L.SESSION == "x11" else "800x600"])
    try:
        for name in names:
            do, undo, size, scale = LOOKS[name]
            if do is None and size is None: continue
            if size:
                r = C.screen(size, scale)
                if not r.get("set") or r.get("dump") != size:
                    L.note(f"{name}: this screen can be set so", f"{ {k: r.get(k) for k in ('error', 'mode', 'scale', 'dump', 'made', 'scale_set')} }; offered {r.get('modes')}"); C.screen("1280x800", 1); C.SCALE = 1; continue
                C.SCALE = scale; time.sleep(4)
            else: L.me(do, quiet=False); time.sleep(3)
            L.log(f"== {name}: screen {C.W}x{C.H} scale {C.SCALE}")
            C.part(name, look, name, name in pages)
            C.ensure_hidden()
            if size: back = C.screen("1280x800", 1); C.SCALE = 1; L.log("screen back:", {k: back.get(k) for k in ("mode", "scale", "dump", "error")}); time.sleep(4)
            else: L.me(undo, quiet=False); time.sleep(2)
        # Back on the first screen: does the window come where it used to?
        C.part("back to the first screen", look, "back", False)
    finally:
        for _, undo, _, _ in LOOKS.values():
            if undo: L.me(undo + " 2>/dev/null; true")
        if (C.W, C.H) != (1280, 800): C.screen("1280x800", 1)
        C.SCALE = 1; C.ensure_hidden()
    L.check("the screen is as it was", (C.W, C.H) == (1280, 800), f"{C.W}x{C.H}")
