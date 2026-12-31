"""A new person's whole journey on this desktop, start to finish: the package removed again, the guided installer typed
into the desktop's own terminal (password included), this branch's package over the release it installed, first-run
setup walked on the screen, a restart, VOCO started at login with its tray icon or panel, voco --check-desktop-input,
then the launcher and the popover (Escape, a click elsewhere, the keyboard back where it was) and every Settings page,
in light and in dark. What VOCO's docs promise for this desktop must hold at each step; every screen is photographed."""
import base64, json, re, subprocess, time, traceback
import vmlib as L

GNOME, COMPOSITOR, X11 = L.DE == "gnome", L.DE in ("sway", "hyprland"), L.SESSION == "x11"
PKGFILE = "/root/voco.rpm" if L.FAMILY == "fedora" else "/root/voco.deb"
TRACE = "~/.local/state/voco/hotkey-trace.jsonl"
PANEL = "voco-panel@sergiopesch.com"
READY = "Desktop input helpers are ready. VOCO pastes into whichever app has keyboard focus."
ENTRY = "[Desktop Entry]\nType=Application\nName=VOCO\nComment=Start VOCO when you sign in\nExec=voco\nTryExec=voco\nIcon=voco\nTerminal=false\nNoDisplay=true\nStartupNotify=false\nX-GNOME-Autostart-enabled=true"


# ── Hands ───────────────────────────────────────────────────────────────
SHIFTED = {"_": "minus", "$": "4", "?": "slash", ">": "dot", "<": "comma", "|": "backslash", "~": "grave_accent", '"': "apostrophe", ":": "semicolon",
           "(": "9", ")": "0", "+": "equal", "*": "8", "!": "1", "@": "2", "#": "3", "%": "5", "^": "6", "&": "7", "{": "bracket_left", "}": "bracket_right"}
PLAIN = {"[": "bracket_left", "]": "bracket_right", "\\": "backslash", "`": "grave_accent"}
def typed(text):
    """Types on the computer's keyboard, as on a US layout: everything a shell command needs."""
    for c in text:
        if c in SHIFTED: L.q.chord("shift+" + SHIFTED[c], .03); time.sleep(.03)
        elif c in PLAIN: L.q.chord(PLAIN[c], .03); time.sleep(.03)
        else: L.q.type(c)


