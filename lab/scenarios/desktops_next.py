"""More desktops on the same computer: once one desktop's checks are done, the distribution's packages for another go beside
it, its own login screen signs the person in, and the same scenarios run there. A new virtual computer costs twelve minutes;
this costs six, and it is also what someone does who tries a second desktop. Each check's name begins with the desktop.
Params: steps, a list of {"desktop", "session", "scenarios", "params"}."""
import importlib, re, subprocess, sys, time, traceback
import vmlib as L

AFTER = False   # each step asks the lab's closing questions itself, on its own desktop
FEDORA = {      # Fedora's own group and package names; vmlib's table has the .deb names
    "xfce": "@xfce-desktop xfce4-terminal xfce4-screensaver mousepad lightdm lightdm-gtk xorg-x11-server-Xorg",
    "mate": "@mate-desktop mate-terminal mate-screensaver pluma lightdm lightdm-gtk xorg-x11-server-Xorg",
    "cinnamon": "@cinnamon-desktop cinnamon-screensaver gnome-terminal gnome-text-editor lightdm lightdm-gtk xorg-x11-server-Xorg",
}
TERMINAL = {"xfce": "xfce4-terminal", "mate": "mate-terminal", "cinnamon": "gnome-terminal", "cinnamon-wayland": "gnome-terminal", "kde": "konsole"}
SAVER = {"xfce": "xfce4-screensaver-command", "mate": "mate-screensaver-command", "cinnamon": "cinnamon-screensaver-command", "cinnamon-wayland": "cinnamon-screensaver-command"}
ALL_TERMS = L.TERMS


def install(de, session):
    """The desktop's packages, from the distribution. Returns whether they came."""
    if de == "gnome":
        L.note("the sessions the distribution's GNOME offers", L.sh("ls /usr/share/xsessions /usr/share/wayland-sessions 2>&1 | tr '\\n' ' '")[1])
        if session == "x11" and L.FAMILY != "fedora":
            for p in ("xserver-xorg", "gnome-session-xsession"): L.sh(f"DEBIAN_FRONTEND=noninteractive apt-get install -yq {p} 2>&1 | tail -2", timeout=400, quiet=False)
        return True
    want = FEDORA.get(de, L.OTHER[de][0]) if L.FAMILY == "fedora" else L.OTHER[de][0] + " xserver-xorg"
    run = f"dnf -yq install --allowerasing --skip-unavailable {want}" if L.FAMILY == "fedora" else f"apt-get update -q >/dev/null; apt-get install -yq {want}"
    L.sh("cat > /root/next.sh; rm -f /root/next.rc; systemd-run -q --collect --unit=lab-next bash /root/next.sh", stdin=f"exec > /root/next.log 2>&1; export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1\n{run} </dev/null; echo $? > /root/next.rc\n")
    rc = L.wait(f"{de}'s packages", lambda: L.sh("cat /root/next.rc 2>/dev/null", timeout=20)[1].strip(), 1500, 10)
    if rc != "0": L.sh("tail -30 /root/next.log", quiet=False)
    if L.FAMILY == "fedora" and de == "kde": L.sh("dnf -yq remove plasma-setup plasma-welcome 2>&1 | tail -2", timeout=200, quiet=False)
    return rc == "0"


def sign_in_to(de, session):
    """Makes this desktop the one the computer signs in to by itself, as vmlib.desktop() does for its first."""
    if de == "gnome":
        dm = "gdm" if L.FAMILY == "fedora" else "gdm3"; conf = {"ubuntu": "/etc/gdm3/custom.conf", "debian": "/etc/gdm3/daemon.conf", "fedora": "/etc/gdm/custom.conf"}[L.FAMILY]
        L.sh(f"printf '[daemon]\\nAutomaticLoginEnable=True\\nAutomaticLogin=tester\\nWaylandEnable={'false' if session == 'x11' else 'true'}\\n' > {conf}")
    else:
        dm, name = L.OTHER[de][1:3]
        if de == "kde": name = next((n for n in (("plasmax11", "plasma") if session == "x11" else ("plasma", "plasmawayland")) if L.sh(f"test -e /usr/share/{'xsessions' if session == 'x11' else 'wayland-sessions'}/{n}.desktop")[0] == 0), name)
        L.sh(f"""ls /usr/share/xsessions /usr/share/wayland-sessions; mkdir -p /etc/lightdm/lightdm.conf.d /etc/sddm.conf.d; groupadd -rf autologin; usermod -aG autologin tester
printf '[Seat:*]\\nautologin-user=tester\\nautologin-session={name}\\nuser-session={name}\\n' > /etc/lightdm/lightdm.conf.d/50-lab.conf
printf '[Autologin]\\nUser=tester\\nSession={name}\\n' > /etc/sddm.conf.d/50-lab.conf""", quiet=False)
        if de == "kde": L.sh("w=$(command -v kwriteconfig6 || command -v kwriteconfig5); $w --file kscreenlockerrc --group Daemon --key Autolock false; $w --file kwalletrc --group Wallet --key Enabled false; mkdir -p ~/.config/environment.d; echo QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 > ~/.config/environment.d/a11y.conf", "tester")
    # The one login screen: Debian's units have no [Install] part and read their name from a file, so both are written.
    L.sh(f"""command -v {dm} > /etc/X11/default-display-manager; systemctl disable gdm3 gdm lightdm sddm plasmalogin 2>/dev/null; systemctl enable --force {dm} 2>&1 | tail -2
u=$(systemctl show -p FragmentPath --value {dm}); [ -n "$u" ] && ln -sfn $u /etc/systemd/system/display-manager.service; systemctl daemon-reload; systemctl set-default graphical.target; ls -l /etc/systemd/system/display-manager.service; apt-get clean 2>/dev/null; df -h / | tail -1""", quiet=False)
    L.sh("""g() { dbus-run-session gsettings set "$@"; }
g org.cinnamon.desktop.session idle-delay 0; g org.cinnamon.desktop.interface toolkit-accessibility true; g org.mate.screensaver idle-activation-enabled false; g org.mate.interface accessibility true; g org.gnome.desktop.interface toolkit-accessibility true""", "tester")


