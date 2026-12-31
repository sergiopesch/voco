"""Is it in the published release too? Puts the published 2026.0.82 in place of this branch's package on the same
computer and repeats what the scenarios before it look for: an app stopped for a moment, windows switched with Alt+Tab,
things copied while VOCO types, and the helpers that block SIGTERM. Its failures are therefore facts about 2026.0.82.

Params: parts (stall, switch, copying, page, helpers), stalls, copies."""
import vmlib as L
from scenarios import delivery_common as C, delivery_clipboard, delivery_focus, delivery_helpers


def run(P):
    L.quit_voco(); C.end_voco(); before = L.sh("sha256sum /usr/bin/voco")[1][:16]
    name = "/root/voco-released." + ("rpm" if L.FAMILY == "fedora" else "deb")
    rc, out = L.sh(f"curl -fsSL --retry 4 -o {name} {L.released_url()} && ls -l {name}", timeout=900, quiet=False)
    rc, out = L.pm_install(name, reinstall=True); after = L.sh("sha256sum /usr/bin/voco")[1][:16]
    L.check("the published 2026.0.82 is in place of the branch's package", rc == 0 and before != after, f"/usr/bin/voco {before} -> {after} {out[-200:]}")
    checked = L.check
    def labelled(name, ok, detail=""): return checked("RELEASED 2026.0.82: " + name, ok, detail)
    L.check = labelled
    try:
        if before == after: return
        for part in P.get("parts", ["stall", "switch", "copying", "helpers"]):
            if part == "stall": delivery_focus.run({"parts": ["stall"], "stalls": P.get("stalls", {"0.45": 2, "1.0": 2, "3.0": 1})})
            elif part == "switch": delivery_focus.run({"parts": ["switch"], "words": P.get("words", 120)})
            elif part == "page": delivery_focus.run({"parts": ["page"]})
            elif part == "copying": delivery_clipboard.run({"parts": ["copying"], "copies": P.get("copies", 40)})
            elif part == "helpers": delivery_helpers.run({"parts": ["mask", "unit"]})
    finally: L.check = checked; C.real_voco()