# ── Eyes ────────────────────────────────────────────────────────────────
def crop(name, x=0, y=0, w=1280, h=800, scale=100, quality=60):
    """A part of the screen at its own size (or larger), where the lab's screenshot is too small to read."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", name); p = f"{L.W}/{name}"
    try:
        L.q.q("screendump", filename=p + ".png", format="png")
        subprocess.run(["convert", p + ".png", "-crop", f"{w}x{h}+{x}+{y}", "+repage", "-resize", f"{scale}%", "-quality", str(quality), p + ".jpg"], check=True)
        print(f"SHOT {name} {base64.b64encode(open(p + '.jpg', 'rb').read()).decode()}", flush=True)
    except Exception as e: L.log("no screenshot", name, e)
def bars(name):
    """The top and bottom edges of the screen at twice their size: where a tray icon or the GNOME panel lives."""
    crop(name + "-top", 0, 0, 1280, 44, 200, 80); crop(name + "-bottom", 0, 752, 1280, 48, 200, 80)
def on_screen(*phrases):
    w = L.screen_words().lower()
    return all(p.lower() in w for p in phrases)


TREE = r'''
import json, gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib
def walk(n, d=0):
    if n is None or d > 45: return
    yield n, d
    try: kids = [n.get_child_at_index(i) for i in range(min(n.get_child_count(), 300))]
    except GLib.Error: return
    for k in kids: yield from walk(k, d + 1)
desk, out = Atspi.get_desktop(0), []
for i in range(desk.get_child_count()):
    a = desk.get_child_at_index(i)
    if not a or "voco" not in (a.get_name() or "").lower(): continue
    for n, d in walk(a):
        try:
            s = n.get_state_set()
            if not s.contains(Atspi.StateType.SHOWING): continue
            text, box = "", None
            try:
                c = Atspi.Text.get_character_count(n)
                if c: text = Atspi.Text.get_text(n, 0, min(c, 700))
            except Exception: pass
            try: e = n.get_extents(Atspi.CoordType.WINDOW); box = [e.x, e.y, e.width, e.height]
            except Exception: pass
            out.append({"d": d, "role": n.get_role_name(), "name": (n.get_name() or "").strip(), "text": (text or "").strip(), "box": box,
                        "focused": s.contains(Atspi.StateType.FOCUSED), "active": s.contains(Atspi.StateType.ACTIVE), "enabled": s.contains(Atspi.StateType.SENSITIVE)})
        except GLib.Error: pass
print("TREE" + json.dumps(out))
'''
def tree():
    """What VOCO's window shows, through AT-SPI: each showing element's role, name, text and place in the window."""
    for l in L.py(TREE, timeout=40)[1].splitlines():
        if l.startswith("TREE"):
            try: return json.loads(l[4:])
            except ValueError: break
    return []
def lines(t):
    seen, out = set(), []
    for n in t:
        s = (n["name"] or n["text"]).replace("\ufffc", "").strip()
        if s and (n["role"], s) not in seen: seen.add((n["role"], s)); out.append(f"{' ' * min(n['d'], 14)}{n['role']}: {s[:400]}")
    return "\n".join(out)
def has(t, name): return any(n["name"] == name or n["text"] == name for n in t)
def said(t): return " ".join(dict.fromkeys((n["text"] or n["name"]).replace("\ufffc", " ") for n in t if n["text"] or n["name"]))
def frame(t): return next((n["box"] for n in t if n["role"] in ("frame", "window") and n["box"] and n["box"][2] > 0), None)
def outside(t):
    """Elements with words that reach beyond VOCO's window: text a person can't see."""
    f, bad = frame(t), []
    if not f: return bad
    for n in t:
        b, s = n["box"], n["name"] or n["text"]
        if not b or not s or b[2] <= 0 or b[3] <= 0 or n["role"] in ("frame", "window", "application"): continue
        if b[0] < -2 or b[1] < -2 or b[0] + b[2] > f[2] + 2 or b[1] + b[3] > f[3] + 2: bad.append(f"{n['role']} {s[:50]!r} at {b} in {f[2]}x{f[3]}")
    return bad
def look(tag, shot=True):
    time.sleep(1.2); t = tree(); L.log(f"{tag} shows (window {frame(t)})\n" + lines(t)); out = outside(t)
    if out: L.note(f"{tag}: words beyond the window's edge", "; ".join(out)[:1200])
    if shot: L.q.shot(tag)
    return t


# ── VOCO's own record of what it did (VOCO_HOTKEY_TRACE=1: events, no words) ──
def mark():
    m = re.search(r"(\d+)\s*$", L.me(f"cat {TRACE} 2>/dev/null | wc -l")[1])
    return int(m[1]) if m else 0
def events(since=0):
    out = []
    for l in L.me(f"tail -n +{since + 1} {TRACE} 2>/dev/null | tail -c 300000")[1].splitlines():
        try: out.append(json.loads(l)["event"])
        except (ValueError, KeyError, TypeError): pass
    return out
def happened(since, name, seconds=10): return bool(L.wait(name, lambda: name in events(since), seconds, .4))
def this_run():
    """The events of the VOCO that runs now: those after its start."""
    ev = events(max(0, mark() - 4000)); starts = [i for i, e in enumerate(ev) if e == "app_start"]
    return ev[starts[-1]:] if starts else ev


NOTIFY = """#!/bin/sh
if command -v dbus-monitor >/dev/null; then exec dbus-monitor --session "interface='org.freedesktop.Notifications',member='Notify'"
else exec busctl --user monitor --match "interface='org.freedesktop.Notifications',member='Notify'"; fi
"""
def watch_notices():
    L.me("cat > ~/notify.sh; chmod +x ~/notify.sh; systemctl --user stop lab-notify 2>/dev/null; systemd-run --user --collect -q --unit=lab-notify -p StandardOutput=file:/tmp/lab-notify.log -- /home/tester/notify.sh", stdin=NOTIFY)
def notices():
    """The desktop notifications sent since the last sign-in, as their texts."""
    return L.me("grep -aE '^ +(string|STRING) \"' /tmp/lab-notify.log 2>/dev/null | grep -avE '\"(urgency|desktop-entry|sender-pid|x-.*|image-.*|default|transient|resident|category|suppress-sound|sound-.*|action-icons)\"|\"\"' | sed -E 's/^ +(string|STRING) //' | tail -40 | cut -c1-300")[1]


# ── The desktop's own ways ──────────────────────────────────────────────
def shells(): return [l.split()[0] for l in L.sh("ps -u tester -o tty=,comm= | grep -E '^pts/[0-9]+ +(bash|zsh)$'")[1].splitlines() if l.startswith("pts/")]
def open_shell():
    """A terminal window with a shell, opened the way this desktop offers one. Returns (how, its tty)."""
    before = set(shells()); ways = []
    def came():
        new = L.wait("a terminal", lambda: set(shells()) - before, 12, 1)
        return sorted(new)[0] if new else None
    def search(): L.q.chord("meta_l"); time.sleep(2.5); L.q.type("terminal"); time.sleep(2.5); L.q.chord("ret")
    if L.DE == "sway": ways.append(("Super+Enter", lambda: L.q.chord("meta_l+ret")))
    if not COMPOSITOR: ways += [("Ctrl+Alt+T", lambda: L.q.chord("ctrl+alt+t"))]
    if GNOME or L.DE in ("kde", "cinnamon", "cinnamon-wayland"): ways.append(("the app menu's search", search))
    for how, do in ways:
        do(); tty = came()
        if tty: time.sleep(2.5); return how, tty
        L.q.chord("esc"); time.sleep(1)
    t = L.me(L.TERMS)[1].split("/")[-1]; L.app(t, "lab-shell"); tty = came(); time.sleep(2.5)
    return (f"{t}, started for the person", tty) if tty else (None, None)
def close_shell(tty):
    if tty: L.sh(f"pkill -HUP -t {tty}; sleep 1; pkill -KILL -t {tty}; true")
def keys_reach_shell(tag):
    """Types a command; True when the person's shell ran it, so their terminal had the keyboard."""
    f = f"/tmp/keys-{tag}"; L.me(f"rm -f {f}"); L.q.chord("ctrl+c"); time.sleep(.4); typed(f"touch {f}\n")   # Ctrl+C: a clean prompt, whatever a stray Escape began
    return bool(L.wait(f"the keys of {tag}", lambda: L.me(f"test -e {f}")[0] == 0, 6, .5))


