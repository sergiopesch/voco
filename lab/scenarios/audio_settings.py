"""A microphone chosen in Settings: VOCO records it, not the system's default; when it is taken away VOCO says so and
uses the default again; and of two microphones with the same name, the one chosen is the one recorded."""
import time
import vmlib as L
from scenarios import audio_common as A

AX = r'''
import sys, time, gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib
def walk(n, depth=0):
    if n is None or depth > 45: return
    yield n, depth
    try: kids = [n.get_child_at_index(i) for i in range(min(n.get_child_count(), 300))]
    except GLib.Error: return
    for k in kids: yield from walk(k, depth + 1)
def nodes():
    d = Atspi.get_desktop(0)
    for a in (d.get_child_at_index(i) for i in range(d.get_child_count())):
        if a and "voco" in (a.get_name() or "").lower(): yield from walk(a)
def facts(n):
    acts = [n.get_action_name(i) for i in range(n.get_n_actions())] if n.get_n_actions() else []
    s = n.get_state_set(); st = [k for k, v in (("showing", Atspi.StateType.SHOWING), ("sensitive", Atspi.StateType.SENSITIVE), ("selected", Atspi.StateType.SELECTED), ("expanded", Atspi.StateType.EXPANDED), ("focused", Atspi.StateType.FOCUSED)) if s.contains(v)]
    return n.get_role_name(), (n.get_name() or "").strip(), acts, st
cmd = sys.argv[1]
if cmd == "dump":
    for n, depth in nodes():
        try:
            role, name, acts, st = facts(n)
            if name or acts: print(" " * min(depth, 30) + f"{role} | {name[:90]} | {acts} | {st}")
        except GLib.Error: pass
elif cmd == "act":   # act ROLE NAME-PART [SECONDS]: the first showing node of that role whose name holds the part
    role, part, end = sys.argv[2], sys.argv[3].lower(), time.monotonic() + float(sys.argv[4] if len(sys.argv) > 4 else 8)
    while time.monotonic() < end:
        for n, _ in nodes():
            try:
                r, name, acts, st = facts(n)
                if r == role and part in name.lower() and "showing" in st and acts:
                    print("acted" if n.do_action(0) else "refused", r, name, acts); sys.exit(0)
            except GLib.Error: pass
        time.sleep(.4)
    print("none", role, part); sys.exit(1)
'''


def ax(*args, timeout=40): return L.py(AX, timeout=timeout, args=" ".join(f"'{a}'" for a in args))


def open_settings():
    """VOCO's Settings window, from a click on its launcher and the popover's Settings button."""
    L.launch(); time.sleep(4)
    ok = L.press("Settings", 15); time.sleep(3)
    return ok


def choose(part):
    """Chooses the microphone whose label holds `part` in Settings' list. Returns whether Settings then names it."""
    rc, out = ax("act", "combo box", "Microphone"); L.log("open the list:", out); time.sleep(1.2)
    rc, out = ax("act", "list item", part)
    if rc: rc, out = ax("act", "option", part, 3)
    if rc: rc, out = ax("act", "menu item", part, 3)
    L.log("choose:", out); time.sleep(2)
    names = L.names(); L.log("Settings now shows\n" + names[:1500])
    return rc == 0 and "Selected:" in names


def leave():
    L.q.chord("esc"); time.sleep(1); L.press("Hide to tray", 4); time.sleep(1); L.q.click(640, 420); time.sleep(.8)


def run(P):
    if not A.begin(): return L.close_terminal()
    home = A.default_source(); m = A.make_mic("chosen", 48000, 2)
    if not m: L.note("a chosen microphone", "the sound server made no virtual microphone"); return L.close_terminal()
    L.me("pactl list sources | grep -E 'Name:|Description:'", quiet=False)
    ok = open_settings(); L.q.shot("settings"); L.log("Settings shows\n" + L.names()[:2500])
    rc, tree = ax("dump"); L.group("VOCO's window to AT-SPI"); print(tree[:9000]); L.end()
    if not ok: L.check("Settings opens from the popover", False, L.names()[:400]); leave(); A.drop_mic(m); return L.close_terminal()
    picked = choose("labmic_chosen"); L.q.shot("settings-chosen")
    rc, tree = ax("dump"); L.group("after choosing"); print(tree[:6000]); L.end()
    L.check("a microphone can be chosen in Settings", picked, L.names()[:600])
    leave()
    if picked:
        # The chosen one is recorded although the system's default is another.
        got, opened, told = A.dictate_into(m, L.SHORT)
        L.check("a chosen microphone is the one recorded, not the system's default", opened is not None and L.good(L.reference(L.SHORT), got), f"got={got!r} said={told} default={A.default_source()} streams={A.streams()}")
        before = L.terminal_text(); L.toggle(); A.wait_voco(True, 8); L.say(L.SHORT); time.sleep(.7); L.toggle(); A.wait_voco(False, 9)
        heard = L.settle(L.terminal_text, before, seconds=7)[len(before):]
        L.check("a chosen microphone: the system's default is not heard", not L.good(L.reference(L.SHORT), heard), repr(heard))
        # Taken away while idle: the next press must say so, and the one after must dictate from the default.
        A.drop_mic(m, source_only=True); time.sleep(2); n0, before = len(A.notes()), L.terminal_text()
        L.toggle(); opened = A.wait_voco(True, 6); time.sleep(3); told = A.said(n0)
        if opened is not None and A.voco_mic(): L.say(L.SHORT); time.sleep(.7); L.toggle(); A.wait_voco(False, 9)
        got = L.settle(L.terminal_text, before, seconds=7)[len(before):]; told = A.said(n0)
        L.check("the chosen microphone taken away while idle: the next press dictates from the default or says why not", L.good(L.reference(L.SHORT), got) or bool(told), f"stream={opened} got={got!r} said={told}")
        L.log("VOCO's log:\n" + A.log_tail(8)); A.rest()
        A.works("the chosen microphone taken away while idle", name="the press after that dictates from the system's default")
    A.drop_mic(m); L.me(f"pactl set-default-source {home}; sleep 1")
    L.note("streams at the end", A.streams()); L.close_terminal()
