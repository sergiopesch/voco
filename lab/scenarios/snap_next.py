"""The same snap in the computer's other sessions, one after another, as a person meets them who chooses another one at
the sign-in screen: GNOME's X11 session ("Ubuntu on Xorg"), Plasma and Xfce on X11, where the snap types too, and a
Wayland desktop that isn't GNOME, where it must say that it can't. In GNOME's X11 session GNOME still runs VOCO's entry
in its keyboard shortcuts beside VOCO's own grab: one press must be one toggle, and a change of the shortcut there must
hold (AGENTS.md, Shortcut). There too is asked what round 2 couldn't, because the lab had spoiled the settings of its X11
computer: the permissions taken away, the lock, snapd away, every ending with the refresh after it, sleep, the first
press after a start. The desktops are installed and signed in to by desktops_next.py. Last in its computer.
Params: steps, a list of {"desktop", "session", "parts", and the parts' own}."""
import time
import vmlib as L
from scenarios import desktops_next as N, snap_lib as S, toggle_lib as T, snap_click, snap_elsewhere, snap_end, snap_first, snap_lock, snap_many, snap_plugs, snap_refresh, snap_rude, snap_stall

AFTER = False   # each part asks the questions after it itself


def presses(n):
    """Every press one toggle, whichever of the two routes hears it, and two presses soon after each other two."""
    if not L.open_terminal(): return
    S.rest(); wrong = []
    for i in range(n):
        want = i % 2 == 0; S.tap(); time.sleep(2.8)
        if L.recording() != want: wrong.append((i, want)); L.log("press", i, "wrong", S.toggles(4), "\n" + S.trace("toggle", 12)); S.rest(); break
    L.check("with the entry GNOME kept from Wayland beside VOCO's own grab, each press is one toggle", not wrong, f"{n} presses, wrong at {wrong}; {S.shortcuts()}")
    S.rest(); two = []
    for gap in (.3, .4, .5, .6, .8) * 2:
        S.rest(2.5); time.sleep(1.5); t = S.tap(); time.sleep(max(0, gap - (time.monotonic() - t))); S.tap(); time.sleep(2.5); two.append((gap, not L.recording()))
    L.check("a second press stops what the first started, 0.3 to 0.8 s apart", all(ok for _, ok in two), f"(seconds between, right) {two}")
    held = []
    for h in (.52, .8, 2.0): S.rest(2.5); time.sleep(1.5); L.q.chord("meta_l+x", hold=h); time.sleep(2.3); held.append((h, L.recording()))
    L.check("a held shortcut starts one dictation", all(on for _, on in held), f"(seconds held, dictating) {held}")
    S.rest(); text = L.terminal_text().replace("z", ""); L.check("no letter of the shortcut reached the app", "x" not in text.lower(), repr(text[-200:])); L.close_terminal()


def changed():
    """The shortcut changed in the X11 session, from the tray's Change shortcut, and back."""
    found, enabled, menu = T.tray("Alt+D")
    if not found: return L.note("Change shortcut in the tray", f"not offered: {menu}")
    if not L.open_terminal(): return
    for label, keys, other in (("Alt+D", "alt+d", "meta_l+x"), ("Super+X", "meta_l+x", "alt+d")):
        T.tray(f"  {label}", True); time.sleep(4); saved = (L.config() or {}).get("hotkey", "Super+X"); S.rest()
        L.q.chord(other); time.sleep(2.2); old = L.recording(); S.rest(); L.q.click(640, 420); time.sleep(.5)
        before = L.terminal_text(); L.q.chord(keys); time.sleep(1); live = L.recording(); L.say(L.SHORT); time.sleep(.7)
        if live: L.q.chord(keys)
        got = L.settle(L.terminal_text, before)[len(before):]; S.rest()
        L.check(f"the shortcut changed to {label} in the tray dictates, and the old keys do nothing", saved == label and live and L.good(L.reference(L.SHORT), got) and not old, f"saved={saved!r} live={live} got={got!r} old keys start a dictation={old}\n{S.shortcuts()}")
    L.close_terminal()


HOLD = """import ctypes, sys, time
# Another program's hold on Super+X in an X11 session, as a desktop's own shortcut or a launcher has it, for so many seconds.
x = ctypes.CDLL("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p; x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]; x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]; x.XGrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int]; x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
d = x.XOpenDisplay(None); root = x.XDefaultRootWindow(d); key = x.XKeysymToKeycode(d, 0x78)
for extra in (0, 2, 16, 18): x.XGrabKey(d, key, 64 | extra, root, 0, 1, 1)   # with Caps Lock and Num Lock in any state
x.XSync(d, 0); print("held", flush=True); time.sleep(float(sys.argv[1]))
"""