def click_near(word, spot, seconds=8):
    """Clicks the word that stands nearest to a place on the screen, right of it: the terminal shows the same words as a menu."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        L.q.q("screendump", filename=f"{L.W}/near.png", format="png"); found = []
        for scale in (100, 150, 200, 300):
            subprocess.run(["convert", f"{L.W}/near.png", "-colorspace", "Gray", "-resize", f"{scale}%", f"{L.W}/near2.png"])
            for r in subprocess.run(["tesseract", f"{L.W}/near2.png", "-", "--psm", "11", "tsv"], capture_output=True, text=True).stdout.splitlines()[1:]:
                r = r.split("\t")
                if len(r) > 11 and r[11].strip().lower() == word.lower():
                    x, y, w, h = map(int, r[6:10]); found.append(((x + w // 2) * 100 // scale, (y + h // 2) * 100 // scale))
        found = [f for f in found if f[0] > spot[0] + 40 and abs(f[1] - spot[1]) < 260]   # a submenu opens beside its group
        if found:
            at = min(found, key=lambda f: abs(f[0] - spot[0]) + 3 * abs(f[1] - spot[1])); L.q.click(*at); L.log("clicked", word, "at", at, "beside", spot); return True
        time.sleep(1)
    L.log("no", word, "beside", spot); return False
def menu_launch(what="voco"):
    """Opens a program from this desktop's own launcher, as a person does. Returns how, or None where there is none."""
    if GNOME or L.DE in ("kde", "cinnamon", "cinnamon-wayland"):
        L.q.chord("meta_l"); time.sleep(2.5); L.q.type(what); time.sleep(2.5); L.q.chord("ret"); return "the app menu's search"
    if L.DE in ("xfce", "mate"):
        # The menu at the panel's corner, its Multimedia (Xfce) or Sound & Video (MATE) group, then VOCO.
        if L.click_words("Applications", 8):
            time.sleep(1.5)
            group = L.click_words("Multimedia", 4, find=True) or L.click_words("Video", 4, find=True)
            if group:
                L.q.click(*group); time.sleep(1.5); L.q.shot("menu-open")
                if click_near("VOCO", group): return "the Applications menu"
            L.q.shot("menu-not-found"); L.q.chord("esc"); time.sleep(.5); L.q.chord("esc"); time.sleep(.5)
        if L.DE == "xfce":
            L.q.chord("alt+f3"); time.sleep(3); L.q.type(what); time.sleep(2); L.q.shot("appfinder"); L.q.chord("ret"); return "Xfce's application finder"
    return None
def gio_launch():
    """What a desktop's launcher does: GIO starts the desktop entry by its name. The gio command reads the file itself and
    never tells the program which entry it was, so VOCO takes such a cold start for a start in the tray."""
    L.me("cat > /tmp/launch.py", stdin=f"try:\n    from gi.repository import GioUnix as G; G.DesktopAppInfo\nexcept (ImportError, AttributeError): from gi.repository import Gio as G\nG.DesktopAppInfo.new_from_filename('{L.ENTRY}').launch([], None)\n")
    return L.me("systemd-run --user --collect -q -p KillMode=process -- /usr/bin/python3 /tmp/launch.py")
def awake():
    """No idle blanking or lock while the lab only looks: AT-SPI presses and OCR aren't a person at the keyboard."""
    if L.DE == "xfce": L.me("xfconf-query -c xfce4-screensaver -p /saver/idle-activation/enabled -n -t bool -s false; xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/dpms-enabled -n -t bool -s false; xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/blank-on-ac -n -t int -s 0; true")
    if L.DE == "mate": L.me("gsettings set org.mate.screensaver idle-activation-enabled false; gsettings set org.mate.power-manager sleep-display-ac 0 2>/dev/null; true")
    if X11: L.me("xset s off -dpms 2>&1 || true")


MENU = r'''
import sys, json
from gi.repository import Gio, GLib
bus = Gio.bus_get_sync(Gio.BusType.SESSION); pid, want = int(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else ""
def call(dest, path, iface, method, args=None): return bus.call_sync(dest, path, iface, method, args, None, Gio.DBusCallFlags.NONE, 5000, None).unpack()
out = {"watcher": False, "host": None, "items": [], "voco": None}
try:
    get = lambda p: call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", ("org.kde.StatusNotifierWatcher", p)))[0]
    out["items"] = list(get("RegisteredStatusNotifierItems")); out["watcher"] = True; out["host"] = bool(get("IsStatusNotifierHostRegistered"))
except GLib.Error as e: out["error"] = e.message[:200]
names = [n for n in call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames")[0] if n.startswith(":")]
for name in names:
    try:
        if call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)))[0] != pid: continue
    except GLib.Error: continue
    paths = [i.partition("/")[2] for i in out["items"] if i.startswith(name + "/")]
    for path in ["/" + p for p in paths] or ["/StatusNotifierItem"]:
        try: props = call(name, path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)))[0]
        except GLib.Error: continue
        v = {"bus": name, "path": path, "registered": bool(paths)}
        for k in ("Id", "Title", "Status", "Category", "IconName", "IconThemePath", "Menu", "XAyatanaLabel"): v[k] = props.get(k)
        labels = []
        def walk(node, depth=0):
            ident, p, kids = node
            if p.get("label") or p.get("type") == "separator": labels.append([ident, p.get("label", "---").replace("_", ""), p.get("enabled", True), p.get("visible", True), depth])
            for k in kids: walk(k, depth + 1)
        try: walk(call(name, v["Menu"], "com.canonical.dbusmenu", "GetLayout", GLib.Variant("(iias)", (0, -1, [])))[1])
        except GLib.Error as e: v["menu_error"] = e.message[:200]
        v["labels"] = labels; out["voco"] = v
        hit = [l for l in labels if l[1] == want]
        if want and hit:
            call(name, v["Menu"], "com.canonical.dbusmenu", "Event", GLib.Variant("(isvu)", (hit[0][0], "clicked", GLib.Variant("i", 0), 0))); out["clicked"] = want
print("MENU" + json.dumps(out))
'''
def tray(click=""):
    """VOCO's tray icon as the desktop's tray sees it (StatusNotifier), its menu's lines, and optionally a click on one."""
    for l in L.py(MENU, timeout=40, args=f"{L.voco_pid() or 0} {click!r}" if click else f"{L.voco_pid() or 0}")[1].splitlines():
        if l.startswith("MENU"):
            try: return json.loads(l[4:])
            except ValueError: break
    return {}


