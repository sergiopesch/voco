"""ui_screen.py: the size and scale of the person's screen, as Settings > Displays changes them. Prints JSON.
  ui_screen.py show                 the current mode and scale, and the modes on offer
  ui_screen.py set WIDTHxHEIGHT [SCALE]   that mode (made up with cvt in an X11 session if the screen doesn't offer it) and scale
GNOME is asked through Mutter's DisplayConfig, as its Settings app does, on Wayland and X11; the other X11 desktops through
xrandr, with the scale in the desktop's own setting (Cinnamon: scaling-factor; Xfce: Gdk/WindowScalingFactor; MATE: window-scaling-factor)."""
import json, os, re, subprocess, sys, gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


def sh(c):
    p = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=30); return (p.stdout + p.stderr).strip()


out = {"session": os.environ.get("XDG_SESSION_TYPE"), "desktop": os.environ.get("XDG_CURRENT_DESKTOP", "")}
want = re.fullmatch(r"(\d+)x(\d+)", sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == "set" else None
scale = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
if "GNOME" in out["desktop"].upper():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    def call(method, args=None):
        return bus.call_sync("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig", method, args, None, Gio.DBusCallFlags.NONE, 15000, None).unpack()
    def read():
        serial, monitors, logical, props = call("GetCurrentState")
        (connector, *_), modes, _ = monitors[0]
        current = next((m for m in modes if m[6].get("is-current")), modes[0])
        out.update(connector=connector, mode=f"{current[1]}x{current[2]}", scale=logical[0][2] if logical else None,
                   layout=props.get("layout-mode"), modes=sorted({f"{m[1]}x{m[2]}" for m in modes}, key=lambda s: [-int(v) for v in s.split("x")]), scales={f"{m[1]}x{m[2]}": list(m[5]) for m in modes})
        return serial, connector, modes
    serial, connector, modes = read()
    def offered(): return any(m[1] == int(want[1]) and m[2] == int(want[2]) for m in modes)
    if want and not offered() and out["session"] == "x11":      # a size this screen doesn't offer, made up as an X11 session can
        line = re.search(r"Modeline\s+\S+\s+(.*)", sh(f"cvt {want[1]} {want[2]} 60")); name = f"lab{sys.argv[2]}"; port = re.search(r"^(\S+) connected", sh("xrandr --current"), re.M)
        if line and port: out["made"] = sh(f"xrandr --newmode {name} {line[1]}; xrandr --addmode {port[1]} {name}; sleep 2"); serial, connector, modes = read()
    if want:
        mode = max((m for m in modes if m[1] == int(want[1]) and m[2] == int(want[2])), key=lambda m: m[3], default=None)
        if mode is None: out["error"] = f"the screen offers no {sys.argv[2]}"
        elif not any(abs(s - scale) < .01 for s in mode[5]): out["error"] = f"{sys.argv[2]} offers the scales {list(mode[5])}, not {scale}"
        else:
            try:
                call("ApplyMonitorsConfig", GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 2, [(0, 0, scale, 0, True, [(connector, mode[0], {})])], {})))
                read(); out["set"] = True
            except GLib.Error as e: out["error"] = e.message[:300]
elif os.environ.get("DISPLAY"):
    def read():
        x = sh("xrandr --current")
        m = re.search(r"^(\S+) connected", x, re.M); cur = re.search(r"current (\d+) x (\d+)", x)
        out.update(connector=m[1] if m else None, mode=f"{cur[1]}x{cur[2]}" if cur else None, modes=re.findall(r"^\s+(\d+x\d+)", x, re.M)[:40])
        return m[1] if m else None
    connector = read()
    de = out["desktop"].upper()
    def set_scale(n):
        if "XFCE" in de: return sh(f"xfconf-query -c xsettings -p /Gdk/WindowScalingFactor -n -t int -s {n}")
        if "MATE" in de: return sh(f"gsettings set org.mate.interface window-scaling-factor {n}")
        if "CINNAMON" in de: return sh(f"gsettings set org.cinnamon.desktop.interface scaling-factor {n}")
        return "no scale setting known for this desktop"
    def get_scale():
        if "XFCE" in de: return sh("xfconf-query -c xsettings -p /Gdk/WindowScalingFactor")
        if "MATE" in de: return sh("gsettings get org.mate.interface window-scaling-factor")
        if "CINNAMON" in de: return sh("gsettings get org.cinnamon.desktop.interface scaling-factor")
        return ""
    if want and connector:
        name = sys.argv[2]
        if name not in out["modes"]:
            line = re.search(r"Modeline\s+\S+\s+(.*)", sh(f"cvt {want[1]} {want[2]} 60"))
            if line: name = f"lab{name}"; out["made"] = sh(f"xrandr --newmode {name} {line[1]}; xrandr --addmode {connector} {name}")
        r = sh(f"xrandr --output {connector} --mode {name}")
        if r: out["error"] = r[:300]
        out["scale_set"] = set_scale(int(scale)); read(); out["set"] = not r
    out["scale"] = get_scale()
else: out["error"] = "no way known to change this session's screen"
print(json.dumps(out))
