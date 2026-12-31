"""Is it in the published release too? Puts the published 2026.0.82 in place of this branch's package on the same
computer, restarts it so GNOME loads that version's companion, and repeats what the scenarios before it look for. Its
failures are therefore facts about 2026.0.82. The branch's package is put back at the end.

Params: parts (gap, stopping, window, held, stall), and each part's own params under its name."""
import importlib
import vmlib as L


def run(P):
    L.quit_voco(); before = L.sh("sha256sum /usr/bin/voco")[1][:16]; name = "/root/voco-released." + ("rpm" if L.FAMILY == "fedora" else "deb")
    L.sh(f"curl -fsSL --retry 4 -o {name} {L.released_url()} && ls -l {name}", timeout=900, quiet=False)
    rc, out = L.pm_install(name, reinstall=True); after = L.sh("sha256sum /usr/bin/voco")[1][:16]
    if not L.check("the published 2026.0.82 is in place of the branch's package", rc == 0 and before != after, f"/usr/bin/voco {before} -> {after} {out[-200:]}"): return
    L.restart(); L.ready(120); checked = L.check
    L.check = lambda name, ok, detail="": checked("RELEASED 2026.0.82: " + name, ok, detail)
    try:
        for part in P.get("parts", ["gap", "stopping", "window"]): importlib.import_module(f"scenarios.toggle_{part}").run(P.get(part, {}))
    finally:
        L.check = checked; L.quit_voco(); L.pm_install("/root/voco." + ("rpm" if L.FAMILY == "fedora" else "deb"), reinstall=True); again = L.sh("sha256sum /usr/bin/voco")[1][:16]
        L.check("the branch's package is back", again == before, f"/usr/bin/voco {before} {again}"); L.restart(); L.ready(120)