def dark(on):
    """The desktop's dark or light style, set the way its own settings do."""
    s = "prefer-dark" if on else "default"
    if L.DE == "kde": return L.me(f"plasma-apply-colorscheme {'BreezeDark' if on else 'BreezeLight'} 2>&1 | tail -1; plasma-apply-desktoptheme {'breeze-dark' if on else 'default'} 2>&1 | tail -1", quiet=False)
    if L.DE == "xfce": return L.me(f"xfconf-query -c xsettings -p /Net/ThemeName -s {'Adwaita-dark' if on else 'Adwaita'}; xfconf-query -c xsettings -p /Net/ThemeName", quiet=False)
    if L.DE == "mate": return L.me(f"t=$(gsettings get org.mate.interface gtk-theme); echo was $t; gsettings set org.mate.interface gtk-theme {'Adwaita-dark' if on else 'Adwaita'}; gsettings set org.mate.Marco.general theme {'Adwaita-dark' if on else 'Adwaita'} 2>/dev/null; true", quiet=False)
    if L.DE.startswith("cinnamon"): return L.me(f"gsettings set org.cinnamon.desktop.interface gtk-theme {'Adwaita-dark' if on else 'Adwaita'}; gsettings set org.x.apps.portal color-scheme {s} 2>/dev/null; gsettings set org.gnome.desktop.interface color-scheme {s} 2>/dev/null; true", quiet=False)
    return L.me(f"gsettings set org.gnome.desktop.interface color-scheme {s}; gsettings set org.gnome.desktop.interface gtk-theme {'Adwaita-dark' if on else 'Adwaita'} 2>/dev/null; gsettings get org.gnome.desktop.interface color-scheme", quiet=False)


# ── The journey ─────────────────────────────────────────────────────────
def facts(P, S):
    out = L.me("""echo desktop=$XDG_CURRENT_DESKTOP session=$XDG_SESSION_TYPE; for c in 'gnome-shell --version' 'xfce4-session --version' 'xfce4-panel --version' 'mate-session --version' 'marco --version' 'cinnamon --version' 'plasmashell --version' 'sway --version' 'hyprctl version' 'lxqt-session --version' 'budgie-desktop --version'; do $c 2>/dev/null | head -2; done
pactl info | grep 'Server Name'; xclip -version 2>&1 | head -1; wl-copy --version 2>&1 | head -1; ldd --version | head -1; python3 --version; sudo --version | head -1; grep -c -w -E 'avx2' /proc/cpuinfo""", quiet=False)[1]
    L.note("the desktop", out)


def clean(P, S):
    """Back to a computer that never had VOCO: the lab installed this branch's package to bring it here."""
    S["branch"] = L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1]; L.quit_voco()
    if L.FAMILY == "fedora": rc, out = L.sh("dnf -y remove voco 2>&1 | tail -12", timeout=600)
    else:
        # Exactly what installing VOCO brought, so the installer has the same work as on a new computer.
        last = L.sh("grep '^Install: ' /var/log/apt/history.log | tail -1")[1]; deps = sorted(set(re.findall(r"([a-z0-9][a-z0-9+.-]+):(?:amd64|all) \(", last)))
        if "voco" not in deps: deps = ["voco"]
        L.log("VOCO came with", deps); rc, out = L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get purge -y " + " ".join(deps) + " 2>&1 | tail -12", timeout=600)
    left = L.sh(f"ls -d /usr/bin/voco /usr/lib/voco /usr/share/voco /usr/share/applications/VOCO.desktop /usr/lib/udev/rules.d/70-voco-uinput.rules /usr/lib/modules-load.d/voco-uinput.conf /usr/share/gnome-shell/extensions/{PANEL} /usr/libexec/voco-* /usr/share/ibus/component/voco* /usr/share/polkit-1/actions/*voco* /etc/opt/chrome/native-messaging-hosts/*voco* /etc/chromium/native-messaging-hosts/*voco* 2>/dev/null; command -v voco")[1]
    L.check("removing the package takes all of its files", rc == 0 and not left.strip(), f"left: {left!r}; {out[-500:]}")
    L.me("rm -rf ~/.config/voco ~/.local/state/voco ~/.local/share/voco ~/.cache/voco ~/.config/autostart/voco-login.desktop /tmp/installer.rc")
    if GNOME: L.py("from gi.repository import Gio\ns = Gio.Settings.new('org.gnome.shell'); s.set_strv('enabled-extensions', [x for x in s.get_strv('enabled-extensions') if 'voco' not in x]); Gio.Settings.sync(); print(s.get_strv('enabled-extensions'))")
    # VOCO's own records of what it does (events and timings, never words), in every kind of session.
    L.sh("grep -q VOCO_HOTKEY_TRACE /etc/environment 2>/dev/null || printf 'VOCO_HOTKEY_TRACE=1\\nVOCO_PERFORMANCE_LOG=1\\n' >> /etc/environment")
    L.me("mkdir -p ~/.config/environment.d; printf 'VOCO_PERFORMANCE_LOG=1\\nVOCO_HOTKEY_TRACE=1\\n' > ~/.config/environment.d/voco-lab.conf")
    if COMPOSITOR: L.me("grep -q HOTKEY_TRACE ~/start-voco || sed -i 's/VOCO_PERFORMANCE_LOG=1/VOCO_PERFORMANCE_LOG=1 VOCO_HOTKEY_TRACE=1/' ~/start-voco")
    if L.DE == "kde": L.me("command -v kwriteconfig6 >/dev/null && { kwriteconfig6 --file kscreenlockerrc --group Daemon --key Autolock false; kwriteconfig6 --file kwalletrc --group Wallet --key Enabled false; }; true")
    if P.get("password", True): L.sh("sed -i 's/NOPASSWD://g' /etc/sudoers.d/*; grep -rh tester /etc/sudoers.d/ | head -3; sudo -K", quiet=False)   # sudo asks, as on a person's computer
    L.restart(); watch_notices(); awake()
    L.note("before the installer", L.me("command -v voco; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#' | tr '\\n' ' '; lsmod | grep -c uinput")[1])


