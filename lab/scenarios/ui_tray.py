"""VOCO's place in the panel, on whatever this desktop has: the tray icon and its menu (read and chosen over D-Bus as
a tray host does, and with the real pointer), or GNOME's companion button with its bars and its menu. Does each
item do what it says: Open VOCO, Start dictation, Stop dictation, Settings, Review, the shortcut presets, Quit VOCO
at rest and in the middle of a dictation (the words must wait in Review). Do the bars move while VOCO listens, and
stand still when the desktop's animations are off. What is left behind when VOCO is killed while it listens. On GNOME:
do the words said while one of the Shell's own menus is open (VOCO's, the calendar, quick settings, the overview)
still arrive once it closes. params: looks_up (2 of each menu), race, race_stop (delays)."""
import hashlib, subprocess, time
import vmlib as L
from scenarios import ui_common as C

STRIP = 48


def icon_box():
    """Where VOCO's icon is in the panel: the one small place that keeps changing while VOCO listens to speech."""
    if not dictating(): return None
    talk = L.play(L.clip(L.LONGER[0])); time.sleep(1); pics = [C.dump("icon-0")]
    for i in range(1, 7): time.sleep(.3); pics.append(C.dump(f"icon-{i}"))
    talk.wait(); L.toggle(); time.sleep(4)
    for region in ((0, 0, C.W, STRIP), (0, C.H - STRIP, C.W, STRIP)):
        hits = [b for b in (C.bbox(p, q, region, fuzz=3) for p, q in zip(pics, pics[1:])) if b and b[2] <= 60 and b[3] <= STRIP]
        if len(hits) >= 2:
            x, y = min(b[0] for b in hits), min(b[1] for b in hits); r, l = max(b[0] + b[2] for b in hits), max(b[1] + b[3] for b in hits)
            if r - x <= 60: return (x, y, r - x, l - y)
    L.log("no small changing place in the panel while VOCO listened"); return None


def frames(box, n=8, gap=.2, pad=3):
    """How many different pictures the icon shows over a second or so, and the files of the first and the most different."""
    seen, files = {}, []
    for i in range(n):
        p = C.dump(f"meter-{i}"); out = f"{p}.crop.png"
        subprocess.run(["convert", p, "-crop", f"{box[2] + 2 * pad}x{box[3] + 2 * pad}+{max(0, box[0] - pad)}+{max(0, box[1] - pad)}", "+repage", out], check=True)
        h = hashlib.md5(subprocess.run(["convert", out, "rgb:-"], capture_output=True).stdout).hexdigest()
        seen.setdefault(h, out); files.append(out); time.sleep(gap)
    return len(seen), list(seen.values())


def zoom(name, box, pad=14, scale=600):
    C.shot(name, (max(0, box[0] - pad), max(0, box[1] - pad), box[2] + 2 * pad, box[3] + 2 * pad), scale=scale, quality=85)


pill, centre, shell_menu, choose = C.pill, C.centre, C.shell_menu, C.choose


def dictating(point=None):
    """Starts a dictation with the shortcut and says whether the microphone opened."""
    point and C.click(*point); time.sleep(.4); L.toggle(); return bool(L.wait("recording", L.recording, 6, .3))
def stop_and_read(before):
    after = L.settle(C.term_text, before); return after[len(before):] if after.startswith(before) else after


