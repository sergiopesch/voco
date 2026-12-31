"""ui_state.py STATE_DIR: one JSON line on where VOCO's window is, for the ui_* scenarios.
  trace   how often each event of VOCO's own trace (VOCO_HOTKEY_TRACE=1; it holds no words) has happened, the last of
          shown/dismissed, and how long the last windows took to show
  x       in an X11 session: VOCO's windows with their place, size, map state and window-manager hints, the active
          window and the window with the keyboard focus"""
import json, os, re, subprocess, sys


def sh(c):
    try: return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=8).stdout
    except Exception: return ""


out, counts, last, took = {}, {}, None, []
for name in ("hotkey-trace.previous.jsonl", "hotkey-trace.jsonl"):
    try: lines = open(os.path.join(os.path.expanduser(sys.argv[1]), name), errors="replace").read().splitlines()
    except OSError: continue
    for line in lines:
        m = re.search(r'"event":"([a-z_]+)"', line)
        if not m: continue
        counts[m[1]] = counts.get(m[1], 0) + 1
        if m[1] in ("interactive_surface_shown", "interactive_surface_dismissed"): last = m[1]
        if m[1] == "interactive_surface_shown" and (d := re.search(r'"duration_ms":(\d+)', line)): took.append(int(d[1]))
out["trace"] = {"counts": counts, "last": last, "took": took[-400:]}


def prop(wid, *names):
    r = {}
    for line in sh(f"xprop -id {wid} {' '.join(names)} 2>/dev/null").splitlines():
        if " = " in line: k, v = line.split(" = ", 1); r[k.split("(")[0].strip()] = v.strip()
        elif ":" in line: k, v = line.split(":", 1); r[k.split("(")[0].strip()] = v.strip()
    return r


def window(wid):
    info = sh(f"xwininfo -id {wid} 2>/dev/null")
    def n(label):
        m = re.search(label + r":\s+(-?\d+)", info); return int(m[1]) if m else None
    w = {"id": wid, "x": n("Absolute upper-left X"), "y": n("Absolute upper-left Y"), "w": n("Width"), "h": n("Height"),
         "map": (re.search(r"Map State:\s+(\w+)", info) or [None, None])[1], "override": "Override Redirect State: yes" in info}
    p = prop(wid, "_NET_WM_STATE", "_NET_WM_WINDOW_TYPE", "WM_CLASS", "_NET_WM_NAME", "WM_STATE", "_NET_WM_DESKTOP", "_NET_WM_USER_TIME", "WM_HINTS", "_NET_WM_PID")
    w["state"] = p.get("_NET_WM_STATE", ""); w["type"] = p.get("_NET_WM_WINDOW_TYPE", ""); w["class"] = p.get("WM_CLASS", ""); w["name"] = p.get("_NET_WM_NAME", "")
    w["wm_state"] = "managed" if "WM_STATE" in p or "window state" in sh(f"xprop -id {wid} WM_STATE 2>/dev/null") else "none"
    w["desktop"] = p.get("_NET_WM_DESKTOP", ""); w["user_time"] = p.get("_NET_WM_USER_TIME", "")
    return w


if os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY") and sh("command -v xprop"):   # Xfce tells systemd no XDG_SESSION_TYPE
    x = {"voco": [], "screen": sh("xdpyinfo 2>/dev/null | awk '/dimensions:/ {print $2}'").strip()}
    for line in sh("xwininfo -root -tree 2>/dev/null").splitlines():
        m = re.match(r'\s*(0x[0-9a-f]+) "([^"]*)": \("([^"]*)" "([^"]*)"\)', line)
        if m and "voco" in (m[3] + m[4]).lower() and m[2] == "VOCO": x["voco"].append(window(m[1]))
    active = (re.search(r"window id # (0x[0-9a-f]+)", sh("xprop -root _NET_ACTIVE_WINDOW 2>/dev/null")) or [None, None])[1]
    x["active"] = {"id": active, **prop(active, "WM_CLASS", "_NET_WM_NAME")} if active and active != "0x0" else None
    focus = sh("xdotool getwindowfocus 2>/dev/null").strip()
    x["focus"] = {"id": hex(int(focus)), **prop(focus, "WM_CLASS", "_NET_WM_NAME")} if focus.isdigit() else None
    clients = re.findall(r"0x[0-9a-f]+", sh("xprop -root _NET_CLIENT_LIST 2>/dev/null").split("#", 1)[-1])
    x["clients"] = [{"id": c, **prop(c, "WM_CLASS", "_NET_WM_STATE")} for c in clients[:40]]
    x["work"] = sh("xprop -root _NET_WORKAREA 2>/dev/null").split("=", 1)[-1].strip()[:80]
    out["x"] = x
print(json.dumps(out))