def sudo_asking():
    """A sudo that has started nothing yet: it waits for the password."""
    return L.sh("for p in $(pgrep -x sudo; pgrep -x sudo-rs); do [ -z \"$(pgrep -P $p)\" ] && ps -o pid=,args= -p $p; done 2>/dev/null")[1].strip()


def installer(P, S):
    L.put(L.REPO / "install", "voco-install")   # where the docs' wget saves it
    how, S["tty"] = open_shell(); L.note("the person's terminal", f"opened by {how}, on {S['tty']}")
    if not how: L.q.shot("no-terminal"); return L.check("the guided installer, typed into the desktop's terminal", False, "no terminal opened")
    L.q.shot("terminal"); typed("bash voco-install; echo rc=$? > /tmp/installer.rc\n")
    t0, asked, last, shots, moments = time.monotonic(), 0, "", 0, (3, 8, 16, 30, 60, 110, 180, 300, 500)
    while time.monotonic() - t0 < 900:
        time.sleep(1.5); el = time.monotonic() - t0
        if L.me("test -e /tmp/installer.rc")[0] == 0: break
        w = sudo_asking()
        if w and w == last and asked < 3:
            crop(f"installer-asks-{asked}"); L.log("sudo asks:", w); typed("tester\n"); asked += 1; last = ""; time.sleep(4); L.q.shot(f"installer-after-password-{asked}"); continue
        last = w
        if shots < len(moments) and el > moments[shots]: L.q.shot(f"installer-{moments[shots]}s"); shots += 1
    took = time.monotonic() - t0; time.sleep(2.5); crop("installer-end"); rc = L.me("cat /tmp/installer.rc 2>/dev/null")[1].strip(); words = L.screen_words()
    version = L.sh("dpkg-query -W -f='${Version} ${db:Status-Abbrev}' voco 2>/dev/null || rpm -q voco")[1]
    ok = L.check("the guided installer, typed into the desktop's terminal, ends with status 0", rc == "rc=0", f"{rc or 'never ended'} after {took:.0f} s; sudo asked {asked} time(s); installed: {version}; the screen then: {words[-700:]}")
    if P.get("password", True): L.check("the installer asks for the password once", asked == 1, f"asked {asked} time(s)")
    if not rc: L.sh("pkill -f '[v]oco-install'; true")
    if not ok and L.VERSION not in version:
        L.sh("echo 'tester ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/99-lab")
        r2, o2 = L.me("cd ~ && VOCO_INSTALL_PLAIN=1 bash voco-install", 900); L.check("the installer in plain lines over the session, as a fallback", r2 == 0, o2[-1200:])
    # Its last step opens VOCO for the voice test.
    pid = L.wait("VOCO, opened by the installer", L.voco_pid, 25); time.sleep(8); t = look("installer-opened-voco")
    L.check("the installer opens VOCO on its first setup screen", bool(pid) and (has(t, "Continue") or on_screen("Continue")), f"pid {pid}; " + lines(t)[:500])
    out = L.me("voco --version; voco --check-desktop-input; echo check-desktop-input=$?; voco --check-panel; echo check-panel=$?; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#' | tr '\\n' ' '", quiet=False)[1]
    L.check("after the installer, voco --check-desktop-input passes", "check-desktop-input=0" in out and READY in out, out[-600:])
    if GNOME: L.check("the installer turned the GNOME panel on, for the next sign-in", "Sign out and back in" in out or "sign out and back in" in out or "loads the next time you sign in" in out, out[-500:])
    time.sleep(14); L.q.shot("installer-released-setup-later")
    L.note("notices while the released version shows its first setup screen", notices())


def branch_over(P, S):
    S["released"] = L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1]; L.quit_voco(); time.sleep(1.5); crop("installer-last-words")   # the terminal again, without VOCO's window over it
    rc, out = L.pm_install(PKGFILE, reinstall=True); now = L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1]
    if now != S.get("branch") and L.FAMILY == "fedora":
        L.note("dnf reinstall left the released program", out[-600:]); rc, out = L.sh("rpm -Uvh --replacepkgs --replacefiles /root/voco.rpm 2>&1 | tail -5", timeout=600); now = L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1]
    L.check("this branch's package installs over the released one", rc == 0 and now == S.get("branch") and now != S.get("released"), f"released {S.get('released')} branch {S.get('branch')} now {now}; {out[-400:]}")


def walk_setup(tag):
    """First-run setup as a person walks it, a photograph of each screen. Returns (reached Done, the last screen's words)."""
    t = look(f"setup-{tag}-1-english"); last = ""
    ok = L.press("Continue", 40); look(f"setup-{tag}-2-test")
    ok = ok and L.press("Start test", 40)
    if ok:
        time.sleep(1.2); speech = L.play(L.clip(L.LONGER[0])); time.sleep(8); look(f"setup-{tag}-3-listening"); speech.wait(); time.sleep(.6)
        ok = L.press("Finish test"); time.sleep(3); t = look(f"setup-{tag}-4-heard"); heard = said(t)
        L.check(f"setup ({tag}): the voice test shows the words", L.wer(L.reference(L.LONGER), heard) < 1.0 and any(w in heard.upper() for w in L.words(L.reference(L.LONGER))[:8]), heard[:400])
        L.note(f"setup ({tag}): notices that came while it is open", notices())
        ok = ok and L.press("Continue", 30); t = look(f"setup-{tag}-5-words")
        L.check(f"setup ({tag}): My words offers the account's name", "Alex Rivers" in said(t) or any("Alex Rivers" in (n["text"] + n["name"]) for n in t), said(t)[:400])
        ok = ok and L.press("Skip for now", 30); time.sleep(1.5); t = look(f"setup-{tag}-6-last"); last = said(t)
        ok = ok and (L.press("Done", 15) or L.press("Check desktop setup", 5) and L.press("Done", 10))
    time.sleep(3); L.q.shot(f"setup-{tag}-7-after-done")
    return ok, last


