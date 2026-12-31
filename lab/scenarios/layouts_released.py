"""Is it in the published release too? Puts 2026.0.82 in place of the package this computer tests, signs in afresh and
repeats what failed: Slow and Bounce Keys, the Shift options, pending dead keys. Its lines begin with RELEASED, so a
failure there is a fact about 2026.0.82. Params: a11y and options, handed to those scenarios."""
import time
import vmlib as L
import scenarios.layouts_lib as K, scenarios.layouts_a11y as A, scenarios.layouts_options as O


def run(P):
    L.quit_voco(); before = L.sh("sha256sum /usr/bin/voco")[1][:16]; name = "/root/voco-released." + ("rpm" if L.FAMILY == "fedora" else "deb")
    L.sh(f"wget -q -O {name} {L.released_url()} && ls -l {name}", timeout=900, quiet=False)
    rc, out = L.pm_install(name, reinstall=True); after = L.sh("sha256sum /usr/bin/voco")[1][:16]
    L.check("the published 2026.0.82 is in place of the package under test", rc == 0 and before != after, f"/usr/bin/voco {before} -> {after} {out[-200:]}")
    L.restart(); L.ready(90); time.sleep(8)
    if before == after: return
    checked = L.check
    L.check = lambda name, ok, detail="": checked("RELEASED 2026.0.82: " + name, ok, detail)
    try:
        if P.get("a11y") is not None: A.run(P["a11y"])
        if P.get("options") is not None: O.run(P["options"])
    finally: L.check = checked
