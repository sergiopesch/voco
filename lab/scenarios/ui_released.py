"""The published 2026.0.82 put in place of this branch's package on the same computer, for the same questions about its
windows: which of the faults seen here are already with people. Every result is marked RELEASED.
params: parts (open, away, cycles, surfaces), times (24), cycles (40)."""
import time
import vmlib as L
from scenarios import ui_common as C, ui_open, ui_popover, ui_surfaces


def run(P):
    L.quit_voco(); before = L.sh("sha256sum /usr/bin/voco")[1][:16]; name = "/root/voco-released." + ("rpm" if L.FAMILY == "fedora" else "deb")
    L.sh(f"curl -fsSL --retry 4 -o {name} {L.released_url()} && ls -l {name}", timeout=900, quiet=False)
    rc, out = L.pm_install(name, reinstall=True); after = L.sh("sha256sum /usr/bin/voco")[1][:16]
    put = L.check("the published 2026.0.82 is in place of the branch's package", rc == 0 and before != after, f"/usr/bin/voco {before} -> {after} {out[-200:]}")
    checked = L.check
    def labelled(name, ok, detail=""): return checked("RELEASED 2026.0.82: " + name, ok, detail)
    L.restart(); L.ready(90); time.sleep(8)      # GNOME Shell loads the companion that came with the package only when a session starts
    if not put: return
    L.check = labelled
    try:
        for part in P.get("parts", ["open", "away"]):
            if part == "open": C.part("released: open", ui_open.run, {"times": P.get("times", 24)})
            elif part == "surfaces": C.part("released: surfaces", ui_surfaces.run, {})
            else: C.part(f"released: {part}", ui_popover.run, {"parts": [part], "cycles": P.get("cycles", 40)})
    finally: L.check = checked; C.ensure_hidden()
