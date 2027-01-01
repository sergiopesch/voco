"""The published 2026.0.82 put in place of this branch's package on the same computer, for the same questions about its
windows: which of the faults seen here are already with people. Every result is marked RELEASED, and a fault of that
release fails here too.
params: scenarios ({name of a ui_ scenario: its params}; default a few of ui_popover's and ui_open's questions)."""
import importlib, time
import vmlib as L
from scenarios import ui_common as C


def run(P):
    L.quit_voco(); before = L.sh("sha256sum /usr/bin/voco")[1][:16]; name = "/root/voco-released." + ("rpm" if L.FAMILY == "fedora" else "deb")
    L.sh(f"curl -fsSL --retry 4 -o {name} {L.released_url()} && ls -l {name}", timeout=900, quiet=False)
    rc, out = L.pm_install(name, reinstall=True); after = L.sh("sha256sum /usr/bin/voco")[1][:16]
    put = L.check("the published 2026.0.82 is in place of the branch's package", rc == 0 and before != after, f"/usr/bin/voco {before} -> {after} {out[-200:]}")
    checked = L.check
    def labelled(name, ok, detail=""): return checked("RELEASED 2026.0.82: " + name, ok, detail)
    L.restart(); L.ready(90); time.sleep(8)      # GNOME Shell loads the companion that came with the package only when a session starts
    if not put: return
    L.check = labelled; C.TRACED = False      # a session's autostart doesn't always read environment.d, so VOCO is started with its trace once more
    try:
        for name, params in P.get("scenarios", {"ui_popover": {"parts": ["away"]}, "ui_open": {"times": 8}}).items():
            C.part(f"released: {name}", importlib.import_module(f"scenarios.{name}").run, params)
    finally: L.check = checked; C.ensure_hidden()
