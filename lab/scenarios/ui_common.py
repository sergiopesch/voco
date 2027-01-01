"""What the ui_* scenarios share: VOCO's windows read through AT-SPI and X11, its tray menu over D-Bus, its
notifications, screenshots cut to a region, and a guard that keeps one failed part from ending the rest.
As a scenario of its own it does nothing."""
import base64, collections, json, os, re, shlex, subprocess, time, traceback
import vmlib as L

W, H = 1280, 800                      # the screen, in the pixels QEMU reports; ui_screen changes it
POPOVER, PANEL, PANEL_MIN = (420, 380), (1040, 760), (760, 560)
TRACED = False


def run(P): L.note("ui_common", "helpers only")


def part(name, f, *a, **k):
    """Runs one part of a scenario; an exception fails that part and the next one still runs."""
    L.log(f"-- {name}"); L.log("health:", roomy())
    try: return f(*a, **k)
    except Exception as e:
        traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)[:600]); shot(f"{name}-exception")


def files():
    """Open files of the programs that matter to VOCO's windows, as {name: count}; the desktop's shell and the accessibility bus too."""
    out = L.sh("for p in $(pgrep -u tester); do n=$(cat /proc/$p/comm 2>/dev/null) || continue; case $n in gnome-shell|voco|WebKitWebProces|WebKitNetworkPr|xfce4-panel|xfwm4|Xorg|Xwayland|dbus-daemon|dbus-broker|at-spi2-registr|evolution-alarm*|gsd-xsettings) "
               "echo \"$n $(ls /proc/$p/fd 2>/dev/null | wc -l)\";; esac; done")[1]; r = {}
    for l in out.splitlines():
        n, _, c = l.rpartition(" ")
        if c.isdigit(): r[n] = max(r.get(n, 0), int(c))
    return r
def roomy():
    """Every look at VOCO through assistive technology is a new client, and on Debian 13 each one leaves an open file behind in every GTK
    program and the Shell, until they can open none (1024 each) and the whole desktop crawls. So their limit is raised, and how many
    files they hold and how busy the computer is goes to the log."""
    L.sh("for p in $(pgrep -u tester); do prlimit --pid $p --nofile=65536:524288; done 2>/dev/null; true")
    busy = L.sh("cut -d' ' -f1-3 /proc/loadavg; top -bn1 | sed -n '3p;8,10p' | cut -c1-110 | tr -s ' ' | paste -sd';'")[1].replace("\n", "; ")
    return f"open files {files()}; load {busy}"


def guest(tool, *args, timeout=60, raw=False):
    """Runs one of lab/guest's ui_ tools in the person's session and returns what it printed, as JSON."""
    rc, out = L.me(f"python3 -W ignore ~/guest/{tool}.py {' '.join(shlex.quote(str(a)) for a in args)} 2>/dev/null", timeout)
    if raw: return rc, out
    try: return json.loads(out.splitlines()[-1]) if out else None
    except ValueError: L.log(f"{tool} {args}: unreadable answer {out[-300:]!r}"); return None


def tree(app="voco", everything=False): return guest("ui_ax", "tree", app, *(["all"] if everything else [])) or []
def named(nodes, role=None): return [n for n in nodes if n["name"] and (role is None or n["role"] in role)]
def has(name, app="voco", nodes=None): return any(n["name"] == name for n in (nodes if nodes is not None else tree(app)))
def focus(app="voco"): return guest("ui_ax", "focus", app)
def press(name, app="voco", role=None):
    rc, out = guest("ui_ax", "press", app, name, *([role] if role else []), raw=True); L.log("press", name, "->", out[-120:]); return rc == 0
def find(text, apps=None): return guest("ui_ax", "find", text, *([apps] if apps else [])) or []
def describe(nodes, roles=None):
    """The tree as lines a person can read in the log."""
    return "\n".join(f"{'  ' * min(n['d'], 12)}{n['role']}: {n['name']!r} {','.join(s for s in n['states'] if s in ('focused', 'checked', 'expanded', 'selected')) or ''} {n.get('in') or ''}"
        + (f" text={n['text'][:80]!r}" if n.get("text") and n["text"].strip() != n["name"] else "") for n in nodes if roles is None or n["role"] in roles)


CONTROLS = ("push button", "button", "toggle button", "check box", "radio button", "switch", "combo box", "entry", "password text", "link", "slider", "spin button", "summary")
def controls(nodes): return [n for n in nodes if n["role"] in CONTROLS and "showing" in n["states"]]