# ── GNOME's companion ────────────────────────────────────────────────────
def companion(P):
    p = pill()
    if not L.check("GNOME's top bar has VOCO's button with a name", bool(p), f"{p and (p['name'], p['role'], p['at'], p['states'])}; found {[(n['name'], n['role']) for n in C.find('voco', 'gnome-shell')][:8]}"): return C.shot("tray-no-pill")
    box = tuple(p["at"]); zoom("tray-pill-ready", box)
    L.check("at rest the button says what a click does", p["name"].endswith("Open settings"), p["name"])

    C.ensure_hidden(); n = C.count(C.state(), "interactive_surface_shown"); C.click(*centre(p)); s = C.wait_count("interactive_surface_shown", n, 8); time.sleep(1)
    L.check("a click on the button opens Settings", s is not None and C.surface() == "settings", C.surface()); C.shot("tray-pill-settings")
    C.ensure_hidden(); time.sleep(.8)

    C.click(*centre(p), button="right"); time.sleep(1.2); items = shell_menu(); C.shot("tray-pill-menu")
    L.log("the button's menu:", [(i["name"], i["roles"], i["states"], i["at"]) for i in items])
    names = [i["name"] for i in items]
    L.check("at rest the button's menu holds Settings, Review and Quit VOCO, and no Stop dictation", names == ["Settings", "Review", "Quit VOCO"], names)
    n = C.count(C.state(), "interactive_surface_shown"); ok = choose("Review", items); s = C.wait_count("interactive_surface_shown", n, 8); time.sleep(1)
    L.check("the menu's Review opens Review", ok and s is not None and C.surface() == "review", C.surface()); C.shot("tray-pill-review")
    C.ensure_hidden()

    # While VOCO listens: the name, the bars, the menu, and the stop by a click.
    name = C.open_term(); C.park(); before = C.term_text()
    live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(1.0); p2 = pill()
    L.check("while VOCO listens the button says a click stops it", bool(live and p2 and p2["name"].endswith("Stop dictation")), f"recording {live}; {p2 and p2['name']}")
    box2 = tuple(p2["at"]) if p2 else box; moving, files = frames(box2); zoom("tray-pill-listening", box2)
    L.check("the button's bars move while speech comes in", moving >= 3, f"{moving} different pictures in 8 looks at {box2}")
    talk.wait(); time.sleep(.5); C.click(*centre(p2 or p)); got = stop_and_read(before); ref = L.reference([L.LONGER[0]])
    L.check("a click on the listening button stops, and the words arrive in the terminal", L.good(ref, got) and not L.recording(), f"wer={L.wer(ref, got):.2f} got={got!r}; surface {C.surface()}")
    if not L.good(ref, got): L.log("VOCO said:", L.voco_log(15)[-1500:])
    C.ensure_hidden()

    menus(P, p2 or p)

    # Reduced motion: GNOME's animations off.
    L.me("gsettings set org.gnome.desktop.interface enable-animations false"); time.sleep(1.5); before = C.term_text(); C.click(640, 420); time.sleep(.4)
    live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(1.0); p3 = pill(); still, _ = frames(tuple(p3["at"]) if p3 else box); zoom("tray-pill-listening-still", tuple(p3["at"]) if p3 else box)
    talk.wait(); L.toggle(); got = stop_and_read(before)
    # The bars still follow the voice then, a step at a time (docs/branding.md); only their gliding goes.
    L.note("the bars with the desktop's animations off", f"recording {live}; {still} different pictures (with animations: {moving})")
    L.check("with the desktop's animations off the dictation still arrives", L.good(ref, got), f"wer={L.wer(ref, got):.2f}")
    L.me("gsettings reset org.gnome.desktop.interface enable-animations"); time.sleep(1)

    # The bars stand out from a dark top bar and from the light one a light desktop has (GNOME 46 and later).
    rows = []
    for scheme in ("default", "prefer-light"):
        L.me(f"gsettings set org.gnome.desktop.interface color-scheme {scheme}"); time.sleep(2); C.term_has_keyboard() or C.click(640, 420); live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(1.2)
        q = pill(); at = q["at"] if q else box; bars = (at[0] + 8, at[1] + 3, max(8, at[2] - box[2] - 4), at[3] - 6)     # the bars open to the left of the icon
        rows.append((scheme, live, C.contrast(bars), C.colours((max(0, at[0] - 40), at[1] + 4, 20, at[3] - 8)), bars)); zoom(f"tray-pill-bars-{scheme}", at); talk.wait(); L.toggle(); time.sleep(4)
    L.me("gsettings reset org.gnome.desktop.interface color-scheme"); time.sleep(1.5)
    L.check("the button's bars stand out from the top bar by 3:1, on a dark and on a light desktop", all(r[1] and (r[2] or 0) >= 3 for r in rows), f"(desktop, recording, contrast, top bar's colour, place): {rows}")

    # VOCO killed while it listens: the button must not go on showing a live microphone.
    before = C.term_text(); live = dictating(); time.sleep(1.5); L.me("pkill -9 -x voco"); t0 = time.monotonic(); gone = None
    while time.monotonic() - t0 < 30:
        q = pill()
        if not q or not q["name"].endswith("Stop dictation"): gone = time.monotonic() - t0; break
        time.sleep(1)
    q = pill(); C.shot("tray-pill-after-kill")
    L.check("after VOCO is killed while listening, the button stops offering Stop within half a minute", live and gone is not None, f"after {gone and round(gone, 1)} s the button reads {q and q['name']!r}; microphone open: {L.recording()}")
    L.me("pkill -9 -f stream_worker.py; true"); time.sleep(1); L.start_voco(); L.ready(90); time.sleep(8)
    q = pill(); L.check("the button is back once VOCO runs again", bool(q) and q["name"].endswith("Open settings"), q and q["name"])

    # Quit VOCO from the menu.
    C.click(*centre(q or p), button="right"); time.sleep(1.2); ok = choose("Quit VOCO"); gone = L.wait("VOCO to quit", lambda: not L.voco_pid(), 10, .5); time.sleep(2)
    left = L.me("pgrep -af 'stream_worker|voco_ibus|WebKit' | grep -v pgrep | cut -c1-120")[1]; q = pill()
    L.check("the menu's Quit VOCO ends VOCO and everything it started", bool(ok and gone) and "stream_worker" not in left, f"chosen {ok}, gone {bool(gone)}; left: {left!r}")
    L.check("the button leaves the top bar with VOCO", q is None, q and q["name"]); C.shot("tray-pill-after-quit")
    L.start_voco(); L.ready(90); time.sleep(8); quit_dictating()


