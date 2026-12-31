"""GNOME's keyboard set up as people really have it, with VOCO's snap running: the repeat made quicker, slower or
turned off in Accessibility and Keyboard settings, which VOCO must follow because it tells a held key by it; a Russian
layout beside the English one and alone, where Super+X has no x; and VOCO's own entry deleted in GNOME's keyboard
settings, which VOCO must respect after a restart and must be able to put back."""
import time
import vmlib as L
from scenarios import snap_lib as S

KEYS = "org.gnome.desktop.peripherals.keyboard"
MK = "org.gnome.settings-daemon.plugins.media-keys"
SOURCES = "org.gnome.desktop.input-sources"


def once(hold):
    """The chord held for some seconds from rest: starts one dictation that goes on after the release."""
    if not S.rest(2.5): L.log("not at rest before a hold")
    time.sleep(1.6); L.q.chord("meta_l+x", hold=hold); time.sleep(1.6); on = L.recording(); heard = S.toggles(40)
    n = 0
    for (a, _), (b, _) in zip(reversed(heard[:-1]), reversed(heard)):
        if b - a > 1500: break
        n += 1
    return on, n + 1


def double(gap):
    """Two quick presses from rest: the second must stop what the first started. Returns (right, ms VOCO heard between them)."""
    if not S.rest(2.5): L.log("not at rest before a double press")
    time.sleep(1.8); t = S.tap(); time.sleep(max(0, gap - (time.monotonic() - t))); S.tap(); time.sleep(2.2)
    h = S.toggles(2); return not L.recording(), h[-1][0] - h[-2][0] if len(h) == 2 else -1


def repeats():
    rows = []
    for delay, interval, on in ((200, 20, "true"), (1000, 60, "true"), (500, 110, "true"), (500, 30, "false")):
        L.me(f"gsettings set {KEYS} delay {delay}; gsettings set {KEYS} repeat-interval {interval}; gsettings set {KEYS} repeat {on}"); time.sleep(2.5)
        name = f"repeat after {delay} ms every {interval} ms" if on == "true" else "key repeat off"
        holds = [(h, *once(h)) for h in (.3, .8, 1.4, 2.5)]; wrong = [h for h, ok, _ in holds if not ok]
        L.check(f"GNOME's {name}: a held shortcut is one press", not wrong, f"(seconds held, still dictating, calls VOCO heard): {holds}")
        near = [delay / 1000 + d for d in (-.07, 0.0, .07)] if delay != 500 else [.43, .5, .57]
        far = [g for g in (.17, .3, .75, 1.3) if abs(g * 1000 - delay) > 230 and g * 1000 > 160]
        d = {g: double(g) for g in near + far}
        L.check(f"GNOME's {name}: two presses far from the repeat delay are two", all(d[g][0] for g in far), str({g: d[g] for g in far}))
        L.check(f"GNOME's {name}: two presses about a repeat delay apart are two", all(d[g][0] for g in near), str({round(g, 2): d[g] for g in near})); rows.append((name, d))
    L.me(f"for k in delay repeat-interval repeat; do gsettings reset {KEYS} $k; done"); time.sleep(2); S.rest()


def layouts():
    for label, value in (("English and Russian, Russian in use", "[('xkb', 'ru'), ('xkb', 'us')]"), ("Russian alone", "[('xkb', 'ru')]")):
        L.me(f"gsettings set {SOURCES} sources \"{value}\"; gsettings set {SOURCES} mru-sources \"{value}\""); time.sleep(5)
        t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); L.say(L.SHORT); time.sleep(.7); L.toggle()
        got = L.settle(L.terminal_text, before)[len(before):]; ok = L.good(L.reference(L.SHORT), got)
        L.check(f"layout {label}: Super+X dictates and the words arrive as spoken", live and ok, f"started={live} got={got!r} notifications={S.notes(t)}")
        if live and not ok: L.log("clipboard", S.paste_clipboard())
        if not live: L.me("voco --toggle"); time.sleep(1.5); L.note(f"layout {label}: voco --toggle", f"dictating={L.recording()}")
        S.rest()
    L.me(f"gsettings set {SOURCES} sources \"[('xkb', 'us')]\"; gsettings reset {SOURCES} mru-sources"); time.sleep(4)


def entry_deleted():
    """The person deletes VOCO's shortcut in GNOME's settings: VOCO must not put it back at its next start."""
    kept = S.shortcuts(); L.me("dconf dump /org/gnome/settings-daemon/plugins/media-keys/ > /tmp/lab-keys.dconf"); L.log(kept)
    L.me(f"gsettings set {MK} custom-keybindings '[]'; dconf reset -f /org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"); time.sleep(3)
    L.toggle(); time.sleep(1.5); L.check("VOCO's entry deleted in GNOME's settings: the keys do nothing", not L.recording(), "")
    L.quit_voco(); time.sleep(1); t = S.clock(); L.start_voco(); L.ready(90); time.sleep(8); now = S.shortcuts()
    L.check("VOCO's entry deleted: a restart doesn't put it back behind the person's back", "VOCO" not in now, now)
    out = L.me("voco --check-desktop-input; echo check-desktop-input=$?")[1]; L.launch(); time.sleep(7); shown = S.eyes("shortcut-deleted")
    L.note("VOCO's entry deleted: what VOCO says", f"notifications={S.notes(t)} | --check-desktop-input: {out[-400:]} | window: {shown[:700]}")
    L.q.chord("esc"); time.sleep(1); L.quit_voco(); L.me("dconf load /org/gnome/settings-daemon/plugins/media-keys/ < /tmp/lab-keys.dconf"); time.sleep(2); L.start_voco(); L.ready(90); time.sleep(8)
    L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("with its entry back, Super+X dictates", live and L.good(ref, got), f"live={live} got={got!r}\n{S.shortcuts()}"); S.rest()


def run(P):
    if not (L.SNAP and L.SESSION == "wayland" and L.DE == "gnome"): return L.note("snap_keys", "only the snap on GNOME Wayland keeps its shortcut in GNOME's keyboard shortcuts")
    S.notes_start(); S.start_traced()
    if not L.open_terminal(): return
    if P.get("repeats", True): repeats()
    if P.get("layouts", True): layouts()
    if P.get("deleted", True): entry_deleted()
    L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
