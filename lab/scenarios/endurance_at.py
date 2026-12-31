"""Round 1 on Debian 13: every short-lived program that reads the session through AT-SPI (as a screen reader does, and
as this lab's own ax.py does) left three open files, process handles, in VOCO: 8 programs 24, 6 programs 18. Is that
VOCO's, or does every GTK 3 program there gain the same? A plain GTK 3 window stands beside VOCO, and both are counted.

Params: clients (30)."""
import json, time
import vmlib as L

CONTROL = '''import sys, gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
w = Gtk.Window(title="axcontrol"); w.add(Gtk.Button(label="Control button")); w.connect("destroy", Gtk.main_quit); w.show_all(); Gtk.main()
'''
COUNT = r'''
import json, os
out = {}
for p in filter(str.isdigit, os.listdir("/proc")):
    try:
        cmd = open(f"/proc/{p}/cmdline").read().replace("\0", " ").strip(); fds = os.listdir(f"/proc/{p}/fd"); n = 0
        for f in fds:
            try: n += "pidfd" in os.readlink(f"/proc/{p}/fd/{f}")
            except OSError: pass
        libs = open(f"/proc/{p}/maps").read()
        if "libatk-bridge" in libs or n > 2: out[p] = [cmd.split("/")[-1][:40] or open(f"/proc/{p}/comm").read().strip(), n, len(fds), "libgtk-3" in libs]
    except OSError: pass
print(json.dumps(out))
'''


def count():
    rc, out = L.sh("python3 /root/endurance_pidfd.py", timeout=60)
    try: return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): L.log("no count:", out[-300:]); return {}


def run(P):
    n = P.get("clients", 30); L.close_targets(); L.sh("cat > /root/endurance_pidfd.py", stdin=COUNT)
    L.me("cat > ~/axcontrol.py", stdin=CONTROL); L.app("python3 /home/tester/axcontrol.py", "lab-axcontrol"); time.sleep(5)
    pid, ctl = L.voco_pid(), L.me("pgrep -f '^python3 /home/tester/axcontrol.py'")[1].split()
    if not ctl: L.log("no control window:", L.me("journalctl --user -u lab-axcontrol --no-pager -o cat | tail -4")[1])
    L.log("versions:", L.sh("dpkg -l libdbus-1-3 libatk-bridge2.0-0t64 libatk-bridge2.0-0 2>/dev/null | awk '/^ii/ {print $2, $3}' | tr '\\n' ' '; rpm -q dbus-libs at-spi2-atk 2>/dev/null | tr '\\n' ' '")[1])
    a = count(); out = ""
    for _ in range(n): out = L.me("python3 ~/guest/ax.py names axcontrol", 30)[1]
    time.sleep(3); b = count(); time.sleep(30); c = count()
    grew = {p: [b[p][0], b[p][1] - a[p][1], b[p][2] - a[p][2], c.get(p, [0, 0, 0])[2] - a[p][2]] for p in b if p in a and (b[p][1] - a[p][1] or p in ([str(pid)] + ctl))}
    print("ATSPI " + json.dumps(grew), flush=True)
    L.note(f"at-spi: {n} programs that read the session came and went: process handles gained, all files gained, files gained 30 s later", json.dumps(grew))
    v, k = grew.get(str(pid)), grew.get(ctl[0]) if ctl else None
    L.log("the control as AT-SPI shows it:", out[:200])
    if v and k: L.check("at-spi: VOCO gains no more open files than any GTK 3 program", v[2] <= k[2] + 3, f"VOCO {v[2]:+d} ({v[1]:+d} process handles), a plain GTK 3 window {k[2]:+d} ({k[1]:+d}) for {n} programs")
    else: L.note("at-spi: no comparison", f"voco {pid} {v}; control {ctl} {k}")
    L.me("systemctl --user stop lab-axcontrol; pkill -f axcontrol.py; true")