def menus(P, p):
    """One of the Shell's menus opened for about four seconds in the middle of a dictation: the Shell then has the keyboard, and no app can take
    a paste. The words said meanwhile must arrive once it closes, with nothing for the person to do."""
    ref = L.reference([L.LONGER[0]]); rows = []
    def own(): C.click(*centre(pill() or p), button="right")
    for i in range(P.get("looks_up", 2)):
        for name, way in (("VOCO's own menu", own), ("the calendar", "meta_l+v"), ("quick settings", "meta_l+s"), ("the overview", "meta_l")):
            C.ensure_hidden(); C.term_has_keyboard() or C.click(C.W // 2, C.H // 2); time.sleep(.5); before = C.term_text(); t = C.guest_time(); live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(3)
            way() if callable(way) else L.q.chord(way); time.sleep(1.5); held = C.term_has_keyboard() is False; i == 0 and C.shot(f"tray-menu-open-{name.replace(' ', '-').replace(chr(39), '')}")
            if name == "VOCO's own menu" and i == 0:
                items = shell_menu(); L.log("menu while listening", [(n["name"], n["roles"], n["states"]) for n in items])
                L.check("while VOCO listens the button's menu offers Stop dictation", live and "Stop dictation" in [n["name"] for n in items], [n["name"] for n in items])
            else: time.sleep(1)
            time.sleep(1); L.q.chord("esc"); time.sleep(.6)
            if C.term_has_keyboard() is False: L.q.chord("esc"); time.sleep(.6)
            talk.wait(); time.sleep(.5); back = C.term_has_keyboard(); L.toggle(); got = stop_and_read(before)
            rows.append((name, round(L.wer(ref, got), 2), f"recording {live}", f"the menu had the keyboard {held}, the terminal again {back}", C.said(t), got if L.wer(ref, got) > .1 else "")); L.log("menu in mid-dictation:", rows[-1])
            if L.recording(): L.cli_toggle(); time.sleep(4)
    shut = [r for r in rows if r[0] != "the overview"]
    L.check("words said while one of GNOME's menus is open arrive once it closes", all(r[1] <= .1 for r in shut), f"{sum(r[1] <= .1 for r in shut)} of {len(shut)} whole; {[r for r in shut if r[1] > .1]}")
    L.note("what VOCO said for a menu open four seconds", [(r[0], r[4]) for r in shut if r[4]] or "nothing")
    over = [r for r in rows if r[0] == "the overview"]; L.note("words said while the overview is open (its search field takes a paste too)", over)


# ── The tray icon ────────────────────────────────────────────────────────
def labels(m): return [i["label"].strip(" ✓") for i in m["items"] if i["visible"] and i["type"] != "separator"]
def enabled(m, label): i = C.menu_item(m, label); return bool(i and i["enabled"] and i["visible"])


def tray(P, m):
    v = m["voco"]; L.log("tray item", v); L.log("menu:", C.menu_lines(m))
    want = ["Open VOCO", "Start dictation", "Settings", "Review", "Change shortcut", "Quit VOCO"]
    L.check("the tray menu holds every item the manual names", all(w in labels(m) for w in want), labels(m))
    status = m["items"][0] if m["items"] else {}
    L.check("its first line says what VOCO is doing, and can't be chosen", status.get("label", "").startswith("VOCO — ") and not status.get("enabled"), status)
    L.check("at rest Start can be chosen and Stop can't", enabled(m, "Start dictation") and not enabled(m, "Stop dictation"), [(i["label"], i["enabled"], i["visible"]) for i in m["items"][:5]])

    for item, surface in (("Open VOCO", "popover"), ("Settings", "settings"), ("Review", "review")):
        C.ensure_hidden(); time.sleep(.5); n = C.count(C.state(), "interactive_surface_shown"); C.menu(item); s = C.wait_count("interactive_surface_shown", n, 8); time.sleep(1); got = C.surface()
        L.check(f"the menu's {item} opens it", s is not None and got == surface, got); got != surface and C.shot(f"tray-{item}-wrong")
    C.ensure_hidden()

    name = C.open_term(); C.park(); before = C.term_text(); t = C.guest_time()
    C.menu("Start dictation"); live = L.wait("recording", L.recording, 8, .3); time.sleep(.5); m2 = C.menu(); L.log("menu while listening:", C.menu_lines(m2))
    L.check("the menu's Start dictation opens the microphone", bool(live), m2["items"][0] if m2["items"] else None)
    L.check("while VOCO listens the menu says so and offers Stop, not Start, Settings or the shortcuts", m2["items"] and "Listening" in m2["items"][0]["label"] and enabled(m2, "Stop dictation") and not enabled(m2, "Start dictation") and not enabled(m2, "Settings") and not enabled(m2, "Change shortcut"),
            [(i["label"], i["enabled"], i["visible"]) for i in m2["items"] if i["depth"] == 1])
    n = C.count(C.state(), "interactive_surface_shown"); C.menu("Open VOCO"); C.menu("Settings"); time.sleep(1.5)
    L.check("Open VOCO and Settings chosen while VOCO listens bring no window", C.count(C.state(), "interactive_surface_shown") == n and C.hidden() and L.recording(), C.surface())
    L.say([L.LONGER[0]]); time.sleep(.6); C.menu("Stop dictation"); got = stop_and_read(before); ref = L.reference([L.LONGER[0]])
    L.check("the menu's Stop dictation stops, and the words arrive in the terminal", L.good(ref, got) and not L.recording(), f"wer={L.wer(ref, got):.2f} got={got!r} focus {C.term_focus(t)}")

    if L.OWN_KEY:
        was = (L.config() or {}).get("hotkey"); C.menu("Alt+D"); time.sleep(2); m3 = C.menu(); now = (L.config() or {}).get("hotkey")
        marks = [i["label"] for i in m3["items"] if i["depth"] == 2]
        L.q.chord("alt+d"); a = bool(L.wait("recording", L.recording, 5, .3)); a and L.q.chord("alt+d"); time.sleep(3)
        L.check("the menu's Alt+D makes Alt+D the shortcut and marks it", a and any(l.strip(" ✓") == "Alt+D" and "✓" in l for l in marks), f"config {was!r} -> {now!r}; submenu {marks}; Alt+D opened the microphone: {a}; said {C.said(t)}")
        C.menu("Super+X"); time.sleep(2); L.toggle(); b = bool(L.wait("recording", L.recording, 5, .3)); b and L.toggle(); time.sleep(3)
        L.check("and Super+X is the shortcut again when chosen back", b, f"config {(L.config() or {}).get('hotkey')!r}; submenu {[i['label'] for i in C.menu()['items'] if i['depth'] == 2]}")
        C.ensure_hidden(); n = C.count(C.state(), "interactive_surface_shown"); C.menu("Custom shortcut…"); s = C.wait_count("interactive_surface_shown", n, 8); time.sleep(1.2)
        L.check("Custom shortcut… opens the Shortcut page", s is not None and C.has("Change shortcut"), C.surface()); C.shot("tray-custom-shortcut"); C.ensure_hidden()

    # The icon itself, found by quitting VOCO: what leaves the panel is the icon.
    C.park(); time.sleep(.5); with_voco = C.dump("tray-with"); pids = L.procs()
    C.menu("Quit VOCO"); gone = L.wait("VOCO to quit", lambda: not L.voco_pid(), 10, .5); time.sleep(2.5); C.park(); without = C.dump("tray-without")
    left = L.me("pgrep -af 'stream_worker|voco_ibus|WebKit' | grep -v pgrep | cut -c1-120")[1]; after = C.menu()
    L.check("the menu's Quit VOCO ends VOCO and everything it started", bool(gone) and "stream_worker" not in left, f"gone {bool(gone)}; processes before {sorted(v[0] for v in pids.values())}; left: {left!r}")
    L.check("the icon leaves the tray with VOCO", after["voco"] is None, after.get("registered"))
    L.note("what the screen shows differently with VOCO hidden and with VOCO gone", C.bbox(without, with_voco, fuzz=3))
    L.start_voco(); L.ready(90); time.sleep(8); m = C.menu()
    L.check("the icon is back once VOCO runs again", bool(m["voco"]), m.get("registered"))
    C.click(640, 420); time.sleep(.5); box = icon_box(); C.ensure_hidden()
    if not box: C.shot("tray-no-icon"); L.check("the tray icon shows in the panel and moves while VOCO listens", False, f"no such place; host {m.get('host')}, host registered {m.get('host_registered')}"); return quit_dictating()
    zoom("tray-icon-ready", box); L.note("the icon at rest", f"{box}; colour and spread {C.colours(box)}; panel beside it {C.colours((max(0, box[0] - 30), box[1], 20, box[3]))}")

    # The real pointer on the real icon.
    cx, cy = box[0] + box[2] // 2, box[1] + box[3] // 2
    for button in ("left", "right"):
        C.ensure_hidden(); C.click(cx, cy, button); time.sleep(1.5); words = L.screen_words(); C.shot(f"tray-menu-{button}")
        shows = all(w in words for w in ("Quit VOCO", "Settings")); L.check(f"a {button} click on the icon shows the menu", shows, words[-400:] if not shows else "Quit VOCO and Settings are on the screen")
        if shows and button == "left":
            n = C.count(C.state(), "interactive_surface_shown"); L.click_words("Settings", 8); s = C.wait_count("interactive_surface_shown", n, 8); time.sleep(1)
            L.check("Settings chosen with the pointer opens Settings", s is not None and C.surface() == "settings", C.surface()); C.shot("tray-settings-by-pointer"); C.ensure_hidden()
        else: L.q.chord("esc"); time.sleep(.8)

    # The meter: bars while VOCO listens; still when the desktop's animations are off.
    C.click(640, 420); time.sleep(.5); before = C.term_text()
    live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(1.0); moving, _ = frames(box); zoom("tray-icon-listening", box)
    L.note("the listening icon", f"colour and spread {C.colours(box)}; panel beside it {C.colours((max(0, box[0] - 30), box[1], 20, box[3]))}")
    talk.wait(); L.toggle(); time.sleep(.25); zoom("tray-icon-transcribing", box); got = stop_and_read(before)
    L.check("the icon's bars move while speech comes in", live and moving >= 3, f"recording {live}; {moving} different pictures in 8 looks at {box}")
    # The bars stand out from a dark panel and from a light one.
    rows = []; dark = "xfconf-query -c xfce4-panel -p /panels/dark-mode"
    for look in (("as it came", "true"), *((("dark", f"{dark} -n -t bool -s true"), ("light", f"{dark} -n -t bool -s false")) if L.DE == "xfce" else ())):
        L.me(look[1]); time.sleep(2.5); live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(1.2)
        rows.append((look[0], live, C.contrast(box), C.colours((max(0, box[0] - 30), box[1], 20, box[3])))); zoom(f"tray-icon-bars-{look[0].split()[0]}", box); talk.wait(); L.toggle(); time.sleep(4)
    if L.DE == "xfce": L.me(f"{dark} -r"); time.sleep(2)
    L.check("the icon's bars stand out from the panel by 3:1, dark or light", all(r[1] and (r[2] or 0) >= 3 for r in rows), f"(panel, recording, contrast, panel's colour): {rows}")

    # Its menu opened by hand in mid-dictation: the panel's menu takes the keyboard for as long as it is open.
    rows = []
    for button in ("left", "right"):
        C.term_has_keyboard() or C.click(640, 420); time.sleep(.5); before = C.term_text(); t = C.guest_time(); live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(3)
        C.click(cx, cy, button); time.sleep(1.5); button == "left" and C.shot("tray-menu-open-listening"); time.sleep(1.5); L.q.chord("esc"); time.sleep(.6); talk.wait(); time.sleep(.5); L.toggle(); got = stop_and_read(before); ref = L.reference([L.LONGER[0]])
        rows.append((button, live, round(L.wer(ref, got), 2), C.said(t), got if L.wer(ref, got) > .1 else ""))
        if L.recording(): L.cli_toggle(); time.sleep(4)
    L.check("words said while the icon's menu is open for three seconds arrive once it closes", all(r[1] and r[2] <= .1 for r in rows), rows)
    if L.me("gsettings get org.gnome.desktop.interface enable-animations")[0] == 0:
        L.me("gsettings set org.gnome.desktop.interface enable-animations false"); time.sleep(1.5); before = C.term_text()
        live = dictating(); talk = L.play(L.clip(L.LONGER[0])); time.sleep(1.0); still, _ = frames(box); zoom("tray-icon-listening-still", box); talk.wait(); L.toggle(); got = stop_and_read(before)
        L.note("the icon with the desktop's animations off (it still follows the voice, without gliding)", f"recording {live}; {still} different pictures (with animations: {moving})")
        L.me("gsettings reset org.gnome.desktop.interface enable-animations"); time.sleep(1)

    quit_dictating()


def quit_dictating():
    """VOCO ended in the middle of a dictation, by the tray's Quit VOCO or, on GNOME, whose companion greys that out meanwhile, by the signal a
    sign-out sends: it ends, and the words wait in Review, which the next start says."""
    tray = bool(C.menu().get("voco")); how = "Quit VOCO" if tray else "a sign-out's signal"
    C.ensure_hidden(); C.term_has_keyboard() or C.click(C.W // 2, C.H // 2); time.sleep(.5)
    before = C.term_text(); t = C.guest_time(); live = dictating(); L.say([L.LONGER[0]]); time.sleep(.3)
    C.menu("Quit VOCO") if tray else L.me("pkill -TERM -x voco"); gone = L.wait("VOCO to quit", lambda: not L.voco_pid(), 10, .5); time.sleep(2.5)
    got = C.term_text()[len(before):]; mic = L.recording(); left = L.me("pgrep -af 'stream_worker|voco_ibus' | grep -v pgrep | cut -c1-120")[1]
    L.check(f"{how} in the middle of a dictation ends VOCO and closes the microphone", bool(live and gone) and not mic and "stream_worker" not in left, f"recording before {live}, gone {bool(gone)}, microphone open {mic}, left {left!r}")
    L.start_voco(); L.ready(90); time.sleep(10); said = C.said(t); opened = C.open_review(); box = next((n for n in C.tree() if n["name"] == "Recovered transcript"), None); kept = (box or {}).get("text", "")
    C.shot("tray-quit-while-dictating-review"); ref = L.reference([L.LONGER[0]])
    L.check(f"the words of a dictation that {how} ended wait in Review", opened and L.wer(ref, kept) <= .34, f"Review opened {opened} and holds {kept!r}; typed into the terminal {got!r}")
    L.check("and the next start says so once", [a for a, _ in said if "Review" in a] == ["Dictation saved in Review"], said)
    if box: C.press("Discard"); time.sleep(1); C.press("Discard transcript"); time.sleep(1)
    C.ensure_hidden(); C.close_term()


def races(P):
    """The panel's way into Settings used at the worst moments: as a dictation starts, and as it ends while the last
    words are still on their way. Whatever wins, VOCO must not record with a window of its own in front, and the
    words must arrive in the terminal."""
    def into_settings():
        p = C.pill()
        if p: C.click(*C.centre(p))
        else: C.menu("Settings")
    C.ensure_hidden(); C.open_term(); C.park(); starts, stops = [], []
    for delay in P.get("race", [0, .05, .1, .2, .35, .5]):
        C.ensure_hidden(); C.term_has_keyboard() or C.click(640, 420); time.sleep(.5)
        L.toggle(); time.sleep(delay); into_settings(); time.sleep(3); rec = L.recording(); surf = C.surface(); starts.append((delay, "recording" if rec else "not recording", surf))
        if rec and surf != "hidden": C.shot(f"tray-race-start-{delay}")
        if rec: L.toggle(); time.sleep(3)
        if L.recording(): L.cli_toggle(); time.sleep(3)
    L.log("into Settings as a dictation starts:", starts)
    L.check("Settings asked for as a dictation starts: VOCO never records behind its own window", not [r for r in starts if r[1] == "recording" and r[2] != "hidden"], starts)
    ref = L.reference(L.SHORT)
    for delay in P.get("race_stop", [0, .1, .25, .5, .9]):
        C.ensure_hidden(); C.term_has_keyboard() or C.click(640, 420); time.sleep(.5); before = C.term_text(); t = C.guest_time()
        L.toggle(); time.sleep(.9); live = L.recording(); L.say(L.SHORT); time.sleep(.5); L.toggle(); time.sleep(delay); into_settings()
        after = L.settle(C.term_text, before); got = after[len(before):] if after.startswith(before) else after; time.sleep(1.5); surf = C.surface()
        stops.append((delay, live, round(L.wer(ref, got), 2), surf, C.said(t), got if L.wer(ref, got) > .34 else ""))
        if L.recording(): L.toggle(); time.sleep(3)
    L.log("into Settings as a dictation ends:", stops)
    L.check("Settings asked for as a dictation ends: the words still arrive in the terminal", all(r[1] and r[2] <= .34 for r in stops), stops)
    C.ensure_hidden(); C.close_term()


def run(P):
    C.trace(); C.watch_notifications(); C.ensure_hidden(); m = C.menu()
    L.log(f"tray host: {m.get('host')}, a host has registered: {m.get('host_registered')}, VOCO's item: {m.get('voco')}")
    if m["voco"]: C.part("tray", tray, P, m)
    elif L.DE == "gnome": C.part("companion", companion, P)
    else:
        C.shot("tray-none"); L.check("VOCO has a place in this desktop's panel", False, f"no tray item of VOCO's and no companion: host {m.get('host')}, registered {m.get('registered')}; said {C.said(0)}")
    if not L.voco_pid(): L.start_voco(); L.ready(90); time.sleep(6)
    C.part("races", races, P)
