"""ax.py: reads and presses a program's controls through AT-SPI.
ax.py names APP | press APP NAME [SECONDS] | text APP"""
import sys, time, gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib
def app(name):
    d = Atspi.get_desktop(0)
    return [a for a in (d.get_child_at_index(i) for i in range(d.get_child_count())) if a and name.lower() in (a.get_name() or "").lower()]
def walk(n, depth=0):
    if n is None or depth > 40: return
    yield n
    try: kids = [n.get_child_at_index(i) for i in range(min(n.get_child_count(), 300))]
    except GLib.Error: return
    for k in kids: yield from walk(k, depth + 1)
def nodes(name):
    for a in app(name): yield from walk(a)
cmd, who = sys.argv[1:3]
if cmd == "names":
    seen = []
    for n in nodes(who):
        try:
            t = f"{n.get_role_name()}: {(n.get_name() or '').strip()}"
            if (n.get_name() or "").strip() and n.get_state_set().contains(Atspi.StateType.SHOWING): seen.append(t)
        except GLib.Error: pass
    print("\n".join(dict.fromkeys(seen))[:6000])
elif cmd == "press":
    want, end = sys.argv[3], time.monotonic() + float(sys.argv[4] if len(sys.argv) > 4 else 20)
    while time.monotonic() < end:
        for n in nodes(who):
            try:
                if (n.get_name() or "").strip() != want or n.get_role_name() not in ("push button", "button", "radio button", "toggle button", "check box", "switch", "page tab"): continue
                s = n.get_state_set()
                if not s.contains(Atspi.StateType.SENSITIVE) or not s.contains(Atspi.StateType.SHOWING): continue
                if n.get_n_actions() and n.do_action(0): print("pressed", want); sys.exit(0)
            except GLib.Error: pass
        time.sleep(.3)
    print("no control named", want); sys.exit(1)
elif cmd == "text":
    best = ""
    for n in nodes(who):
        try:
            t = n.get_text_iface() if hasattr(n, "get_text_iface") else n
            if n.get_role_name() in ("text", "text box", "entry", "document text", "terminal", "paragraph") and n.get_state_set().contains(Atspi.StateType.EDITABLE):
                c = Atspi.Text.get_character_count(n); s = Atspi.Text.get_text(n, 0, c)
                if len(s) > len(best): best = s
        except (GLib.Error, TypeError): pass
    print(best, end="")
elif cmd == "portal":
    # GNOME's own dialog: turn on Allow Remote Interaction, then Share.
    def button(n): return n.get_role_name() in ("push button", "button")
    end, on = time.monotonic() + 30, False
    while time.monotonic() < end:
        for n in nodes("xdg-desktop-portal-gnome"):
            try:
                name = (n.get_name() or "").strip()
                if not on and n.get_n_actions():
                    acts = [n.get_action_name(i) for i in range(n.get_n_actions())]
                    if "toggle" in acts or name == "Allow Remote Interaction" or n.get_role_name() in ("switch", "toggle button"):
                        n.do_action(acts.index("toggle") if "toggle" in acts else 0); on = True; print("turned on", name, n.get_role_name()); time.sleep(.5)
                elif on and name == "Share" and button(n) and n.get_state_set().contains(Atspi.StateType.SENSITIVE):
                    n.do_action(0); print("shared"); sys.exit(0)
            except GLib.Error: pass
        time.sleep(.4)
    print("no portal dialog"); sys.exit(1)