def first_setup(P, S):
    # The terminal the person used is the app they come from; it should have the keyboard again afterwards.
    typed("clear\n"); time.sleep(.5); S["shell-before"] = keys_reach_shell("before-setup")
    how = menu_launch(); pid = L.wait("VOCO from the launcher", L.voco_pid, 20)
    if not pid: L.q.shot("launcher-opened-nothing"); L.note("opening VOCO from the desktop's launcher", f"{how}: nothing started, so GIO's own launch stands in"); gio_launch(); pid = L.wait("VOCO", L.voco_pid, 25)
    shown = L.wait("setup's first screen", lambda: has(tree(), "Continue") or on_screen("Continue"), 45, 2)
    L.check("a first start from the launcher shows setup", bool(pid and shown), f"by {how}")
    ok, last = walk_setup("light"); S["last"] = last
    L.check("setup, from first launch to Done", ok, L.me(f"cat {L.CONFIG_DIR}/config.json")[1][:600]); L.note("setup's last screen says", last[:1500])
    if not ok:
        L.q.shot("setup-stuck"); L.log(lines(tree())); L.quit_voco(); time.sleep(2); L.seed_config(); gio_launch(); L.ready(60); time.sleep(6)
    if COMPOSITOR:
        L.check("setup gives the compositor's line and never says VOCO starts by itself", ("exec voco" in last or "exec-once = voco" in last) and "starts by itself" not in last, last[-500:])
    else:
        L.check("setup says VOCO is running and starts at sign-in", "VOCO is running now, and starts by itself each time you sign in" in last, last[-500:])
    entry = L.me("cat ~/.config/autostart/voco-login.desktop 2>&1")[1]
    L.check("setup leaves VOCO's one startup entry", entry.strip() == ENTRY and ok, entry[:400])
    t = tree(); f = frame(t)
    L.check("Done hides the window", not on_screen("Your voice, ready") and not (f and f[2] > 250), f"window {f}")
    if S.get("shell-before"): L.check("after Done the keyboard is back in the terminal the person came from", keys_reach_shell("after-done"), "")
    else: L.note("the terminal didn't have the keyboard before setup, so the hand-back wasn't tried")
    L.note("notices so far", notices())


def login_start(P, S):
    if not L.OWN_KEY: L.bind_f8()
    close_shell(S.get("tty")); L.restart(); watch_notices(); awake(); pid = L.ready(90); time.sleep(22)
    L.check("VOCO starts at sign-in with its speech worker", bool(pid), L.me("pgrep -af '[s]tream_worker.py' | cut -c1-120; ls ~/.config/autostart/")[1])
    L.q.shot("after-sign-in"); bars("after-sign-in"); t = tree(); f = frame(t); ev = this_run()
    L.check("a start at sign-in opens no window", not on_screen("Hide to tray") and "interactive_surface_shown" not in ev and not (f and f[2] > 250), f"window {f}; events {ev[-12:]}")
    out = L.me("voco --check-desktop-input; echo check-desktop-input=$?; voco --check-panel; echo check-panel=$?; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#' | tr '\\n' ' '", quiet=False)[1]
    L.check("after signing in, voco --check-desktop-input passes", "check-desktop-input=0" in out and READY in out, out[-500:])
    S["tray"] = tr = tray(); v = tr.get("voco") or {}
    L.note("VOCO's tray icon as the desktop sees it", json.dumps({k: (v if k != "voco" else {x: y for x, y in (v or {}).items() if x != "labels"}) for k, v in tr.items()})[:900])
    L.note("the tray menu's lines", " | ".join(f"{'' if e else '(off) '}{l}" for _, l, e, vis, _ in v.get("labels", []) if vis))
    if GNOME:
        info = L.me(f"gnome-extensions info {PANEL} 2>&1 | grep -E 'State|Version|Enabled'; gnome-extensions list --enabled | grep -c ubuntu-appindicators")[1]
        L.check("after signing in again the GNOME panel is on and attached", "Live panel bars and Stop are active" in out, f"{out[:300]} | {info}")
    elif L.DE == "hyprland": L.note("Hyprland has no bar of its own, so no tray", str(tr.get("host")))
    else: L.check("VOCO's tray icon is with the desktop's tray", bool(tr.get("host") and v.get("registered")), json.dumps(tr)[:500])
    if X11: L.note("the recorder an X11 session chose at sign-in", L.me("(journalctl --user -b --no-pager -o cat 2>/dev/null; cat ~/.xsession-errors 2>/dev/null) | grep -a 'PipeWire serials' | tail -3")[1])
    L.note("notices since signing in", notices())
    # The first dictation of the session, into the desktop's terminal, with nothing disturbing it: a screenshot in the middle
    # of speech stops the virtual computer for a moment. The tray or panel while VOCO listens is photographed in the next one.
    if L.open_terminal():
        before = L.terminal_text(); L.toggle(); time.sleep(1.2); live = L.recording(); who = L.me("pactl list source-outputs | grep -E 'application.name|application.process.binary' | tr -s ' \\t\\n' ' '")[1]
        L.say(L.SHORT); time.sleep(.7); L.toggle()
        got = L.settle(L.terminal_text, before)[len(before):]
        L.check("the first dictation after signing in arrives", live and L.good(L.reference(L.SHORT), got), f"live={live} got={got!r} recorder: {who}")
        if not (live and L.good(L.reference(L.SHORT), got)): L.q.shot("first-dictation"); L.log("VOCO said:\n" + L.voco_log(30)); L.log("its timing log", L.perf_events("dictation_|speech_quality", 40))
        L.toggle(); time.sleep(.8); speech = L.play(L.clip(L.LONGER[0])); time.sleep(1.1); bars("listening"); time.sleep(1); bars("listening-later"); speech.wait(); time.sleep(.7); L.toggle(); time.sleep(3)
        L.close_terminal()