def become(de, session):
    """The lab's own hands and eyes, turned to another desktop: everything vmlib works out once, at its start."""
    L.DE, L.SESSION = de, session; L.OWN_KEY = de == "gnome" or session == "x11"; L.SAVER = SAVER.get(de)
    L.UP = "gnome-shell" if de == "gnome" else L.OTHER[de][3]
    L.TERMS = (f"command -v {TERMINAL[de]} || {{ {ALL_TERMS}; }}" if de in TERMINAL else ALL_TERMS)


def came_up():
    """Restarts into the new desktop. vmlib.restart() would end the whole job where no desktop comes up, so this asks first."""
    L.sh("systemctl reboot")
    for u in ("root", "tester"): subprocess.run(L.SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    time.sleep(8); L.up()
    ok = L.wait("the desktop", lambda: L.me(f"pgrep -x {L.UP}")[0] == 0 and L.me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0, 150, 2); time.sleep(12); L.q.shot("signed-in")
    kind = L.me("loginctl show-session $(loginctl list-sessions --no-legend | awk '/seat0/ && /tester/ {print $1; exit}') -p Type --value")[1].strip()
    if L.DE == "gnome": L.q.chord("esc")   # GNOME opens on its overview
    said = L.me("echo $XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP $WAYLAND_DISPLAY $DISPLAY; for c in gnome-shell xfce4-session mate-session cinnamon plasmashell; do $c --version 2>/dev/null | head -1; done; loginctl list-sessions --no-legend")[1]
    right = bool(ok) and kind == L.SESSION; L.log("the session is", kind, "|", said[:300])
    if not right: L.sh("journalctl -b -p warning --no-pager | tail -40; systemctl status display-manager --no-pager | head -20; tail -20 /var/log/lightdm/lightdm.log 2>/dev/null", quiet=False)
    return right


def run(P):
    check, shot, done = L.check, L.QMP.shot, []
    end = L.T0 + 60 * (L.LAB.get("minutes", 75) + 12)   # the job is killed 50 minutes after its minutes; no scenario begins later than this
    try:
        for step in P["steps"]:
            de, session = step["desktop"], step.get("session", "wayland"); label = f"{de} {session}"; prefix = re.sub(r"[^a-z0-9]+", "-", label)
            if time.monotonic() > end - 20 * 60: check(f"{label}: tried", None, "no time left for it"); continue
            L.check = lambda name, ok, detail="", label=label: check(f"{label}: {name}", ok, detail)
            L.QMP.shot = lambda s, name, prefix=prefix: shot(s, f"{prefix}-{name}")
            t = time.monotonic(); L.log("———————— another desktop:", label); L.close_targets(); L.quit_voco()
            if not install(de, session): L.check("the desktop's packages install", False, L.sh("tail -4 /root/next.log")[1][-700:]); continue
            sign_in_to(de, session); become(de, session)
            if not came_up(): L.check("the lab signs in to it", False, "no such session came up"); continue
            L.note("signed in", f"{time.monotonic() - t:.0f} s after the last desktop's checks")
            for name in step.get("scenarios", ("desktops_journey", "basics", "stops", "desktops_lock")):
                if time.monotonic() > end: L.note(f"{name} was tried", "no time left for it"); continue
                for m in ("lock", "desktops_lock", "desktops_journey"): sys.modules.pop(f"scenarios.{m}", None)   # they read the desktop as they load
                mod = importlib.import_module(f"scenarios.{name}")
                if name == "desktops_journey": crop = mod.crop; mod.crop = lambda n, *a, crop=crop, prefix=prefix, **k: crop(f"{prefix}-{n}", *a, **k)
                since = L.now(); L.log("scenario", name, "begins on", label)
                try: mod.run(step.get("params", {}).get(name, {}))
                except Exception as e: traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)); L.q.shot(f"{name}-exception")
                try: L.after(name, since)
                except Exception as e: traceback.print_exc(); L.check(f"{name}: the checks after it ran", False, repr(e))
            done.append(label)
    finally: L.check, L.QMP.shot = check, shot
    L.note("the desktops tried after the first", ", ".join(done) or "none")
