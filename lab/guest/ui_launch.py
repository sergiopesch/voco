"""ui_launch.py ENTRY STATE_DIR OUT: clicks VOCO's launcher entry (gio launch) and writes to OUT, as JSON, the time of
day of the launch and the time VOCO's own trace says its window was shown (looked for every 10 ms, for 8 s), so
that a click made from outside can be placed against it."""
import json, os, subprocess, sys, time
entry, path, out = sys.argv[1], os.path.join(os.path.expanduser(sys.argv[2]), "hotkey-trace.jsonl"), sys.argv[3]
def size():
    try: return os.path.getsize(path)
    except OSError: return 0
start = size(); r = {"launched": time.time(), "shown": None}
subprocess.Popen(["gio", "launch", entry], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
while time.time() < r["launched"] + 8:
    if size() < start: start = 0          # the trace was rotated
    try:
        with open(path, errors="replace") as f: f.seek(start); new = f.read()
    except OSError: new = ""
    if '"event":"interactive_surface_shown"' in new: r["shown"] = time.time(); break
    time.sleep(.01)
with open(out, "w") as f: f.write(json.dumps(r))