def taken():
    """Another program holds Super+X when the snap starts, and lets go of it later: VOCO must take it then by itself."""
    if L.DE == "gnome": return L.note("Super+X held by another program", "on GNOME its own entry for VOCO holds the keys too, so this is asked elsewhere")
    if not L.open_terminal(): return
    L.quit_voco(); time.sleep(1.5); L.me("cat > ~/lab-hold.py", stdin=HOLD); L.app("python3 /home/tester/lab-hold.py 75", "lab-hold"); time.sleep(2); held = L.me("systemctl --user is-active lab-hold")[1].strip(); t, began = S.clock(), time.monotonic()
    S.start_traced(); L.q.click(640, 420); time.sleep(.5); L.toggle(); time.sleep(2); early = L.recording(); S.rest(); told = S.notes(t); L.log("while the other program holds the keys:", held, L.voco_log(6), told)
    time.sleep(max(0, 82 - (time.monotonic() - began))); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check("Super+X held by another program as VOCO started: VOCO takes it within seconds of its release", held == "active" and live and L.good(ref, got), f"the other program ran={held} while it held them a press dictated={early} told={told}; after: live={live} got={got!r}\n{L.voco_log(8)}"); S.rest(); L.close_terminal()


def after_sleep():
    if not L.open_terminal(): return
    snap_rude.sleep(); L.close_terminal()


def endings(times):
    if not L.open_terminal(): return
    snap_rude.told_to_end(times); snap_rude.killed(1); snap_rude.console(); L.close_terminal()


def signed_in(step):
    """Another session of this computer, with the snap in it. Returns whether it came up."""
    de, session = step["desktop"], step["session"]; L.close_targets(); L.quit_voco()
    if "voco" not in L.sh("snap list voco 2>&1 | tail -1")[1]: L.sh(f"snap install --dangerous {S.FILE} 2>&1 | tail -2; {S.CONNECT}", timeout=900, quiet=False)
    if not N.install(de, session): return L.check("the desktop's packages install", False, L.sh("tail -4 /root/next.log")[1][-700:])
    N.sign_in_to(de, session); N.become(de, session)
    return L.check("the computer signs in to it", N.came_up(), L.sh("loginctl list-sessions --no-legend; ls /usr/share/xsessions /usr/share/wayland-sessions")[1][-600:])


def there(step):
    """The parts asked in one session."""
    if step["session"] == "wayland" and step["desktop"] != "gnome":
        # As a new person meets it there: no settings from GNOME or from the desktop before.
        L.quit_voco(); L.me(f"rm -rf {L.CONFIG_DIR} {L.STATE_DIR}"); S.part("the refusal", snap_elsewhere.run, {}, after=False); return
    if (L.config() or {}).get("onboardingCompleted") is not True: L.quit_voco(); L.seed_config(); L.start_voco()
    pid = L.wait("VOCO at login", L.voco_pid, 40); L.check("VOCO starts by itself there", bool(pid), L.me("ls -la ~/snap/voco/current/.config/autostart/ 2>&1")[1])
    if not pid: L.start_voco()
    L.ready(90); time.sleep(8); S.on_path(); S.notes_start(); S.start_traced()
    L.me("voco --check-desktop-input; echo check-desktop-input=$?; pactl info | grep 'Server Name'", quiet=False)
    parts = {"dictates": lambda: None, "presses": lambda: presses(12), "changed": changed, "taken": taken, "refresh": lambda: snap_refresh.run(step.get("refresh", {"held": False, "rest": 1, "middle": 2})), "plugs": lambda: snap_plugs.run({"lock": False}), "lock": lambda: snap_lock.run({"without": step.get("locks", 3)}),
             "snapd": lambda: snap_stall.run({"frozen": [], "gone": False, "restarts": 1}), "end": lambda: snap_end.run(step.get("end", {})), "rude": lambda: endings(2), "sleep": after_sleep,
             "first": lambda: snap_first.run({"times": 1}), "many": lambda: snap_many.run({"quick": 40, "spoken": 10}), "click": lambda: snap_click.run({"running": 4, "cold": 2})}
    for name in step.get("parts", ["dictates", "presses", "end"]):
        if time.monotonic() > L.T0 + 60 * (L.LAB.get("minutes", 75) + 15): L.note(f"{name} was tried", "no time left for it"); continue
        S.part(name, parts[name])


def run(P):
    if not L.SNAP: return L.note("snap_next", "for the snap")
    check, shot = L.check, L.QMP.shot
    try:
        for step in P["steps"]:
            label = f"{step['desktop']} {step['session']}"
            if time.monotonic() > L.T0 + 60 * L.LAB.get("minutes", 75): check(f"{label}: tried", None, "no time left for it"); continue
            L.check = lambda name, ok, detail="", label=label: check(f"{label}: {name}", ok, detail)
            L.QMP.shot = lambda s, name, label=label.replace(" ", "-"): shot(s, f"{label}-{name}")
            L.log("———————— another session:", label)
            if signed_in(step): there(step)
    finally: L.check, L.QMP.shot = check, shot
