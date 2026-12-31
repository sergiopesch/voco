"""ui_menu.py: VOCO's tray icon as a tray host sees it (StatusNotifierItem and its menu over D-Bus). Prints JSON.
  ui_menu.py show            the host, the item's properties and every menu item (label, enabled, visible, checked)
  ui_menu.py click LABEL     what a host sends when the person chooses that item"""
import json, subprocess, sys, time, gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
def call(name, path, iface, method, args=None, reply=None, timeout=4000):
    return bus.call_sync(name, path, iface, method, args, GLib.VariantType(reply) if reply else None, Gio.DBusCallFlags.NONE, timeout, None).unpack()
def get(name, path, iface, prop):
    try: return call(name, path, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (iface, prop)), "(v)")[0]
    except GLib.Error as e: return f"error: {e.message[:120]}"


out = {"host": None, "items": [], "voco": None}
pid = subprocess.run("pgrep -x voco | head -1", shell=True, capture_output=True, text=True).stdout.strip()
try: out["host"] = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", ("org.kde.StatusNotifierWatcher",)), "(b)")[0]
except GLib.Error as e: out["host"] = f"error: {e.message[:120]}"
registered = []
if out["host"] is True:
    registered = get("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher", "RegisteredStatusNotifierItems")
    out["registered"] = registered; out["host_registered"] = get("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher", "IsStatusNotifierHostRegistered")
item = None
for entry in registered if isinstance(registered, list) else []:
    name, path = (entry.split("/", 1)[0], "/" + entry.split("/", 1)[1]) if "/" in entry else (entry, "/StatusNotifierItem")
    try: owner = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)")[0]
    except GLib.Error: continue
    if str(owner) == pid: item = (name, path)
if item:
    name, path = item; I = "org.kde.StatusNotifierItem"
    out["voco"] = {"bus": name, "path": path, **{p: get(name, path, I, p) for p in ("Id", "Title", "Status", "Category", "IconName", "IconThemePath", "Menu", "XAyatanaLabel", "ItemIsMenu")}}
    menu = out["voco"]["Menu"]
    def flat(node, depth=0, parent=0):
        ident, props, kids = node
        if ident: out["items"].append({"id": ident, "depth": depth, "parent": parent, "label": str(props.get("label", "")).replace("_", ""), "enabled": props.get("enabled", True),
            "visible": props.get("visible", True), "type": props.get("type", ""), "toggle": props.get("toggle-state", None), "submenu": props.get("children-display", "")})
        for k in kids: flat(k, depth + 1, ident)
    try:
        if isinstance(menu, str) and menu.startswith("/"):
            try: call(name, menu, "com.canonical.dbusmenu", "AboutToShow", GLib.Variant("(i)", (0,)), "(b)")
            except GLib.Error: pass
            revision, layout = call(name, menu, "com.canonical.dbusmenu", "GetLayout", GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))"); flat(layout)
    except GLib.Error as e: out["menu_error"] = e.message[:200]
    if len(sys.argv) > 2 and sys.argv[1] == "click":
        want = sys.argv[2]; hit = [i for i in out["items"] if i["label"].strip(" ✓") == want]
        out["clicked"] = None
        if hit:
            try:
                if hit[0]["parent"]: call(name, menu, "com.canonical.dbusmenu", "AboutToShow", GLib.Variant("(i)", (hit[0]["parent"],)), "(b)")
            except GLib.Error: pass
            try:
                call(name, menu, "com.canonical.dbusmenu", "Event", GLib.Variant("(isvu)", (hit[0]["id"], "clicked", GLib.Variant("s", ""), int(time.time()) & 0xffffffff)))
                out["clicked"] = hit[0]
            except GLib.Error as e: out["click_error"] = e.message[:200]
print(json.dumps(out))