def popover_state(m):
    """What VOCO says and what the eye sees once a popover should be up."""
    t = tree(); f = frame(t); ev = events(m)
    return {"shown": "interactive_surface_shown" in ev, "focus": "popover_focus_gained" in ev, "seen": on_screen("Hide to tray"), "size": f[2:] if f else None, "has": has(t, "Hide to tray")}


def popover(P, S):
    n = P.get("popovers", 4); how, S["tty"] = open_shell()
    if not how: return L.check("a terminal for the popover's checks", False, "none opened")
    typed("clear; echo ELSEWHERE\n"); time.sleep(1.5); spot = L.click_words("ELSEWHERE", 8, find=True) or (640, 420)
    L.q.click(*spot); time.sleep(.5); base = keys_reach_shell("pop-base"); under = 410 < spot[0] < 870 and 190 < spot[1] < 610   # the popover opens in the middle of the screen
    L.note("the terminal beside the popover", f"opened by {how}; a click at {spot}{', which the popover may cover' if under else ''}; it takes keys: {base}")
    rows, real = [], True
    for i in range(n):
        m = mark(); by = menu_launch() if real else None
        if by and not happened(m, "launcher_activation_requested", 8):
            L.q.shot(f"launcher-missed-{i}"); L.q.chord("esc"); time.sleep(.5); L.q.chord("esc"); L.note("the desktop's launcher didn't reach VOCO", f"{by}, try {i}; GIO's own launch stands in from here"); real = False; by = None
        if not by: gio_launch(); by = "GIO's launch"
        happened(m, "interactive_surface_shown", 12); time.sleep(1.3); st = popover_state(m)
        if i == 0: look("popover"); crop("popover-full")
        way = "Escape" if i % 2 == 0 else "a click elsewhere"; m2 = mark()
        if way == "Escape": L.q.chord("esc")
        else: L.q.click(*spot)
        closed = happened(m2, "interactive_surface_dismissed", 6); time.sleep(.8); gone = not on_screen("Hide to tray"); keys = keys_reach_shell(f"pop{i}")
        rows.append({"by": by, **st, "way": way, "closed": closed, "gone": gone, "keys": keys}); L.log("popover", i, rows[-1])
        if not (closed and gone): L.q.shot(f"popover-stayed-{i}"); L.press("Hide to tray", 4); time.sleep(1)
    def count(f, of=None): of = rows if of is None else of; return f"{sum(1 for r in of if f(r))} of {len(of)}"
    detail = "; ".join(f"{r['by']}: shown={r['shown']} seen={r['seen']} focus={r['focus']} size={r['size']} {r['way']}: closed={r['closed']} gone={r['gone']} keys={r['keys']}" for r in rows)
    esc, away = [r for r in rows if r["way"] == "Escape"], [r for r in rows if r["way"] != "Escape"]
    L.check("a launcher click opens the popover while VOCO runs", all(r["shown"] and (r["seen"] or r["has"]) for r in rows), count(lambda r: r["shown"] and (r["seen"] or r["has"])) + "; " + detail)
    if any(r["size"] for r in rows): L.check("the popover has its own size, 420 by 380", all(r["size"] and abs(r["size"][0] - 420) <= 4 and abs(r["size"][1] - 380) <= 4 for r in rows), str([r["size"] for r in rows]))
    else: L.note("the popover's size", "AT-SPI shows nothing of VOCO's window here, so it wasn't measured")
    L.check("Escape closes the popover", all(r["closed"] and r["gone"] for r in esc), count(lambda r: r["closed"] and r["gone"], esc))
    L.check("a click elsewhere closes the popover", all(r["closed"] and r["gone"] for r in away), count(lambda r: r["closed"] and r["gone"], away))
    L.check("after the popover closes the keyboard is in the terminal again", all(r["keys"] for r in rows), count(lambda r: r["keys"]))
    # The command a second time, from the terminal: "present the existing idle app".
    m = mark(); typed("voco\n"); shown = happened(m, "interactive_surface_shown", 12); time.sleep(1.3); m2 = mark(); L.q.chord("esc"); closed = happened(m2, "interactive_surface_dismissed", 6)
    L.check("voco typed in a terminal while it runs presents the popover, and Escape closes it", shown and closed, f"shown={shown} closed={closed} keys after={keys_reach_shell('pop-cmd')}"); typed("clear\n")   # the word voco must not stay on the screen: OCR would find it instead of the menu's
    # Open VOCO, in the tray's menu; Hide to tray, in the popover.
    v = (tray() or {}).get("voco") or {}
    if any(l[1] == "Open VOCO" for l in v.get("labels", [])):
        m = mark(); tray("Open VOCO"); shown = happened(m, "interactive_surface_shown", 12); time.sleep(1.3); st = popover_state(m); m2 = mark(); hid = L.press("Hide to tray", 8); closed = happened(m2, "interactive_surface_dismissed", 6)
        L.check("Open VOCO in the tray menu shows the popover, and Hide to tray hides it", shown and hid and closed, f"{st} hid={hid} closed={closed} keys after={keys_reach_shell('pop-tray')}")
    # VOCO not running: the launcher starts it with the popover (on Xfce's menu, in the tray, and a second click opens it).
    L.quit_voco(); time.sleep(1.5); m = mark(); by = menu_launch() if real else None
    if not by: gio_launch(); by = "GIO's launch"
    pid = L.wait("VOCO from the launcher", L.voco_pid, 25); shown = happened(m, "interactive_surface_shown", 40); time.sleep(1.5); st = popover_state(m); L.q.shot("popover-at-start")
    xfce_menu = L.DE == "xfce" and by == "the Applications menu"
    if L.DE == "xfce" and by == "Xfce's application finder": L.note("Xfce's application finder while VOCO isn't running", f"pid={pid} popover={shown} {st}")
    elif xfce_menu: L.check("Xfce's menu starts VOCO in the tray without a window, as the docs say", bool(pid) and not shown, f"{by}: {st}")
    else: L.check("a launcher click while VOCO isn't running starts it with the popover", bool(pid) and shown and (st["seen"] or st["has"]), f"{by}: {st}")
    if xfce_menu and not shown:
        L.ready(60); time.sleep(3); m = mark(); menu_launch(); shown = happened(m, "interactive_surface_shown", 15); time.sleep(1.3)
        L.check("on Xfce a second click in the menu opens the popover", shown, str(popover_state(m)))
    if shown:
        m2 = mark(); L.q.chord("esc"); closed = happened(m2, "interactive_surface_dismissed", 6)
        L.check("Escape closes the popover VOCO started with", closed, f"keys after={keys_reach_shell('pop-start')}")
        if not closed: L.q.shot("popover-at-start-stayed"); L.press("Hide to tray", 4)
    L.ready(60); time.sleep(4)
    # The same cold start again and again, as GIO's launchers do it.
    n, shown_n, slow = P.get("cold", 5), 0, []
    for i in range(n):
        L.quit_voco(); time.sleep(1.5); m = mark(); t = time.monotonic(); gio_launch()
        if happened(m, "interactive_surface_shown", 30): shown_n += 1; slow.append(round(time.monotonic() - t, 1)); time.sleep(1); shown_now = has(tree(), "Hide to tray"); L.q.chord("esc")
        else: shown_now = False; L.q.shot(f"cold-start-{i}")
        if not shown_now: L.log("cold start", i, events(m)[-14:])
    if n: L.check("started by a launcher that names VOCO's entry, the popover opens every time", shown_n == n, f"{shown_n} of {n}, after {slow} s")
    L.ready(60); time.sleep(4)


