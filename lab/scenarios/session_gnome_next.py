"""GNOME beside another desktop on one computer: installs the distribution's GNOME, signs in to it, and runs scenarios
there as desktops_next does for the desktops it can install itself. VOCO's first start in a new GNOME sets up its
companion, which the shell loads at the next login, so the session scenarios restart the computer once more.
Params: session (wayland), scenarios, params."""
import vmlib as L
from scenarios import desktops_next

AFTER = False


def run(P):
    L.close_targets(); L.quit_voco()
    L.sh("cat > /root/gnome.sh; rm -f /root/gnome.rc; systemd-run -q --collect --unit=lab-gnome bash /root/gnome.sh",
         stdin="exec > /root/gnome.log 2>&1; export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1\napt-get update -q >/dev/null; apt-get install -yq gnome-core gnome-text-editor </dev/null; echo $? > /root/gnome.rc\n")
    rc = L.wait("GNOME's packages", lambda: L.sh("cat /root/gnome.rc 2>/dev/null", timeout=20)[1].strip(), 1500, 10)
    if rc != "0": return L.check("GNOME's packages install", False, L.sh("tail -8 /root/gnome.log")[1][-900:])
    # What the lab set up for the compositor started from the console must not start or answer in GNOME. The session
    # scenarios' own mark goes too, so that they restart the computer and find the companion loaded.
    L.sh("mv /home/tester/.bash_profile /home/tester/.bash_profile.sway 2>/dev/null; rm -f /home/tester/voco.log /root/session-prepared; true")
    desktops_next.run({"steps": [{"desktop": "gnome", "session": P.get("session", "wayland"), "scenarios": P["scenarios"], "params": P.get("params", {})}]})
