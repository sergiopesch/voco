"""ui_ax.py: what assistive technology sees of a program, for the ui_* scenarios. Prints JSON.
  tree APP [all]        every showing node of the programs whose name contains APP (all: hidden ones too)
  focus APP             the node that has the keyboard focus
  press APP NAME [ROLE] the default action of the showing, sensitive node of that name (and role)
  find TEXT [APPS]      nodes of any program whose name contains TEXT, with where they are on the screen
  apps                  the programs on the accessibility bus
  listen FILE           runs until killed: one line in FILE for each node that gets the keyboard focus"""
import json, sys, time, gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib

S = Atspi.StateType
STATES = {"focused": S.FOCUSED, "focusable": S.FOCUSABLE, "showing": S.SHOWING, "visible": S.VISIBLE, "sensitive": S.SENSITIVE, "enabled": S.ENABLED,
          "checked": S.CHECKED, "expanded": S.EXPANDED, "expandable": S.EXPANDABLE, "selected": S.SELECTED, "editable": S.EDITABLE, "active": S.ACTIVE,
          "pressed": S.PRESSED, "required": S.REQUIRED, "invalid": S.INVALID_ENTRY, "busy": S.BUSY, "modal": S.MODAL, "checkable": S.CHECKABLE}
ACTIONABLE = ("push button", "button", "toggle button", "check box", "radio button", "switch", "combo box", "entry", "password text", "link", "slider",
              "spin button", "menu item", "check menu item", "radio menu item", "page tab", "list item", "text", "list box", "menu", "summary")


def apps(name=None):
    d, out = Atspi.get_desktop(0), []
    for i in range(d.get_child_count()):
        try:
            a = d.get_child_at_index(i)
            if a is not None and (name is None or name.lower() in (a.get_name() or "").lower()): out.append(a)
        except GLib.Error: pass
    return out


def walk(n, depth=0, limit=60):
    if n is None or depth > limit: return
    yield n, depth
    try: kids = [n.get_child_at_index(i) for i in range(min(n.get_child_count(), 400))]
    except GLib.Error: return
    for k in kids: yield from walk(k, depth + 1, limit)


def box(n, kind):
    try:
        e = n.get_extents(kind); return [e.x, e.y, e.width, e.height]
    except Exception: return None


def info(n, depth=0, text=True):
    """One node as a dictionary, or None when the program no longer answers for it."""
    try:
        s = n.get_state_set(); r = {"d": depth, "role": n.get_role_name(), "name": (n.get_name() or "").strip(), "states": [k for k, v in STATES.items() if s.contains(v)]}
    except GLib.Error: return None
    try:
        if n.get_description(): r["desc"] = n.get_description()
    except GLib.Error: pass
    try: has = n.get_interfaces() or []
    except Exception: has = []
    r["at"] = box(n, Atspi.CoordType.SCREEN) if "Component" in has else None; r["in"] = box(n, Atspi.CoordType.WINDOW) if "Component" in has else None
    try: r["actions"] = [n.get_action_name(i) for i in range(n.get_n_actions())] if "Action" in has else []
    except Exception: r["actions"] = []
    if text and "Text" in has:
        try:
            c = Atspi.Text.get_character_count(n)      # the accessible's own get_text() is another, older call and takes no range
            if c: r["text"] = Atspi.Text.get_text(n, 0, min(c, 1500)).replace("\ufffc", "").strip()
        except Exception: pass
    try:
        a = n.get_attributes() or {}
        keep = {k: v for k, v in a.items() if k in ("tag", "xml-roles", "level", "aria-current", "id", "class", "placeholder-text", "haspopup", "invalid", "live", "explicit-name")}
        if keep: r["attr"] = keep
    except Exception: pass
    return r


def nodes(app_name, everything=False):
    out = []
    for a in apps(app_name):
        for n, depth in walk(a):
            r = info(n, depth)
            if r and (everything or "showing" in r["states"] or r["role"] in ("application", "frame", "window")): out.append(r)
    return out


cmd = sys.argv[1] if len(sys.argv) > 1 else "apps"
if cmd == "apps":
    print(json.dumps([a.get_name() for a in apps()]))
elif cmd == "tree":
    print(json.dumps(nodes(sys.argv[2], len(sys.argv) > 3)))
elif cmd == "focus":
    found = None
    for a in apps(sys.argv[2]):
        for n, depth in walk(a):
            try:
                if n.get_state_set().contains(S.FOCUSED) and n.get_role_name() not in ("application", "frame", "window", "document web", "document frame"): found = info(n, depth)
            except GLib.Error: pass
    print(json.dumps(found))
elif cmd == "press":
    want, role, end = sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None, time.monotonic() + 12
    while time.monotonic() < end:
        for a in apps(sys.argv[2]):
            for n, _ in walk(a):
                try:
                    if (n.get_name() or "").strip() != want or (role and n.get_role_name() != role) or (not role and n.get_role_name() not in ACTIONABLE): continue
                    s, kind = n.get_state_set(), n.get_role_name()   # read before: the press may take the node away
                    if s.contains(S.SENSITIVE) and s.contains(S.SHOWING) and "Action" in (n.get_interfaces() or []) and n.get_n_actions() and n.do_action(0):
                        print(json.dumps({"pressed": want, "role": kind})); sys.exit(0)
                except GLib.Error: pass
        time.sleep(.3)
    print(json.dumps({"pressed": None, "wanted": want})); sys.exit(1)
elif cmd == "find":
    want, only, out = sys.argv[2].lower(), sys.argv[3].lower().split(",") if len(sys.argv) > 3 else None, []
    for a in apps():
        try: who = a.get_name() or ""
        except GLib.Error: continue
        if only and not any(o in who.lower() for o in only): continue
        for n, depth in walk(a, limit=40):
            try:
                if want in (n.get_name() or "").lower() or want in (n.get_description() or "").lower():
                    r = info(n, depth, text=False)
                    if r: r["app"] = who; out.append(r)
            except GLib.Error: pass
    print(json.dumps(out))
elif cmd == "listen":
    log = open(sys.argv[2], "a", buffering=1)
    def focused(event):
        try:
            if event.type.endswith("focused") and not event.detail1: return
            r = info(event.source, text=False)
            if r:
                try: r["app"] = event.source.get_application().get_name()
                except Exception: r["app"] = ""
                r["t"], r["event"] = time.time(), event.type; log.write(json.dumps(r) + "\n")
        except Exception as e: log.write(json.dumps({"error": repr(e), "t": time.time()}) + "\n")
    listener = Atspi.EventListener.new(focused)
    for what in ("object:state-changed:focused", "focus:"): listener.register(what)
    Atspi.event_main()