def state(): return guest("ui_state", L.STATE_DIR, timeout=40) or {"trace": {"counts": {}, "last": None, "took": []}}
def count(s, event): return s["trace"]["counts"].get(event, 0)
def voco_window(s):
    """VOCO's window in an X11 session: the one the window manager shows, or None."""
    wins = [w for w in (s.get("x") or {}).get("voco", []) if w.get("w")]
    return max(wins, key=lambda w: (w["map"] == "IsViewable", w["w"] * w["h"])) if wins else None


def trace():
    """Turns on VOCO's own trace of its window's events and starts VOCO again, once in a computer. It holds no words."""
    global TRACED
    if TRACED: return
    L.me("mkdir -p ~/.config/environment.d; echo VOCO_HOTKEY_TRACE=1 > ~/.config/environment.d/voco-ui.conf; systemctl --user set-environment VOCO_HOTKEY_TRACE=1")
    restart_voco(); TRACED = True


def restart_voco(seconds=90):
    L.quit_voco(); time.sleep(1); L.start_voco(); pid = L.ready(seconds); time.sleep(5); return pid


def click(x, y, button="left"):
    """A click at a place of the screen as it is now (L.q.click assumes 1280x800)."""
    q = L.q
    def move(a, b): q.q("input-send-event", events=[{"type": "abs", "data": {"axis": "x", "value": max(0, min(32767, a * 32767 // W))}}, {"type": "abs", "data": {"axis": "y", "value": max(0, min(32767, b * 32767 // H))}}])
    for d in (60, 30): move(x + d, y + d); time.sleep(.05)
    move(x, y); time.sleep(.2)
    for d in (True, False): q.q("input-send-event", events=[{"type": "btn", "data": {"button": button, "down": d}}]); time.sleep(.08)
def park():
    """Takes the pointer to the right edge, away from VOCO's windows, docks and hot corners, so nothing shows as hovered."""
    L.q.q("input-send-event", events=[{"type": "abs", "data": {"axis": "x", "value": 32767 * (W - 2) // W}}, {"type": "abs", "data": {"axis": "y", "value": 32767 * 55 // 100}}]); time.sleep(.15)


def dump(name="ui"):
    # A PPM is written in a few milliseconds; a PNG holds the whole computer, its sound card too, while it is packed.
    p = f"{L.W}/{re.sub(r'[^A-Za-z0-9_.-]+', '-', name)}.ppm"; L.q.q("screendump", filename=p, format="ppm"); return p
def shot(name, region=None, scale=100, quality=60):
    """A screenshot in the job log, the whole screen or one region of it (x, y, w, h), enlarged if asked."""
    try:
        p = dump("shot-" + name); out = p[:-4] + ".jpg"
        cut = ["-crop", f"{region[2]}x{region[3]}+{region[0]}+{region[1]}", "+repage"] if region else []
        size = ["-resize", f"{scale}%"] if region else ["-resize", "1100x>"]
        subprocess.run(["convert", p, *cut, *(["-filter", "point"] if scale > 100 else []), *size, "-quality", str(quality), out], check=True)
        print(f"SHOT {os.path.basename(out)[5:-4]} {base64.b64encode(open(out, 'rb').read()).decode()}", flush=True)
    except Exception as e: L.log("no screenshot", name, e)
def differs(a, b, region=None):
    """How many pixels of two screen dumps differ, in a region or everywhere."""
    cut = ["-crop", f"{region[2]}x{region[3]}+{region[0]}+{region[1]}", "+repage"] if region else []
    for src, dst in ((a, a + ".c.png"), (b, b + ".c.png")): subprocess.run(["convert", src, *cut, dst], check=True)
    r = subprocess.run(["compare", "-metric", "AE", "-fuzz", "4%", a + ".c.png", b + ".c.png", "null:"], capture_output=True, text=True)
    m = re.match(r"[\d.e+]+", r.stderr.strip()); return int(float(m[0])) if m else -1
def screen_size():
    out = subprocess.run(["identify", "-format", "%w %h", dump("size")], capture_output=True, text=True).stdout.split()
    return (int(out[0]), int(out[1])) if len(out) == 2 else (W, H)
def colours(region):
    """The mean colour and the spread of a region of the screen: (r, g, b, standard deviation)."""
    p = dump("col"); r = subprocess.run(["convert", p, "-crop", f"{region[2]}x{region[3]}+{region[0]}+{region[1]}", "+repage", "-format", "%[fx:mean.r*255] %[fx:mean.g*255] %[fx:mean.b*255] %[fx:standard_deviation*255]", "info:"], capture_output=True, text=True).stdout.split()
    return tuple(round(float(v)) for v in r) if len(r) == 4 else None

def contrast(region):
    """How well what is drawn in a region of the screen stands out from what lies behind it: WCAG's contrast between the region's commonest
    colour and the colour furthest from it that covers at least four pixels. A sign needs 3."""
    r = subprocess.run(["convert", dump("contrast"), "-crop", f"{region[2]}x{region[3]}+{region[0]}+{region[1]}", "+repage", "-depth", "8", "rgb:-"], capture_output=True).stdout
    seen = collections.Counter(r[i:i + 3] for i in range(0, len(r) - 2, 3))
    def light(c): return sum(k * (v / 255 / 12.92 if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), c))
    if not seen: return None
    back = light(seen.most_common(1)[0][0]); return round(max((max(back, light(c)) + .05) / (min(back, light(c)) + .05) for c, n in seen.items() if n >= 4 or n == max(seen.values())), 1)


def watch_notifications():
    """Starts writing down every desktop notification; notes() reads them."""
    L.me("systemctl --user stop ui-notes 2>/dev/null; rm -f /tmp/ui-notes.jsonl; systemd-run --user --collect -q --unit=ui-notes -- python3 -W ignore /home/tester/guest/ui_notes.py /tmp/ui-notes.jsonl")
    ok = L.wait("the notification watcher", lambda: "watching" in L.me("cat /tmp/ui-notes.jsonl 2>/dev/null")[1], 12, .5)
    if not ok: L.me("systemctl --user status ui-notes --no-pager | tail -8; journalctl --user -u ui-notes --no-pager | tail -8", quiet=False)
    return bool(ok)
def notes(since=0, app="VOCO"):
    out = []
    for l in L.me("cat /tmp/ui-notes.jsonl 2>/dev/null", keep=60000)[1].splitlines():
        try: r = json.loads(l)
        except ValueError: continue
        if "title" in r and r["t"] >= since and (app is None or r["app"] == app): out.append(r)
    return out
def guest_time(): return float(L.me("date +%s.%N")[1].strip() or 0)
def said(since): return [(n["title"], n["body"]) for n in notes(since)]


def menu(click_label=None):
    """VOCO's tray icon and menu as a tray host reads them; with a label, chooses that item as a host does."""
    return guest("ui_menu", *(["click", click_label] if click_label else ["show"])) or {"host": None, "items": [], "voco": None}
def menu_item(m, label): return next((i for i in m["items"] if i["label"].strip(" ✓") == label), None)
def menu_lines(m): return "; ".join(f"{'  ' * (i['depth'] - 1)}{i['label'] or '—'}{'' if i['enabled'] else ' (off)'}{'' if i['visible'] else ' (hidden)'}" for i in m["items"])


def open_popover(route="launcher"):
    """Asks for the popover as a person can: the launcher's entry, a second start of the program, the tray menu."""
    # gio exits at once; without KillMode=process systemd would end the second VOCO before it hands its request over.
    if route == "launcher": L.me(f"systemd-run --user --collect -q -p KillMode=process -- gio launch {L.ENTRY}")
    elif route == "command": L.me("systemd-run --user --collect -q -p KillMode=process -- " + ("snap run voco" if L.SNAP else "voco"))
    elif route == "tray": menu("Open VOCO")
    elif route == "overview": L.q.chord("meta_l"); time.sleep(1.5); L.q.type("voco"); time.sleep(1.8); L.q.chord("ret")
def wait_count(event, more_than, seconds=8, step=.25):
    """Waits until VOCO's trace has counted the event more often than before. Returns the state, or None."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        s = state()
        if count(s, event) > more_than: return s
        time.sleep(step)
    return None
def close_window(how="hide"):
    if how == "escape": L.q.chord("esc")
    elif how == "hide": press("Hide to tray")
def hidden(nodes=None):
    """True when VOCO shows no window of its own to assistive technology."""
    return not any(n["role"] in CONTROLS for n in (nodes if nodes is not None else tree()))
def ensure_hidden():
    """Closes whatever VOCO shows, as a person would, and says whether it is gone."""
    for _ in range(3):
        nodes = tree()
        if hidden(nodes): return True
        for name in ("Hide to tray", "Discard and hide"):
            if has(name, nodes=nodes) and press(name): break
        else: L.q.chord("esc")
        time.sleep(1.2)
    return hidden()


def typed(read, key="j", settle=.6):
    """Types one letter on the keyboard and says whether the app in front got it."""
    before = read(); L.q.chord(key, .03); time.sleep(settle); after = read()
    return after[len(before):] if after.startswith(before) else after


# ── The app dictated into: a terminal that also says when it gains and loses the keyboard ──
def open_term(maximise=False):
    """Opens the desktop's terminal on lab/guest/ui_term.py. Returns the terminal's name, or None."""
    L.me("rm -f /tmp/lab-term.jsonl"); t, run = L.terminal_command("python3 /home/tester/guest/ui_term.py")
    if not run: L.check("a terminal to test in", False, t); return None
    L.app(run, "lab-term"); L.wait("terminal", lambda: L.me("pgrep -f guest/ui_term.py")[0] == 0, 30); time.sleep(3); click(640 * W // 1280, 420 * H // 800); time.sleep(.8)
    L.focused(term_text, t); return t
def close_term(): L.me("pkill -f '[g]uest/ui_term.py'; systemctl --user stop lab-term 2>/dev/null; true"); time.sleep(1)
def term_events():
    out = []
    for l in L.me("cat /tmp/lab-term.jsonl 2>/dev/null", keep=400000)[1].splitlines():
        if l.startswith("{"):
            try: out.append(json.loads(l))
            except ValueError: pass
    return out
FOCUS = re.compile(r"\x1b\[([IO])")
def term_text(): return FOCUS.sub("", "".join(e["b"] for e in term_events()))
def term_focus(since=0):
    """Each time the terminal gained (True) or lost (False) the keyboard since a time of day: [(time, gained)]."""
    return [(e["t"], m == "I") for e in term_events() if e["t"] >= since for m in FOCUS.findall(e["b"])]
def term_has_keyboard():
    f = term_focus(); return f[-1][1] if f else None


def bbox(a, b, region=None, fuzz=6):
    """The box around everything that differs between two screen dumps, as (x, y, w, h) of the screen; None when nothing does."""
    cut = ["-crop", f"{region[2]}x{region[3]}+{region[0]}+{region[1]}", "+repage"] if region else []
    r = subprocess.run(["convert", "(", a, *cut, ")", "(", b, *cut, ")", "-compose", "difference", "-composite", "-colorspace", "Gray", "-threshold", f"{fuzz}%", "-format", "%[fx:mean] %@", "info:"], capture_output=True, text=True)
    m = re.match(r"([\d.e+-]+) (\d+)x(\d+)\+(\d+)\+(\d+)", r.stdout.strip())
    if not m or float(m[1]) == 0: return None
    return (int(m[4]) + (region[0] if region else 0), int(m[5]) + (region[1] if region else 0), int(m[2]), int(m[3]))


def screen(size=None, scale=1):
    """Reads the screen's mode and scale, or sets them as the desktop's display settings do. Returns what the desktop then reports."""
    global W, H
    r = guest("ui_screen", *(["set", size, scale] if size else ["show"]), timeout=60) or {}
    time.sleep(6 if size else 0)
    W, H = screen_size(); r["dump"] = f"{W}x{H}"; return r


def frame(nodes=None):
    """VOCO's window as assistive technology reports it: (x, y, w, h) on the screen (x and y are 0 in a Wayland session)."""
    f = next((n for n in (nodes if nodes is not None else tree()) if n["role"] in ("frame", "window") and n.get("at") and n["at"][2] > 1), None)
    return tuple(f["at"]) if f else None


SCALE = 1    # pixels of the screen for each pixel a program counts in; ui_looks changes it with the desktop's scale
def show(route="launcher", seconds=10, settle=.8):
    """Asks for VOCO's window by one of a person's routes and waits until VOCO says it is shown. Returns the milliseconds it took by VOCO's own count, or None."""
    s0 = state(); n = count(s0, "interactive_surface_shown")
    open_popover(route); s = wait_count("interactive_surface_shown", n, seconds)
    if s is None: return None
    time.sleep(settle); return (s["trace"]["took"] or [0])[-1]
def surface(nodes=None):
    """Which of its windows VOCO shows, from the names assistive technology reads."""
    nodes = tree() if nodes is None else nodes; names = {n["name"] for n in nodes}
    if hidden(nodes): return "hidden"
    if {"My words", "Updates"} <= names: return "settings"
    if any(n["role"] == "heading" and n["name"] == "Review" for n in nodes) or "Recovered transcript" in names: return "review"
    if any(n["name"].startswith("Microphone:") for n in nodes) or {"Settings", "Hide to tray"} <= names and "Setup" not in names and "Voice setup" not in names: return "popover"     # with large text its lower row has to be scrolled to
    if names & {"Continue", "Start test", "Finish test", "Skip for now", "Done", "Test again", "Check desktop setup"}: return "setup"
    return "other"
def origin(before, after, nodes):
    """Where VOCO's window is on the screen, in the screen's pixels: assistive technology knows in an X11 session;
    in a Wayland session it is read off what changed on the screen when the window came (below the top bar, whose
    clock changes by itself), taking the window's see-through edge to be as wide below as at its sides."""
    f = frame(nodes)
    if L.SESSION == "x11" and f and (f[0] or f[1]): return (f[0] * SCALE, f[1] * SCALE)
    top = 36 * SCALE; box = bbox(before, after, (0, top, W, H - top))
    if not box or not f: return None
    edge = max(0, (f[2] * SCALE - box[2]) // 2)
    return (box[0] - edge, box[1] + box[3] + edge - f[3] * SCALE)
def at_top(nodes):
    """Whether Settings shows its page from the top: the page's heading stands below the sidebar's VOCO (by 33 pixels), and above it in a page that came scrolled. None when it can't be read."""
    side = next((n["in"][1] for n in nodes if n["role"] == "heading" and n["name"] == "VOCO" and n.get("in")), None)
    page = next((n["in"][1] for n in nodes if n["role"] == "heading" and n["name"] in ("Settings", "My words", "Shortcut", "Updates", "Help") and n.get("in")), None)
    return None if side is None or page is None else page >= side + 28
def unnamed(nodes): return [f"{n['role']} at {n.get('in')}" + (f" text={n['text'][:40]!r}" if n.get("text") else "") for n in controls(nodes) if not n["name"]]


def walk(label, nodes, org, extra=14):
    """Presses Tab until the keyboard focus has been round the window. Returns what had the focus, in order: each with
    its role, name, box in the window, whether it was in view, and how many pixels changed around it when it got the focus."""
    want = [n for n in controls(nodes) if "focusable" in n["states"]]
    f0 = frame(nodes); order, first, files = [], None, [dump(f"walk-{label}-a"), None]
    for i in range(len(want) + extra):
        L.q.chord("tab", .03); time.sleep(.35)
        f = focus(); files[1] = dump(f"walk-{label}-{'b' if i % 2 == 0 else 'a'}")
        if f is None: order.append(None); files[0] = files[1]; continue
        key = (f["role"], f["name"], tuple(f.get("in") or ()))
        if key == first: break
        first = first or key
        ring, inview = None, None
        if f.get("in") and f0:
            x, y, w, h = f["in"]; inview = x >= 0 and y >= 0 and x + w <= f0[2] + 1 and y + h <= f0[3] + 1 and w > 0 and h > 0
            if org:
                r = (max(0, org[0] + (x - 10) * SCALE), max(0, org[1] + (y - 10) * SCALE), (w + 20) * SCALE, (h + 20) * SCALE)
                try: ring = differs(files[0], files[1], r)
                except Exception: ring = None
        order.append({"role": f["role"], "name": f["name"], "in": f.get("in"), "inview": inview, "ring": ring}); files[0] = files[1]
    return order
def judge(label, nodes, order, org):
    """The four questions of a keyboard walk, as checks."""
    got = [o for o in order if o]; visited = {(o["role"], o["name"]) for o in got}
    want = [n for n in controls(nodes) if "focusable" in n["states"]]
    L.log(f"{label}: focus order: " + " > ".join(f"{o['name'] or '?' + o['role']}" if o else "(nothing)" for o in order))
    bad = unnamed(nodes); L.check(f"{label}: every control has an accessible name", not bad, f"{len(controls(nodes))} controls; unnamed: {bad}")
    # Of a group of radio buttons Tab reaches one, and the arrow keys the others.
    radio = any(r == "radio button" for r, _ in visited)
    missed = sorted({f"{n['role']} {n['name']!r}" for n in want if (n["role"], n["name"]) not in visited and not (radio and n["role"] == "radio button")})
    L.check(f"{label}: Tab reaches every control", not missed and bool(got), f"{len(visited)} of {len({(n['role'], n['name']) for n in want})} reached; missed: {missed}")
    lost = sum(o is None for o in order); L.check(f"{label}: the focus never leaves the window on the way round", lost <= 2, f"{lost} of {len(order)} Tab presses left nothing focused")
    out = [o["name"] for o in got if o["inview"] is False]; L.check(f"{label}: the focused control is scrolled into view", not out, f"out of view: {out}")
    if org is None: L.note(f"{label}: is the focus marked on the screen", "the window's place on the screen is unknown here")
    else:
        dark = [o["name"] for o in got if o["ring"] == 0]; L.check(f"{label}: the focused control is marked on the screen", not dark, f"window at {org}; no pixel changed around: {dark}; changed pixels: {[(o['name'][:18], o['ring']) for o in got][:60]}")
    return got


# ── VOCO's place in the panel, whichever this desktop has ──
def pill():
    """GNOME's companion button, as the Shell tells assistive technology: its node, or None. The Shell also has a menu
    node around the button and labels in it, all called VOCO; only the button says what a click does."""
    seen = [n for n in find("VOCO", "gnome-shell") if n["name"].startswith("VOCO") and n.get("at") and n["at"][2] > 0 and n["at"][1] < 40 and "showing" in n["states"]]
    return next((n for n in seen if "button" in n["role"]), None) or next((n for n in seen if " — " in n["name"]), None)
def centre(n): x, y, w, h = n["at"]; return (x + w // 2, y + h // 2)
MENU_ITEMS = ("Settings", "Review", "Stop dictation", "Quit VOCO")
def shell_menu():
    """VOCO's items in the Shell's open menu, from the top down: each one's name, place and whether it can be chosen.
    GNOME 50 gives the item's words to a label inside it, so both the item and the label are looked for."""
    out, y = [], (pill() or {}).get("at") or [0, 0, 0, 32]
    nodes = [n for n in tree("gnome-shell", True) if n["name"] in MENU_ITEMS and n.get("at") and n["at"][2] > 0 and n["at"][3] > 0 and n["at"][1] >= y[1] + y[3] - 4 and "showing" in n["states"] and "button" not in n["role"]]
    for name in MENU_ITEMS:
        mine = [n for n in nodes if n["name"] == name]
        if mine: best = next((n for n in mine if "menu item" in n["role"]), mine[0]); out.append({**best, "roles": [n["role"] for n in mine]})
    return sorted(out, key=lambda n: n["at"][1])
def choose(name, items=None):
    """Clicks an item of the Shell's open menu with the pointer."""
    it = next((n for n in (items or shell_menu()) if n["name"] == name), None)
    if not it or not it.get("at"): return bool(L.click_words(name, 4))     # by eye, where assistive technology is told nothing
    click(*centre(it)); return True
def panel_menu(item):
    """Chooses an item of VOCO's menu: the tray's (as a tray host sends it) or the companion button's (with the pointer). Returns whether it could be chosen."""
    m = menu()
    if m.get("voco"): return bool(menu(item).get("clicked"))
    p = pill()
    if not p: return False
    click(*centre(p), button="right"); time.sleep(1.2)
    return choose(item) or bool(L.q.chord("esc"))      # a greyed item stays, and the menu with it: the caller looks at what became of VOCO
def panel_says():
    """What VOCO's place in the panel says VOCO is doing: the tray menu's first line, or the companion button's name."""
    m = menu()
    if m.get("voco") and m["items"]: return m["items"][0]["label"]
    p = pill(); return p["name"] if p else None
def open_review(seconds=8):
    ensure_hidden(); n = count(state(), "interactive_surface_shown")
    if not panel_menu("Review"): return False
    s = wait_count("interactive_surface_shown", n, seconds); time.sleep(1); return s is not None and surface() == "review"
def texts(nodes=None):
    """Every piece of text VOCO's window shows, in order."""
    out = []
    for n in (tree() if nodes is None else nodes):
        t = (n.get("text") or n["name"] or "").strip()
        if t and "showing" in n["states"] and n["role"] not in ("application", "frame", "window", "document web") and (not out or out[-1] != t): out.append(t)
    return out
def web_processes():
    """The process ids of VOCO's web content processes."""
    return [p for p, v in L.procs().items() if v[0].startswith("WebKitWeb")]
def clipboard():
    """What the clipboard holds, where this session has a tool to read it."""
    rc, out = L.me("if [ \"$XDG_SESSION_TYPE\" = wayland ]; then timeout 3 wl-paste -n 2>/dev/null; else timeout 3 xclip -o -selection clipboard 2>/dev/null || timeout 3 xsel -ob 2>/dev/null; fi")
    return out if rc == 0 else None
