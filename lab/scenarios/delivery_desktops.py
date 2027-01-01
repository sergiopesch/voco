"""The delivery scenarios again on more desktops of the same computer. desktops_next.py's own steps add a packaged desktop and sign
in to it; Sway and Hyprland are added here, started from the first console as vmlib.desktop() starts them. Every check's
name begins with the desktop, so one computer shows what its routes have in common: xclip or wl-copy; the companion, VOCO's own
keyboard, the compositor's or XTEST.

Params: steps, a list of {"desktop", "session", "scenarios", "params"}; last, the minutes a step needs to be worth beginning."""
import importlib, os, re, time, traceback
import vmlib as L
from scenarios import desktops_next as N

AFTER = False   # each step asks the lab's closing questions itself, on its own desktop
OWN_CONSOLE = ("sway", "hyprland")


def start_from_console(de):
    """Sway or Hyprland from an automatic login on the first console, with the settings vmlib.desktop() writes for them."""
    exe = L.OTHER[de][2]; up = "dbus-update-activation-environment --systemd WAYLAND_DISPLAY DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE SWAYSOCK HYPRLAND_INSTANCE_SIGNATURE"
    if de == "sway": path, conf = "/home/tester/.config/sway/config", f"exec {up}\ninclude /etc/sway/config\nbindsym F8 exec voco --toggle\nbindsym Shift+F8 exec voco --toggle\nexec ~/start-voco\n"
    else: path, conf = "/home/tester/.config/hypr/hyprland.conf", f"exec-once = {up}\nmonitor = ,1280x800,0x0,1\nmisc {{\n disable_hyprland_logo = true\n}}\nbind = , F8, exec, voco --toggle\nbind = SHIFT, F8, exec, voco --toggle\nexec-once = ~/start-voco\n"
    L.sh(f"mkdir -p {os.path.dirname(path)}; cat > {path}", stdin=conf)
    L.sh("cat > /home/tester/.bash_profile", stdin=f'[ "$(tty)" = /dev/tty1 ] && export XDG_CURRENT_DESKTOP={de} WLR_RENDERER_ALLOW_SOFTWARE=1 && exec {exe} > ~/session.log 2>&1\n')
    L.sh("cat > /home/tester/start-voco; chmod +x /home/tester/start-voco", stdin=f"#!/bin/bash\nVOCO_PERFORMANCE_LOG=1 RUST_LOG={L.LOGLEVEL} voco >> ~/voco.log 2>&1\n")
    L.sh("mkdir -p /etc/systemd/system/getty@tty1.service.d; cat > /etc/systemd/system/getty@tty1.service.d/a.conf", stdin="[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin tester --noclear %I linux\n")
    L.sh("chown -R tester: /home/tester; systemctl disable gdm3 gdm lightdm sddm 2>/dev/null; systemctl set-default multi-user.target; systemctl daemon-reload; apt-get clean; df -h / | tail -1", quiet=False)


def go_to(de, session):
    """Installs a desktop beside the ones there are, signs in to it, and finds VOCO running there."""
    L.close_targets(); L.quit_voco()
    if not N.install(de, session): return L.check("the desktop's packages install", False, L.sh("tail -6 /root/next.log")[1][-700:])
    # A console login that starts one compositor must not start it beside the next desktop.
    L.sh("rm -f /home/tester/.bash_profile /etc/systemd/system/getty@tty1.service.d/a.conf /home/tester/voco.log; systemctl daemon-reload")
    N.become(de, session)
    if de in OWN_CONSOLE: L.TERMS = "command -v foot"; start_from_console(de)
    else:
        N.sign_in_to(de, session)
        if not L.OWN_KEY: L.bind_f8()
    # A login on a console stays one of type tty for loginctl, also while Sway or Hyprland runs in it.
    here = N.came_up() or de in OWN_CONSOLE and L.me(f"pgrep -x {L.UP} && test -n \"$WAYLAND_DISPLAY\"")[0] == 0
    if not here: return L.check("the lab signs in to it", False, "no such session came up: " + L.me("tail -5 ~/session.log 2>/dev/null")[1][-500:])
    if not L.ready(90): L.log("VOCO didn't start by itself here\n" + L.voco_log(12)); L.start_voco()
    ok = bool(L.ready(60)); time.sleep(6)
    L.me("voco --check-desktop-input; echo check-desktop-input=$?; voco --check-panel 2>&1 | tail -2; pgrep -a xclip; pgrep -a wl-copy; true", quiet=False)
    return L.check("VOCO runs on it", ok, "" if ok else L.voco_log(20)) and ok


def run(P):
    check, shot, done = L.check, L.QMP.shot, []; end = L.T0 + 60 * (L.LAB.get("minutes", 75) + 8)   # the job is killed 50 minutes after its minutes
    try:
        for step in P["steps"]:
            de, session = step["desktop"], step.get("session", "wayland"); label = f"{de} {session}"; prefix = re.sub(r"[^a-z0-9]+", "-", label)
            if time.monotonic() > end - 60 * P.get("last", 25): check(f"{label}: tried", None, "no time left for it"); continue
            L.check = lambda name, ok, detail="", label=label: check(f"{label}: {name}", ok, detail)
            L.QMP.shot = lambda s, name, prefix=prefix: shot(s, f"{prefix}-{name}")
            t = time.monotonic(); L.log("———————— another desktop:", label)
            if not go_to(de, session): continue
            L.note("signed in", f"{time.monotonic() - t:.0f} s after the last desktop's checks")
            for name in step["scenarios"]:
                if time.monotonic() > end: L.note(f"{name} was tried", "no time left for it"); continue
                since = L.now(); L.log("scenario", name, "begins on", label)
                try: importlib.import_module(f"scenarios.{name}").run(step.get("params", {}).get(name, {}))
                except Exception as e: traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)); L.q.shot(f"{name}-exception")
                try: L.after(name, since)
                except Exception as e: traceback.print_exc(); L.check(f"{name}: the checks after it ran", False, repr(e))
            done.append(label)
    finally: L.check, L.QMP.shot = check, shot
    L.note("the desktops tried after the first", ", ".join(done) or "none")