def settings(P, S, tag="light"):
    """Every Settings page, photographed; and what Help's runtime checks say of this session."""
    m = mark(); gio_launch(); happened(m, "interactive_surface_shown", 12); time.sleep(1.3)
    if not L.press("Help", 10): L.q.shot(f"settings-{tag}-no-help"); return L.check(f"Settings opens from the popover ({tag})", False, lines(tree())[:500])
    time.sleep(2.5); t = look(f"settings-{tag}-help"); f = frame(t)
    L.check(f"Settings opens from the popover's Help ({tag})", has(t, "Run setup again") and bool(f and f[2] > 500), f"window {f}")
    if tag == "light":
        for d in ("How to dictate", "My microphone is not", "My shortcut is not", "Technical details"):   # Technical details stays open
            if not L.click_words(d, 5): continue
            time.sleep(.9); crop("help-" + d.lower().replace(" ", "-"), quality=70)
            if d != "Technical details": L.click_words(d, 5); time.sleep(.5)
        t = look("settings-light-help-open"); L.note("what Help says of this session", said(t)[-2200:])
    for page in ("Settings", "My words", "Shortcut", "Updates"):
        if L.press(page, 8): time.sleep(1.5); t = look(f"settings-{tag}-{page.lower().replace(' ', '-')}")
        if page == "Shortcut": L.note(f"the Shortcut page ({tag})", said(t)[:900])
        if page == "Settings": L.note(f"the Settings page ({tag})", said(t)[:900])
    m2 = mark(); hid = L.press("Hide to tray", 8); closed = happened(m2, "interactive_surface_dismissed", 6); time.sleep(1)
    L.check(f"Hide to tray closes Settings ({tag})", hid and closed, "")


def darkness(P, S):
    """The desktop in its dark style: the tray or panel, the popover, Settings, and VOCO listening."""
    dark(True); time.sleep(4); bars("dark"); m = mark(); gio_launch(); happened(m, "interactive_surface_shown", 12); time.sleep(1.5); L.q.shot("popover-dark"); crop("popover-dark-full")
    L.q.chord("esc"); time.sleep(1.5); settings(P, S, "dark")
    if L.open_terminal():
        L.toggle(); time.sleep(1.2); speech = L.play(L.clip(L.SHORT[0])); time.sleep(1.2); bars("dark-listening"); speech.wait(); time.sleep(.7); L.toggle(); time.sleep(2.5); L.close_terminal()
    dark(False); time.sleep(3)


PHASES = (("facts", facts), ("a clean computer", clean), ("the installer", installer), ("this branch over it", branch_over), ("first-run setup", first_setup),
          ("start at sign-in", login_start), ("the launcher and the popover", popover), ("settings", settings), ("dark", darkness))
def run(P):
    S = {}
    for name, f in PHASES:
        if name in P.get("skip", ()): continue
        L.log("———", name)
        try: f(P, S)
        except Exception as e:
            traceback.print_exc(); L.check(f"journey: {name} ran to its end", False, repr(e)); L.q.shot(f"journey-{name}-exception")
    close_shell(S.get("tty")); L.sh("echo 'tester ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/99-lab")
    if not L.voco_pid(): L.start_voco()
    L.ready(60); L.note("notices at the journey's end", notices()); L.note("VOCO's last lines", L.voco_log(25)[-1500:])
