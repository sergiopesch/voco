"""Boots one distribution's own cloud image under KVM, installs its desktop and the complete VOCO package built from
this branch, uses VOCO as a person would, and then as hard as a person could: real key presses from QEMU's keyboard,
speech through an emulated sound card, text read back from real apps, and faults made in the machine itself."""
import base64, json, os, re, shlex, socket, subprocess, sys, time, traceback, urllib.request
from pathlib import Path

LAB = json.loads(os.environ["LAB"]); D, SESSION, DE = LAB["distro"], LAB["session"], LAB.get("desktop", "gnome")
REPO = Path(__file__).resolve().parent.parent; W = Path("/tmp/labvm"); W.mkdir(exist_ok=True)
RESULTS, T0, q = [], time.monotonic(), None
KIND = LAB.get("package", "deb"); SNAP = KIND == "snap"; PLAN = LAB.get("plan", []); CPUS = LAB.get("cpus", 4)
FAMILY = "fedora" if D.startswith("fedora") else "debian" if D.startswith("debian") else "ubuntu"
CLIPS = {c["id"]: c for c in json.load(open(REPO / "tests/fixtures/speech/manifest.json"))["fixtures"]}


def log(*a): print(f"[{time.monotonic() - T0:7.1f}]", *a, flush=True)
def group(t): print(f"::group::{t}", flush=True)
def end(): print("::endgroup::", flush=True)
def check(name, ok, detail=""):
    RESULTS.append((name, ok, str(detail)))
    log("PASS" if ok else "FAIL" if ok is False else "NOTE", name, "|", str(detail)[:1500])
    return ok


# ── The virtual computer ────────────────────────────────────────────────
def image():
    if D == "ubuntu2404": return "https://cloud-images.ubuntu.com/releases/24.04/release/ubuntu-24.04-server-cloudimg-amd64.img"
    if D == "ubuntu2604": return "https://cloud-images.ubuntu.com/releases/26.04/release/ubuntu-26.04-server-cloudimg-amd64.img"
    if D == "debian13": return "https://cloud.debian.org/images/cloud/trixie/latest/debian-13-generic-amd64.qcow2"
    base = "https://dl.fedoraproject.org/pub/fedora/linux/releases/44/Cloud/x86_64/images/"
    page = urllib.request.urlopen(base, timeout=60).read().decode()
    return base + re.search(r'Fedora-Cloud-Base-Generic[^"<>]*?\.qcow2', page)[0]


def boot():
    global qemu
    for f in ("qmp",): (W / f).unlink(missing_ok=True)
    qemu = subprocess.Popen(["qemu-system-x86_64", "-machine", "q35", "-accel", "kvm", "-cpu", "host", "-smp", str(CPUS), "-m", LAB.get("ram", "9G"),
        "-drive", f"file={W}/disk.qcow2,if=virtio,cache=unsafe", "-drive", f"file={W}/seed.img,if=virtio,format=raw",
        "-netdev", "user,id=n,hostfwd=tcp:127.0.0.1:2222-:22", "-device", "virtio-net-pci,netdev=n",
        "-vga", "none", "-device", "virtio-vga,xres=1280,yres=800", "-display", "none",
        "-device", "qemu-xhci", "-device", "usb-kbd", "-device", "usb-tablet",
        "-audiodev", "pa,id=a,in.name=labmic.monitor,out.name=labout,server=unix:/tmp/labpulse.sock,in.latency=40000,timer-period=5000",
        "-device", "intel-hda", "-device", "hda-micro,audiodev=a",
        "-qmp", f"unix:{W}/qmp,server,nowait", "-serial", f"file:{W}/serial.log"], stderr=open(W / "qemu.log", "a"))


SSH = ["ssh", "-i", f"{W}/key", "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=5",
       "-o", "ControlMaster=auto", "-o", f"ControlPath={W}/cm-%r", "-o", "ControlPersist=900", "-o", "ServerAliveInterval=4", "-o", "ServerAliveCountMax=3"]
def sh(cmd, user="root", timeout=120, quiet=True, stdin=None, keep=4000):
    try: p = subprocess.run(SSH + [f"{user}@127.0.0.1", cmd], capture_output=True, text=True, timeout=timeout, input=stdin, errors="replace")
    except subprocess.TimeoutExpired as e: return 124, f"timeout {timeout}s: {(e.stdout or b'')[-800:]}"
    out = (p.stdout + p.stderr).strip()
    if not quiet: log(f"$ {cmd[:160]} -> {p.returncode}\n{out[-keep:]}")
    return p.returncode, out


ENV = 'export XDG_RUNTIME_DIR=/run/user/$(id -u) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus; eval "$(systemctl --user show-environment | grep -E "^(DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|XDG_CURRENT_DESKTOP|XDG_SESSION_TYPE|XDG_DATA_DIRS)=" | sed "s/^/export /")"; '
if LAB.get("locale"): ENV += f'export LANG={LAB["locale"]} LANGUAGE= ; unset LC_ALL; '
def me(cmd, timeout=60, quiet=True): return sh(ENV + cmd, "tester", timeout, quiet)
def app(cmd, unit=None):
    """Starts a program as part of the desktop session, not of this SSH login."""
    return me(f"systemd-run --user --collect -q {'--unit=' + unit if unit else ''} -- {cmd}")


def wait(what, f, seconds, step=1.0):
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if v := f(): return v
        time.sleep(step)
    log("gave up waiting for", what); return None


def up(): wait("ssh", lambda: sh("true", timeout=10)[0] == 0, 240, 2) or fatal("the computer never answered")
def fatal(why):
    check("lab", False, why); print(open(W / "serial.log", errors="replace").read()[-3000:]); summary(); sys.exit(1)


class QMP:
    def __init__(s):
        s.s = socket.socket(socket.AF_UNIX); s.s.settimeout(30); s.s.connect(f"{W}/qmp"); s.f = s.s.makefile("rw"); s.f.readline(); s.q("qmp_capabilities")
    def q(s, c, **a):
        s.f.write(json.dumps({"execute": c, "arguments": a}) + "\n"); s.f.flush()
        while True:
            r = json.loads(s.f.readline())
            if "return" in r: return r["return"]
            if "error" in r: raise RuntimeError(r)
    def key(s, k, down): s.q("input-send-event", events=[{"type": "key", "data": {"key": {"type": "qcode", "data": k}, "down": down}}])
    def chord(s, keys, hold=.08, last_up_first=True):
        keys = keys.split("+")
        for k in keys: s.key(k, True); time.sleep(.03)
        time.sleep(hold)
        for k in (reversed(keys) if last_up_first else keys): s.key(k, False); time.sleep(.03)
    def type(s, text):
        for c in text: s.chord(c, .03); time.sleep(.03)
    def click(s, x, y, button="left"):
        # Come from elsewhere, as a hand does: some desktops give a new window its place only once the pointer moves.
        for d in (90, 45): s.q("input-send-event", events=[{"type": "abs", "data": {"axis": "x", "value": (x + d) * 32767 // 1280}}, {"type": "abs", "data": {"axis": "y", "value": (y + d) * 32767 // 800}}]); time.sleep(.05)
        s.q("input-send-event", events=[{"type": "abs", "data": {"axis": "x", "value": x * 32767 // 1280}}, {"type": "abs", "data": {"axis": "y", "value": y * 32767 // 800}}]); time.sleep(.2)
        for d in (True, False): s.q("input-send-event", events=[{"type": "btn", "data": {"button": button, "down": d}}]); time.sleep(.08)
    def shot(s, name):
        p = f"{W}/{name}"
        try:
            s.q("screendump", filename=p + ".png", format="png"); subprocess.run(["convert", p + ".png", "-resize", "900x", "-quality", "38", p + ".jpg"], check=True)
            print(f"SHOT {name} {base64.b64encode(open(p + '.jpg', 'rb').read()).decode()}", flush=True)
        except Exception as e: log("no screenshot", name, e)


# ── Making the desktop ──────────────────────────────────────────────────
def host_audio():
    subprocess.run(["pulseaudio", "-n", "-D", "--exit-idle-time=-1", "--disallow-exit", "-L", "module-native-protocol-unix auth-anonymous=1 socket=/tmp/labpulse.sock",
        "-L", "module-null-sink sink_name=labmic rate=48000", "-L", "module-null-sink sink_name=labout rate=48000"], check=True)
def play(wav): return subprocess.Popen(["paplay", "-s", "unix:/tmp/labpulse.sock", "-d", "labmic", str(wav)])


def prepare():
    url = image(); log("image", url)
    subprocess.run(["curl", "-fsSL", "--retry", "4", "-o", f"{W}/disk.qcow2", url], check=True)
    subprocess.run(["qemu-img", "resize", "-q", f"{W}/disk.qcow2", "32G"], check=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", f"{W}/key"], check=True)
    key = open(f"{W}/key.pub").read().strip()
    (W / "user").write_text(f"""#cloud-config
hostname: labvm
disable_root: false
ssh_pwauth: false
users:
  - name: root
    ssh_authorized_keys: ["{key}"]
  - name: tester
    gecos: Alex Rivers
    shell: /bin/bash
    lock_passwd: false
    plain_text_passwd: tester
    sudo: ALL=(ALL) NOPASSWD:ALL
    ssh_authorized_keys: ["{key}"]
""")
    (W / "meta").write_text("instance-id: lab\nlocal-hostname: labvm\n")
    subprocess.run(["cloud-localds", f"{W}/seed.img", f"{W}/user", f"{W}/meta"], check=True)
    boot(); up(); sh("cloud-init status --wait", timeout=300, quiet=False); log("booted"); sh("cat /etc/os-release | head -4; uname -r; nproc; free -m | head -2", quiet=False)
    if loc := LAB.get("locale"):
        two = loc[:2]
        sh((f"dnf -yq install glibc-langpack-{two} && localectl set-locale LANG={loc}" if FAMILY == "fedora" else
            f"export DEBIAN_FRONTEND=noninteractive; apt-get update -q >/dev/null; apt-get install -yq locales >/dev/null; sed -i 's/^# *{loc} /{loc} /' /etc/locale.gen; grep -q '^{loc}' /etc/locale.gen || echo '{loc} UTF-8' >> /etc/locale.gen; locale-gen >/dev/null; update-locale LANG={loc}")
            + f"; locale -a | grep -i '^{two}'; cat /etc/default/locale /etc/locale.conf 2>/dev/null", timeout=400, quiet=False)


DESK = {
    "ubuntu": "apt-get install -yq linux-generic ubuntu-desktop-minimal gnome-text-editor python3-gi gir1.2-atspi-2.0 acl pulseaudio-utils",
    "debian": "apt-get install -yq gnome-core firefox-esr gnome-text-editor python3-gi gir1.2-atspi-2.0 acl pulseaudio-utils sudo wget",
    "fedora": "dnf -yq install --allowerasing @workstation-product-environment kernel-modules kernel-modules-extra ptyxis firefox gnome-text-editor python3-gobject at-spi2-core acl pulseaudio-utils wget dbus-daemon",
}
AUDIO = "pipewire-audio wireplumber pipewire-pulse pulseaudio-utils python3-gi gir1.2-atspi-2.0 at-spi2-core acl wget xdg-utils gsettings-desktop-schemas"
OTHER = {  # packages, display manager, session file, the process that says the desktop is up
    "xfce": ("xfce4 xfce4-terminal xfce4-screensaver mousepad lightdm lightdm-gtk-greeter", "lightdm", "xfce", "xfce4-panel"),
    "mate": ("mate-desktop-environment-core mate-terminal mate-screensaver mate-media pluma lightdm lightdm-gtk-greeter", "lightdm", "mate", "mate-panel"),
    "cinnamon": ("cinnamon cinnamon-screensaver gnome-terminal gnome-text-editor lightdm lightdm-gtk-greeter", "lightdm", "cinnamon", "cinnamon"),
    "cinnamon-wayland": ("cinnamon gnome-terminal gnome-text-editor lightdm lightdm-gtk-greeter xwayland", "lightdm", "cinnamon-wayland", "cinnamon"),
    "kde": ("kde-plasma-desktop konsole sddm" if FAMILY != "fedora" else "@kde-desktop konsole sddm", "sddm", "plasmax11" if D == "debian13" and SESSION == "x11" else "plasma", "plasmashell"),
    "sway": ("systemd-coredump gnupg sway foot swaylock xwayland wl-clipboard dbus-user-session libglib2.0-bin libnotify-bin mako-notifier" if FAMILY != "fedora" else "gnupg2 sway foot swaylock xorg-x11-server-Xwayland wl-clipboard dbus-tools pipewire pipewire-pulseaudio wireplumber glib2 libnotify", None, "sway", "sway"),
    "hyprland": ("systemd-coredump gnupg foot xwayland wl-clipboard dbus-user-session libwebkit2gtk-4.1-0 gir1.2-gtk-3.0 gir1.2-atk-1.0 libglib2.0-bin libnotify-bin mako-notifier && apt-get install -yq --no-install-recommends -t trixie-backports hyprland hyprlock", None, "Hyprland", "Hyprland"),
}
if DE != "gnome": DESK[FAMILY] = (f"apt-get install -yq {'linux-generic snapd' if FAMILY == 'ubuntu' else 'firefox-esr sudo'} {AUDIO} {OTHER[DE][0]}" if FAMILY != "fedora"
    else f"dnf -yq install --allowerasing {OTHER[DE][0]} kernel-modules kernel-modules-extra firefox python3-gobject at-spi2-core acl pulseaudio-utils wget dbus-daemon")
def desktop():
    global q
    pre = "export DEBIAN_FRONTEND=noninteractive; for i in 1 2 3; do apt-get update -q >/dev/null && break; sleep 5; done; " if FAMILY != "fedora" else ""
    script = "exec > /root/desk.log 2>&1; export NEEDRESTART_SUSPEND=1\n" + pre + DESK[FAMILY] + " </dev/null; echo $? > /root/desk.rc\n"
    for attempt in (1, 2):
        sh(f"cat > /root/desk.sh; rm -f /root/desk.rc; systemd-run -q --unit=lab-desk{attempt} bash /root/desk.sh", stdin=script); t = time.monotonic(); rc = 1
        while time.monotonic() - t < 1800:
            time.sleep(20); r, out = sh("echo RC=$(cat /root/desk.rc 2>/dev/null); tail -c 160 /root/desk.log | tail -1", timeout=20)
            if r == 0 and (m := re.match(r"RC=(\d+)", out)): rc = int(m[1]); break
            if int(time.monotonic() - t) % 120 < 20: log("installing:", out[-160:])
        if not rc: break
        sh("tail -12 /root/desk.log", quiet=False); log("the desktop's packages failed to install; one more try"); time.sleep(60)
    if FAMILY == "fedora" and DE == "kde": sh("dnf -yq remove plasma-setup plasma-welcome 2>&1 | tail -2", timeout=200, quiet=False)
    fresh = lambda: subprocess.run([x if not x.startswith("ControlPath") else "ControlPath=none" for x in SSH] + ["tester@127.0.0.1", "true"], capture_output=True, timeout=60).returncode == 0
    time.sleep(10)
    if not (fresh() or fresh()):   # Ubuntu 24.04's desktop packages can take the network down until a restart; an open connection hides it
        subprocess.run(SSH + ["-O", "exit", "root@127.0.0.1"], capture_output=True)
        log("no answer after the install, so it restarts"); q = q or QMP(); time.sleep(20); q.q("system_reset"); time.sleep(10); up()
    if rc: sh("tail -30 /root/desk.log; ps axf | tail -40; snap changes 2>/dev/null; snap tasks --last=install 2>/dev/null", quiet=False); fatal("the desktop didn't install")
    log("desktop installed")
    if FAMILY == "ubuntu" and DE != "gnome": sh("snap install firefox 2>&1 | tail -1", timeout=400, quiet=False)
    if DE == "gnome":
        conf = {"ubuntu": "/etc/gdm3/custom.conf", "debian": "/etc/gdm3/daemon.conf", "fedora": "/etc/gdm/custom.conf"}[FAMILY]
        sh(f"printf '[daemon]\\nAutomaticLoginEnable=True\\nAutomaticLogin=tester\\nWaylandEnable={'false' if SESSION == 'x11' else 'true'}\\n' > {conf}")
    elif OTHER[DE][1]:
        dm, session = OTHER[DE][1:3]
        sh(f"""ls /usr/share/xsessions /usr/share/wayland-sessions; mkdir -p /etc/lightdm/lightdm.conf.d /etc/sddm.conf.d; groupadd -rf autologin; groupadd -rf nopasswdlogin; usermod -aG autologin,nopasswdlogin tester
printf '[Seat:*]\\nautologin-user=tester\\nautologin-session={session}\\nuser-session={session}\\n' > /etc/lightdm/lightdm.conf.d/50-lab.conf
printf '[Autologin]\\nUser=tester\\nSession={session}\\n' > /etc/sddm.conf.d/50-lab.conf
command -v {dm} > /etc/X11/default-display-manager; systemctl disable gdm3 gdm lightdm sddm plasmalogin 2>/dev/null; systemctl enable --force {dm}""", quiet=False)
        q_ = "kwriteconfig6" if FAMILY == "fedora" or D == "ubuntu2604" else "kwriteconfig5"
        if DE == "kde": sh(f"{q_} --file kscreenlockerrc --group Daemon --key Autolock false; {q_} --file kwalletrc --group Wallet --key Enabled false; mkdir -p ~/.config/environment.d; echo QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 > ~/.config/environment.d/a11y.conf", "tester")
    else:
        exe = OTHER[DE][2]
        up_ = "dbus-update-activation-environment --systemd WAYLAND_DISPLAY DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE SWAYSOCK HYPRLAND_INSTANCE_SIGNATURE"
        conf = (f"exec {up_}\ninclude /etc/sway/config\n" + ("exec mako\n" if FAMILY != "fedora" else "") + f"bindsym F8 exec voco --toggle\nbindsym Shift+F8 exec voco --toggle\nexec {'VOCO_PERFORMANCE_LOG=1 voco' if LAB.get('direct') else '~/start-voco'}\n" if DE == "sway"
            else f"exec-once = {up_}\nmonitor = ,1280x800,0x0,1\nmisc {{\n disable_hyprland_logo = true\n}}\nbind = , F8, exec, voco --toggle\nbind = SHIFT, F8, exec, voco --toggle\nexec-once = mako\nexec-once = ~/start-voco\n")
        path = "/home/tester/.config/sway/config" if DE == "sway" else "/home/tester/.config/hypr/hyprland.conf"
        sh(f"""mkdir -p {os.path.dirname(path)} /etc/systemd/system/getty@tty1.service.d; cat > {path}
printf '[Service]\\nExecStart=\\nExecStart=-/sbin/agetty --autologin tester --noclear %%I linux\\n' > /etc/systemd/system/getty@tty1.service.d/a.conf
echo '[ "$(tty)" = /dev/tty1 ] && export XDG_CURRENT_DESKTOP={DE} WLR_RENDERER_ALLOW_SOFTWARE=1 && exec {exe} > ~/session.log 2>&1' > /home/tester/.bash_profile
printf '#!/bin/bash\nVOCO_PERFORMANCE_LOG=1 RUST_LOG=info voco >> ~/voco.log 2>&1\necho "$(date +%%T.%%N) voco ended with $?" >> ~/voco.log\n' > /home/tester/start-voco; chmod +x /home/tester/start-voco
chown -R tester: /home/tester; systemctl disable gdm3 lightdm sddm 2>/dev/null; true""".replace("cat >", f"printf {shlex.quote(conf)} >"))
    sh(f"""systemctl set-default {'graphical' if DE == 'gnome' or OTHER[DE][1] else 'multi-user'}.target; touch /etc/cloud/cloud-init.disabled
systemctl disable --now unattended-upgrades apt-daily.timer apt-daily-upgrade.timer packagekit dnf-makecache.timer 2>/dev/null
rm -f /etc/xdg/autostart/{{update-notifier,org.gnome.Software,gnome-initial-setup-first-login,gnome-initial-setup-copy-worker,ubuntu-advantage-notification,org.gnome.DejaDup.Monitor}}*.desktop
true""", timeout=200)
    sh("""mkdir -p ~/.config; echo yes > ~/.config/gnome-initial-setup-done
g() { dbus-run-session gsettings set "$@"; }
g org.gnome.desktop.session idle-delay 0; g org.gnome.shell welcome-dialog-last-shown-version 99.0; g org.cinnamon.desktop.session idle-delay 0; g org.cinnamon.desktop.interface toolkit-accessibility true; g org.mate.screensaver idle-activation-enabled false; g org.mate.interface accessibility true
g org.gnome.desktop.interface toolkit-accessibility true; g org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type nothing""", "tester", quiet=False)
    subprocess.run(["scp", "-q", "-r", *[x if x != "-p" else "-P" for x in SSH[1:]], f"{REPO}/lab/guest", f"{REPO}/scripts/report-performance.py", "tester@127.0.0.1:"], check=True)
    restart()


UP = "gnome-shell" if DE == "gnome" else OTHER[DE][3]
RETRIED = [0]
def screen_words():
    """What a person could read on the screen now."""
    q.q("screendump", filename=f"{W}/words.png", format="png"); subprocess.run(["convert", f"{W}/words.png", "-colorspace", "Gray", "-resize", "200%", f"{W}/words2.png"])
    return subprocess.run(["tesseract", f"{W}/words2.png", "-", "--psm", "11"], capture_output=True, text=True).stdout
def text_console():
    """Whether the screen shows the machine's boot messages or a dead display instead of the desktop."""
    t = screen_words(); return t.count("systemd") >= 4 or "output is not active" in t
def restart():
    global q
    if sh("systemctl reboot")[0] == 124: q = q or QMP(); q.q("system_reset")
    for u in ("root", "tester"): subprocess.run(SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    time.sleep(8); up()
    ok = wait("the desktop", lambda: me(f"pgrep -x {UP}")[0] == 0 and me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0, 150, 2)
    q = q or QMP(); time.sleep(12)   # QEMU answers one connection at a time, and it outlives a restart

    if not ok: q.shot("no-desktop"); sh("journalctl -b -p warning --no-pager | tail -40", quiet=False); fatal("no desktop session")
    seat = sh("s=$(loginctl list-sessions --no-legend | awk '/seat0/ && /tester/ {print $1; exit}'); loginctl show-session $s -p VTNr --value; cat /sys/class/tty/tty0/active")[1].split()
    if len(seat) == 2 and seat[0].isdigit() and seat[0] != "0" and seat[1] != "tty" + seat[0]:
        log(f"the session is on console {seat[0]} and the screen shows {seat[1]}; switching to it"); sh(f"chvt {seat[0]}"); time.sleep(6)
    if text_console():
        log("the screen still shows a text console; one more restart"); q.shot("text-console")
        if RETRIED[0] < 2: RETRIED[0] += 1; return restart()
    DE == "gnome" and q.chord("esc"); time.sleep(1)   # leave GNOME's start-up overview
    me("echo $XDG_SESSION_TYPE $WAYLAND_DISPLAY $DISPLAY; gnome-shell --version 2>/dev/null; cinnamon --version 2>/dev/null; plasmashell --version 2>/dev/null; sway --version 2>/dev/null; LC_ALL=C pactl info | grep -E 'Server Name|Default Source'; LC_ALL=C pactl list short sources", quiet=False)


# ── Targets: real apps that show what arrived ───────────────────────────
TERMS = "for t in ptyxis kgx gnome-terminal xfce4-terminal mate-terminal konsole foot; do command -v $t && break; done"
def open_terminal():
    if me("systemctl --user is-active -q lab-term")[0] == 0: close_terminal() # One that still runs would write to the file removed here.
    me("rm -f /tmp/lab-term.jsonl"); t = me(TERMS)[1].split("/")[-1]
    run = {"ptyxis": "ptyxis --new-window -- python3 /home/tester/guest/term.py", "kgx": "kgx -e python3 /home/tester/guest/term.py", "gnome-terminal": "gnome-terminal --wait -- python3 /home/tester/guest/term.py",
        "xfce4-terminal": "xfce4-terminal --disable-server -x python3 /home/tester/guest/term.py", "mate-terminal": "mate-terminal --disable-factory -x python3 /home/tester/guest/term.py",
        "konsole": "konsole -e python3 /home/tester/guest/term.py", "foot": "foot python3 /home/tester/guest/term.py"}.get(t)
    if not run: return check("a terminal to test in", False, t)
    app(run, "lab-term"); wait("terminal", lambda: me("pgrep -f 'guest/term[.]py'")[0] == 0, 30); time.sleep(3); q.click(640, 420); time.sleep(.6)
    # Does a key of the person's own reach it? If not, nothing VOCO types can either.
    for n in range(3):
        q.chord("k"); time.sleep(.7)
        if terminal_text(): break
        log("a key pressed on the keyboard didn't reach the terminal"); n == 1 and q.shot("no-key"); q.click(640, 420); time.sleep(1.5)
    else: check("the terminal takes the keyboard's own keys", None, sh("cat /sys/class/tty/tty0/active; loginctl list-sessions --no-legend; grep -A4 'VOCO virtual' /proc/bus/input/devices")[1])
    me(": > /tmp/lab-term.jsonl"); return t
def close_terminal(): me("pkill -f 'guest/term[.]py'; systemctl --user stop lab-term 2>/dev/null; true"); time.sleep(1)
def terminal_text(): return "".join(json.loads(l)["b"] for l in me("cat /tmp/lab-term.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{"))
def open_editor():
    if me("command -v gnome-text-editor")[0]: return None
    app("gnome-text-editor --ignore-session --new-window", "lab-edit"); time.sleep(6); q.click(640, 420); time.sleep(.6); return "GNOME Text Editor"
def close_editor(): me("systemctl --user stop lab-edit; pkill -f 'gnome-text-edito[r]'; rm -rf ~/.local/share/org.gnome.TextEditor; true"); time.sleep(1)
def editor_text(): return me("python3 ~/guest/ax.py text gnome-text-editor", 30)[1]
def open_browser():
    me("rm -f /tmp/lab-web.*; mkdir -p ~/ffprof; printf '%s\\n' 'user_pref(\"browser.aboutwelcome.enabled\", false);' 'user_pref(\"browser.shell.checkDefaultBrowser\", false);' 'user_pref(\"datareporting.policy.dataSubmissionEnabled\", false);' 'user_pref(\"termsofuse.bypassNotification\", true);' 'user_pref(\"browser.startup.homepage_override.mstone\", \"ignore\");' > ~/ffprof/user.js")
    app("python3 /home/tester/guest/web.py", "lab-web"); time.sleep(1)
    ff = me("command -v firefox || command -v firefox-esr")[1]
    if not ff: return None
    app(f"{ff} --no-remote --profile /home/tester/ffprof http://127.0.0.1:8765/", "lab-ff")
    if not wait("firefox", lambda: me("test -s /tmp/lab-web.loaded")[0] == 0, 90, 2): q.shot("firefox"); return None
    time.sleep(4); q.click(640, 420); time.sleep(.6); return "Firefox"
def close_browser(): me("systemctl --user stop lab-ff lab-web; pkill -f 'ffpro[f]'; true"); time.sleep(1)
def browser_text():
    l = [x for x in me("tail -1 /tmp/lab-web.jsonl 2>/dev/null")[1].splitlines() if x.startswith("{")]
    return json.loads(l[-1])["v"] if l else ""
TARGETS = {"terminal": (open_terminal, terminal_text, close_terminal), "editor": (open_editor, editor_text, close_editor), "browser": (open_browser, browser_text, close_browser)}


# ── Dictation ───────────────────────────────────────────────────────────
def words(s): return re.sub(r"[^A-Z' ]", " ", s.upper().replace("’", "'").replace("-", " ")).split()
def wer(ref, got):
    r, h = words(ref), words(got); d = list(range(len(h) + 1))
    for i, a in enumerate(r, 1):
        p, d[0] = d[0], i
        for j, b in enumerate(h, 1): p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (a != b))
    return d[-1] / max(1, len(r))


def settle(read, before, seconds=20, quiet=1.5):
    last, since, t = read(), time.monotonic(), time.monotonic()
    while time.monotonic() - t < seconds:
        now = read()
        if now != last: last, since = now, time.monotonic()
        elif time.monotonic() - since > quiet and (now != before or time.monotonic() - t > 6): break
        time.sleep(.15)
    return last


# ssh's own complaints about its shared connection, after a sleep, are no recording.
def recording(): return any("\t" in l for l in me("LC_ALL=C pactl list short source-outputs")[1].splitlines())
def toggle_key(): q.chord("meta_l+x")
KEY = toggle_key
def dictate(read, ids, toggle=None, lead=.8, tail=.7):
    """One dictation. Returns what arrived and the reference."""
    toggle = toggle or KEY
    before = read(); toggle(); time.sleep(lead); live = recording()
    for i in ids: play(REPO / "tests/fixtures/speech" / CLIPS[i]["file"]).wait(); time.sleep(.25)
    time.sleep(tail); toggle(); after = settle(read, before)
    got = after[len(before):] if after.startswith(before) else after
    return got, " ".join(CLIPS[i]["reference"] for i in ids), live


SHORT, LONGER = ["84-121123-0000"], ["1462-170138-0000"]
def suite(label, targets, toggle=None, clips=(SHORT, LONGER, ["1919-142785-0000"])):
    for t in targets:
        opener, read, close = TARGETS[t]; name = opener()
        if not name: check(f"{label}: {t}", None, "the app didn't open, so nothing was tried"); close(); continue
        for n, ids in enumerate(clips):
            got, ref, live = dictate(read, ids, toggle); e = wer(ref, got)
            check(f"{label}: {name} #{n + 1}", e <= .34 and "[2~" not in got, f"live={live} wer={e:.2f} got={got!r}")
            if e > .34: q.shot(f"{label}-{t}-{n + 1}".replace(" ", "-").replace(":", ""))
        close()


# ── The person's journey ────────────────────────────────────────────────
def voco_pid(): return me("pgrep -x voco | head -1")[1].strip()
def quit_voco(): me("pkill -x voco"); wait("VOCO to quit", lambda: not voco_pid(), 15)
N = [0]
def launch(entry=None, seconds=20):
    """As a click on VOCO's launcher: its window opens. gio exits at once; without KillMode=process systemd would then end VOCO with it."""
    N[0] += 1; out = me(f"systemd-run --user --collect -q --unit=lab-voco-{N[0]} -p KillMode=process -- gio launch {entry or ENTRY}")[1]
    if not wait("VOCO", voco_pid, seconds): log("launch", out); me("journalctl --user -b --no-pager | grep -i voco | tail -20", quiet=False)
def worker_ready(): return me("pgrep -f 'stream_worker[.]py'")[0] == 0
def names(): return me("python3 ~/guest/ax.py names voco", 30)[1]
def press(name, seconds=20):
    if LAB.get("package") == "snap": return click_words(name, seconds)
    rc, out = me(f"python3 ~/guest/ax.py press voco {shlex.quote(name)} {seconds}", seconds + 20); log("press", name, "->", out)
    return rc == 0 or click_words(name)
PLACES = {}
def click_words(name, seconds=25, find=False):
    """Finds a button by its words on the screen, where its program shows AT-SPI nothing, as VOCO's snap does."""
    end, want, said = time.monotonic() + seconds, name.lower().split(), ""
    while time.monotonic() < end:
        q.q("screendump", filename=f"{W}/ocr.png", format="png")
        for scale in (100, 150, 200, 300):
            subprocess.run(["convert", f"{W}/ocr.png", "-colorspace", "Gray", "-resize", f"{scale}%", f"{W}/ocr3.png"])
            rows = [r.split("\t") for r in subprocess.run(["tesseract", f"{W}/ocr3.png", "-", "--psm", "11", "tsv"], capture_output=True, text=True).stdout.splitlines()[1:]]
            rows = [r for r in rows if len(r) > 11 and r[11].strip()]; said = " ".join(r[11] for r in rows)
            for i in reversed(range(len(rows))):
                if [r[11].strip().lower() for r in rows[i:i + len(want)]] == want:
                    l, t, w, h = map(int, rows[i][6:10]); x, y = (l + w // 2) * 100 // scale, (t + h // 2) * 100 // scale
                    if find: return x, y
                    PLACES[name] = (x, y); q.click(x, y); log("clicked", name, "at", x, y, "scale", scale); return True
            # A picture beside a button's words can hide one of them from the reader: its first word alone, when only one is there.
            first = [r for r in rows if r[11].strip().lower() == want[0]]
            if len(want) > 1 and len(first) == 1 and time.monotonic() > end - seconds / 2:
                l, t, w, h = map(int, first[0][6:10]); x, y = (l + w // 2) * 100 // scale, (t + h // 2) * 100 // scale
                if find: return x, y
                q.click(x, y); log("clicked", name, "by its first word at", x, y, "scale", scale); return True
        time.sleep(1)
    log("not on the screen:", name, "|", said[:600]); return False




def setup(started=True):
    if started: launch()
    time.sleep(6); q.shot("setup-1"); log("setup shows\n" + names())
    asks = LAB.get("package") == "snap" and SESSION == "wayland"
    def allow_typing():
        # GNOME's own dialog, by eye: the switch at the right end of its row, then Share across from Cancel.
        time.sleep(3); title, cancel, row = (click_words(w, 12, find=True) for w in ("Remote Desktop", "Cancel", "Allow Remote Interaction")); log("dialog", title, cancel, row)
        if title and cancel and row:
            d = title[0] - cancel[0]; q.click(title[0] + d * 86 // 100, row[1]); time.sleep(1); q.shot("portal"); q.click(cancel[0] + 574, title[1]); time.sleep(4)  # Share, in a dialog of one width
        q.shot("portal-after")
    ok = press("Continue", 40)
    if asks and ok and press("Allow typing", 20): allow_typing()
    ok = ok and press("Start test", 40)
    if ok:
        time.sleep(1.2); play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]).wait(); time.sleep(.5)
        ok = press("Finish test")
        if not ok and "Start test" in PLACES: q.click(*PLACES["Start test"]); ok = True; log("clicked where Start test was: the same button") # Its dark words are the ones the reader misses.
        time.sleep(3); log("after the voice test\n" + names()); q.shot("setup-2")
        ok = ok and press("Continue", 30) and press("Skip for now", 30); time.sleep(1.5); log("last screen\n" + names()); q.shot("setup-3")
        if asks and ok and press("Allow typing", 5): allow_typing(); q.shot("setup-4")
        ok = ok and (press("Done", 15) or press("Check desktop setup", 5) and press("Done", 10))
    time.sleep(2)
    folder = "~/snap/voco/current/.config/voco" if LAB.get("package") == "snap" else "~/.config/voco"
    check("setup, from first launch to Done", ok, me(f"cat {folder}/config.json")[1][:600])
    if not ok:
        q.shot("setup-stuck"); log(names()); me(f"""mkdir -p {folder}; pkill -x voco; sleep 2; echo '{{"onboardingCompleted":true,"englishSpelling":"british"}}' > {folder}/config.json""", quiet=False)
        launch(seconds=40); time.sleep(8)


def usage(seconds=20):
    rc, out = me(f"""python3 - <<'P'
import os, time
def look():
    r = {{}}
    for p in filter(str.isdigit, os.listdir('/proc')):
        try:
            c = open(f'/proc/{{p}}/cmdline').read().replace(chr(0), ' '); e = open(f'/proc/{{p}}/comm').read().strip()
            if e == 'voco' or 'stream_worker' in c or (e.startswith('WebKit') and 'voco' in open(f"/proc/{{open(f'/proc/{{p}}/stat').read().rsplit(')', 1)[1].split()[1]}}/comm").read()):
                s = open(f'/proc/{{p}}/stat').read().rsplit(')', 1)[1].split()
                m = dict(l.split(':') for l in open(f'/proc/{{p}}/smaps_rollup').read().splitlines()[1:])
                r[p] = ('worker' if 'stream_worker' in c else e, int(s[11]) + int(s[12]), int(m['Pss'].split()[0]) // 1024)
        except (OSError, KeyError, IndexError): pass
    return r
a = look(); time.sleep({seconds}); b = look()
print('; '.join(f"{{n}} {{(t - a[p][1]) / {seconds}:.2f}}% cpu {{m}} MB" for p, (n, t, m) in b.items() if p in a))
P""", seconds + 30); return out


def performance(label):
    rc, out = me("python3 ~/report-performance.py --json 2>&1 | head -c 30000", 30); group(f"performance {label}"); print(out[:30000]); end()


def locked(): return "yes" in me("loginctl show-session $(loginctl list-sessions --no-legend | awk '/seat0/ && /tester/ {print $1; exit}') -p LockedHint --value")[1]
def lock_test():
    if not open_terminal(): return
    play_p = None; before = terminal_text(); KEY(); time.sleep(.8); play_p = play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]); time.sleep(5)
    q.chord("meta_l+l"); ok = wait("the lock", locked, 10, .3); time.sleep(1.5); live = recording(); at_lock = terminal_text(); play_p.wait()
    check("locking stops the dictation and its microphone", bool(ok) and not live, f"locked={ok} still recording={live}")
    KEY(); time.sleep(1.5); check("the shortcut does nothing while locked", not recording(), ""); q.chord("esc"); time.sleep(1)
    for tries in range(3):
        q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret"); ok = wait("unlock", lambda: not locked(), 30, .5)
        if ok: break
    time.sleep(2)
    if not ok: q.shot("still-locked")
    # KDE says late that it is unlocked; the lab's own password then goes into the terminal.
    added = terminal_text()[len(at_lock):]
    for _ in range(tries): added = re.sub("\r?tester\r", "", added, count=1)
    check("unlock", bool(ok)); check("nothing typed after the lock", terminal_text().startswith(at_lock) and not added.strip("\r\n"), repr(added))
    q.click(640, 420); got, ref, live = dictate(terminal_text, SHORT); check("dictation works after unlocking", wer(ref, got) <= .34, repr(got)); close_terminal()


def held_key():
    if not open_terminal(): return
    before = terminal_text(); q.chord("meta_l+x", hold=1.6); time.sleep(.6); live = recording()
    play(REPO / "tests/fixtures/speech" / CLIPS[SHORT[0]]["file"]).wait(); time.sleep(.6)
    # Stop with Super let go late, as many people do.
    q.key("meta_l", True); time.sleep(.03); q.key("x", True); time.sleep(.06); q.key("x", False); time.sleep(.7); q.key("meta_l", False)
    got = settle(terminal_text, before)[len(before):]
    check("a held shortcut starts one dictation, Super let go late loses no words", live and wer(CLIPS[SHORT[0]]["reference"], got) <= .34 and "[2~" not in got, f"live={live} got={got!r}"); close_terminal()


def keys_down():
    """The keys the X server holds down, which outlive the program that pressed them."""
    return me("""python3 -c 'import ctypes as c; x=c.CDLL("libX11.so.6"); x.XOpenDisplay.restype=c.c_void_p; x.XQueryKeymap.argtypes=[c.c_void_p,c.c_char_p]; b=c.create_string_buffer(32); x.XQueryKeymap(x.XOpenDisplay(None),b); print([i for i in range(256) if b.raw[i//8]>>(i%8)&1])'""")[1].strip()


def num_lock_stops():
    """GNOME's X11 sessions swallow a shortcut whose Super goes down under VOCO's Shift while Num Lock is on."""
    if SESSION != "x11": return
    q.chord("num_lock"); time.sleep(.5); busy_stops(n=40, name="with Num Lock on, a stop is never lost while words go out"); q.chord("num_lock"); time.sleep(.5)


def killed_pastes():
    """VOCO asked to stop, or killed, at any moment of a dictation: no key of its own stays down."""
    if SESSION != "x11": return
    if not open_terminal(): return
    bad = []
    for i in range(10):
        signal = ("TERM", "KILL")[i % 2]; KEY(); time.sleep(.8); p = play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]); time.sleep(3 + i * .37)
        me(f"pkill -{signal} -x voco"); time.sleep(1.5); left = keys_down(); p.wait(); start_voco(40); time.sleep(4); after = keys_down(); q.chord("esc"); time.sleep(.5)
        if (signal == "TERM" and left != "[]") or after != "[]": bad.append((i, signal, left, after))
    check("no key stays down after VOCO is stopped or killed in a dictation", not bad, f"{10 - len(bad)} of 10; (moment, signal, keys left, keys after the next start): {bad}")
    before = terminal_text(); q.key("y", True); time.sleep(.05); q.key("y", False); time.sleep(.5); got = terminal_text()[len(before):]
    check("the keyboard types small letters after that", got == "y", repr(got)); close_terminal()


def busy_stops(toggle=None, n=14, name="a stop is never lost while words go out"):
    """Stops at every moment of the second in which the last words go out, when VOCO holds its own Shift."""
    toggle = toggle or KEY
    if not open_terminal(): return
    bad = []
    for i in range(n):
        before = terminal_text(); toggle(); time.sleep(.8); live = recording()
        play(REPO / "tests/fixtures/speech" / CLIPS[SHORT[0]]["file"]).wait(); time.sleep(.25 + i * .8 / n); toggle(); time.sleep(1.1)
        still = recording()
        if still: toggle(); time.sleep(1.5)
        got = settle(terminal_text, before)[len(before):]
        if not live or still or "x" in got.lower() or wer(CLIPS[SHORT[0]]["reference"], got) > .34: bad.append((i, live, still, got))
        time.sleep(.6)
    check(name, not bad, f"{n - len(bad)} of {n}; (moment, started, still recording, text): {bad}"); close_terminal()


def summary():
    print("\n==== SUMMARY", LAB["name"]); [print({True: "PASS", False: "FAIL", None: "NOTE"}[ok], "|", n, "|", d.replace("\n", " ⏎ ")[-420:]) for n, ok, d in RESULTS]
    print(f"==== {sum(ok is True for _, ok, _ in RESULTS)} passed, {sum(ok is False for _, ok, _ in RESULTS)} failed", flush=True)


def bind_f8():
    """What docs/install.md tells people to do on a desktop where VOCO can't take a shortcut itself: F8, and Shift+F8."""
    if DE == "cinnamon-wayland":
        me("""S=org.cinnamon.desktop.keybindings; P=/org/cinnamon/desktop/keybindings/custom-keybindings/custom0/
gsettings set $S.custom-keybinding:$P name voco; gsettings set $S.custom-keybinding:$P command 'voco --toggle'; gsettings set $S.custom-keybinding:$P binding "['F8','<Shift>F8']"; gsettings set $S custom-list "['custom0','__dummy__']" """, quiet=False)
    if DE == "kde":
        me("""mkdir -p ~/.local/share/applications; printf '[Desktop Entry]\\nType=Application\\nName=lab toggle\\nExec=voco --toggle\\nNoDisplay=true\\nX-KDE-GlobalAccel-CommandShortcut=true\\n' > ~/.local/share/applications/net.local.lab.desktop
kwriteconfig6 --file kglobalshortcutsrc --group services --group net.local.lab.desktop --key _launch $'F8\\tShift+F8'; kbuildsycoca6 2>/dev/null; tail -8 ~/.config/kglobalshortcutsrc""", quiet=False)




# ── The package ─────────────────────────────────────────────────────────
ENTRY = "/var/lib/snapd/desktop/applications/voco_voco.desktop" if SNAP else "/usr/share/applications/VOCO.desktop"
HOME = "~/snap/voco/current" if SNAP else "~"
CONFIG, STATE = f"{HOME}/.config/voco", f"{HOME}/.local/state/voco"
VERSION = os.environ.get("LAB_VERSION", "")
def copy(a, b): subprocess.run(["scp", "-q", "-r", *[x if x != "-p" else "-P" for x in SSH[1:]], str(a), b], check=True)
def package(): return next(iter(sorted((REPO / "out").glob({"deb": "*.deb", "rpm": "*.rpm", "snap": "*.snap"}[KIND]))), None)
def installed(): return sh("(dpkg-query -W -f='${Version} ${db:Status-Abbrev}' voco 2>/dev/null || rpm -q --qf '%{VERSION}' voco 2>/dev/null); echo; voco --version; ldd /usr/bin/voco | grep 'not found'")[1]


def tools():
    """What the lab itself needs in the machine: a record of crashes, and dbus-monitor to hear notifications."""
    sh("(apt-get install -yq systemd-coredump dbus-bin || dnf -yq install dbus-tools systemd) >/dev/null 2>&1; mkdir -p /etc/systemd/coredump.conf.d; printf '[Coredump]\\nProcessSizeMax=8G\\nExternalSizeMax=8G\\n' > /etc/systemd/coredump.conf.d/a.conf; command -v dbus-monitor coredumpctl", timeout=400, quiet=False)


def install():
    """The complete package this branch builds, with the system's own package manager. With "upgrade", the published
    release first, through this branch's guided installer, set up and used once, as people have it today."""
    p = package() or fatal("no package was built")
    sh("mkdir -p -m755 /var/tmp/lab"); copy(p, "root@127.0.0.1:/var/tmp/lab/"); copy(REPO / "install", "tester@127.0.0.1:voco-install")
    add = f"export DEBIAN_FRONTEND=noninteractive; apt-get install -y /var/tmp/lab/{p.name}" if FAMILY != "fedora" else f"dnf install -y /var/tmp/lab/{p.name}"
    if LAB.get("upgrade"):
        rc, out = me("cd ~ && VOCO_INSTALL_PLAIN=1 bash voco-install", 900)
        check("this branch's guided installer installs the published release", rc == 0, f"exit {rc}: {out[-1200:]}")
        time.sleep(5); q.shot("after-install"); setup(); restart(); wait("VOCO at login", voco_pid, 60); wait("worker", worker_ready, 60); time.sleep(8)
        suite("the published release", ("terminal",), clips=(SHORT,))
        rc, out = sh(f"{add} 2>&1 | tail -25", timeout=900); check("upgrade to this branch's complete package", rc == 0 and VERSION in installed(), f"exit {rc}: {out[-900:]} | {installed()}")
        rc, out = me("voco --setup-panel; echo exit $?"); log("panel after the upgrade:", out)
    else:
        rc, out = sh(f"{add} 2>&1 | tail -25", timeout=900); check("this branch's complete package installs", rc == 0 and VERSION in installed(), f"exit {rc}: {out[-900:]} | {installed()}")
        rc, out = me("voco --check-desktop-input; echo exit $?; voco --setup-panel; echo exit $?"); log("after the install:", out)
    sh("getfacl -p /dev/uinput 2>/dev/null | head -8; ls -l /dev/uinput; id tester; ls -l /usr/lib/udev/rules.d/70-voco-uinput.rules", quiet=False)
    if LAB.get("perf"): me("mkdir -p ~/.config/environment.d; echo VOCO_PERFORMANCE_LOG=1 > ~/.config/environment.d/voco-lab.conf")


def install_snap():
    """The Snap Store's VOCO for its connections, then this branch's snap over it, as a refresh brings it."""
    p = package() or fatal("no snap was built")
    rc, out = sh("snap install voco 2>&1; snap list voco; snap connections voco", timeout=600, quiet=False); check("snap install voco, from the store", rc == 0, out[-300:])
    sh("mkdir -p -m755 /var/tmp/lab"); copy(p, "root@127.0.0.1:/var/tmp/lab/")
    rc, out = sh(f"snap install --dangerous /var/tmp/lab/{p.name} 2>&1; snap list voco; snap connections voco", timeout=600, quiet=False)
    check("this branch's snap installs over it and keeps its connections", rc == 0 and VERSION in out and "audio-record" in out, out[-900:])


# ── What VOCO told the person, and whether it is still well ─────────────
def listen():
    """Records every notification the session is asked to show, however VOCO sends it."""
    app("""sh -c 'exec dbus-monitor --session "interface=org.freedesktop.Notifications,member=Notify" "interface=org.freedesktop.portal.Notification,member=AddNotification" "interface=org.gtk.Notifications,member=AddNotification" > /tmp/lab-notify.log 2>&1'""", "lab-notify")
def mark(): return int(me("stat -c %s /tmp/lab-notify.log 2>/dev/null || echo 0")[1].split()[-1] or 0)
def notices(since=0):
    out = me(f"tail -c +{since + 1} /tmp/lab-notify.log 2>/dev/null | grep -aoE 'string \"[^\"]{{4,}}\"' | cut -c9- | tr -d '\"' | grep -avE '^(VOCO|voco|urgency|desktop-entry|default|normal|com\\.sergiopesch.*|image-path|sound-.*|/.*|priority|title|body|icon|buttons)$' | awk '!seen[$0]++'")[1]
    return [l for l in out.splitlines() if l.strip()]
def said(since, *needles): return any(n.lower() in " ".join(notices(since)).lower() for n in needles)


def stats():
    return me("""p=$(pgrep -x voco | head -1); [ -n "$p" ] && echo "voco fds=$(ls /proc/$p/fd | wc -l) threads=$(ls /proc/$p/task | wc -l) rss=$(awk '/VmRSS/{print int($2/1024)}' /proc/$p/status)MB"
w=$(pgrep -f 'stream_worker[.]py' | head -1); [ -n "$w" ] && echo "worker threads=$(ls /proc/$w/task | wc -l) rss=$(awk '/VmRSS/{print int($2/1024)}' /proc/$w/status)MB"
echo "helpers: xclip=$(pgrep -c xclip) wl-copy=$(pgrep -c wl-copy) zombies=$(ps -eo stat,ppid | awk -v p="$p" '$1 ~ /^Z/ && $2 == p' | wc -l)" """)[1].replace("\n", "; ")


SEEN = {"cores": 0, "panics": 0}
def crashes(label):
    """New core dumps, kernel fault lines and Rust panics since the last look."""
    held = sh("ls /var/crash/*.crash /var/spool/abrt/*/ -d 2>/dev/null | grep -v 'lock\\|fwupd\\|_usr_share_cinnamon_applets_\\|[.]1[0-9][0-9][.]crash'")[1].split()
    if set(held) - SEEN.setdefault("records", set()):
        q.shot(f"crash-record-{label}"); new = sorted(set(held) - SEEN["records"]); SEEN["records"] |= set(held)
        detail = sh("for f in " + " ".join(map(shlex.quote, new)) + """; do echo "== $f"; if [ -d "$f" ]; then cat "$f/reason" "$f/cmdline" 2>/dev/null; head -40 "$f/core_backtrace" 2>/dev/null; else grep -aE '^(ExecutablePath|ProcCmdline|Signal|SignalName|InterpreterPath|Title|PythonArgs):' "$f"; grep -aA14 '^Traceback' "$f" | cut -c1-200; fi; done""", keep=6000)[1]
        check(f"{label}: the system's crash reporter has nothing new", False, detail)
        me("pkill -f apport-gt[k]; pkill -f update-notifie[r]; true")
    rc, out = sh("""(coredumpctl list --no-pager --no-legend COREDUMP_UID=$(id -u tester); coredumpctl list --no-pager --no-legend COREDUMP_UID=0) 2>/dev/null | wc -l; (journalctl -b --no-pager -q 2>/dev/null | grep -avE 'of user 1[0-9][0-9] dumped core'; cat ~tester/voco.log 2>/dev/null) | grep -acE "panicked at|segfault at|general protection fault|traps: .*(voco|python|WebKit)|dumped core" """)
    n = [int(x) for x in out.split()[:2]] if len(out.split()) >= 2 and all(x.isdigit() for x in out.split()[:2]) else [SEEN["cores"], SEEN["panics"]]
    if n[0] > SEEN["cores"] or n[1] > SEEN["panics"]:
        detail = sh("""coredumpctl list --no-pager 2>/dev/null | tail -4; coredumpctl info --no-pager 2>/dev/null | grep -E "Command Line|Signal:|Unit:|Package:|^ +#[0-9]+ " | head -60 | cut -c1-200; (journalctl -b --no-pager -q; cat ~tester/voco.log 2>/dev/null) | grep -aE "panicked at|segfault at|general protection fault|traps: |dumped core" | tail -8 | cut -c1-400""", timeout=120, keep=9000)[1]
        check(f"{label}: nothing crashed", False, detail); q.shot(f"crash-{label}")
    SEEN["cores"], SEEN["panics"] = n


def start_voco(seconds=30, worker=90):
    """As a login starts it: in the tray, with no window. Says whether VOCO and its speech worker came up."""
    N[0] += 1; out = me(f"systemd-run --user --collect -q --unit=lab-voco-{N[0]} -- {'/snap/bin/voco' if SNAP else '/usr/bin/voco'}")[1]
    if not wait("VOCO", voco_pid, seconds): log("start", out); me("journalctl --user -b --no-pager | grep -i voco | tail -20", quiet=False); return False
    ok = bool(wait("the speech worker", worker_ready, worker)); time.sleep(6); return ok
def stop_now(seconds=10):
    """Leaves VOCO idle: a press to stop if it is still recording. Says whether it was."""
    if not recording(): return False
    KEY(); wait("the microphone to close", lambda: not recording(), seconds, .4); time.sleep(2.5); return True
def well(label):
    """After a scenario: VOCO runs, records nothing, nothing crashed. Whatever is wrong is a failure of that scenario."""
    for t in TARGETS.values(): t[2]()
    crashes(label)
    if not voco_pid(): check(f"{label}: VOCO still runs", False, me("tail -30 ~/voco.log 2>/dev/null; journalctl --user -b --no-pager | grep -i voco | tail -30")[1][-1500:]); start_voco()
    elif not worker_ready(): wait("the speech worker", worker_ready, 60)
    if recording():
        KEY(); gone = wait("the microphone to close", lambda: not recording(), 12, .4); check(f"{label}: the microphone is closed afterwards", False, f"it was still open; a press closed it: {bool(gone)}")
        if not gone: quit_voco(); me("pkill -9 -x voco"); start_voco()
    log("after", label, "|", stats())
def good(label, ids=None, read=None, lead=.8):
    got, ref, live = dictate(read or terminal_text, ids or SHORT, lead=lead); e = wer(ref, got); ok = live and e <= .34 and "[2~" not in got
    check(label, ok, f"live={live} wer={e:.2f} got={got!r}")
    if not ok: q.shot(re.sub(r"[^a-z0-9]+", "-", label.lower())[:60])
    return ok
def joined(ids, name):
    """Several clips as one recording, and what is said in it."""
    out = W / f"{name}.wav"
    subprocess.run(["sox", *[str(REPO / "tests/fixtures/speech" / CLIPS[i]["file"]) for i in ids], str(out)], check=True)
    return out, " ".join(CLIPS[i]["reference"] for i in ids)
ALL = list(CLIPS); LONG5 = ALL[1:6]; LONG3 = ["1462-170138-0000", "1673-143396-0000", "422-122949-0000"]


def during(label, fault, ends=True, ids=LONG3, at=3.5, grace=14, mend=None):
    """One dictation with a fault made a few seconds into the speech. Reports what VOCO did about it."""
    stop_now(); wav, ref = joined(ids, "during"); before = terminal_text(); pid = voco_pid(); m = mark()
    KEY(); time.sleep(.8); live = recording(); p = play(wav); time.sleep(at); at_fault = terminal_text(); t = time.monotonic(); fault()
    closed = wait(f"{label}: the microphone to close by itself", lambda: not recording(), grace, .4) if ends else None
    took = time.monotonic() - t
    if ends and not closed: q.shot(re.sub(r"[^a-z0-9]+", "-", label.lower())[:50])
    p.wait(); time.sleep(1.5)
    if mend: mend()
    still = stop_now(); got = settle(terminal_text, before, seconds=10)[len(before):]
    r = dict(live=live, closed=bool(closed), took=round(took, 1), still=still, alive=voco_pid() == pid, typed_before=len(at_fault) - len(before), got=got, ref=ref, said=notices(m))
    log(label, "->", {k: (v if k != "got" else v[-160:]) for k, v in r.items() if k != "ref"}); return r


# ── Scenarios: VOCO at its limits ───────────────────────────────────────
def hammer():
    """Presses faster than anyone means them, a storm of the command, and presses while VOCO is still starting."""
    if not open_terminal(): return
    pid = voco_pid(); before = terminal_text(); wav, _ = joined(LONG5, "hammer"); p = play(wav)
    gaps = [.05, .12, .25, .4, .8, .02, .3, .6, .15, 1.2]
    for i in range(30): KEY(); time.sleep(gaps[i % len(gaps)])
    p.wait(); time.sleep(4); left_on = stop_now(); text = settle(terminal_text, before, seconds=8)[len(before):]
    stray = re.findall(r"(?<![A-Za-z'])[xX](?![A-Za-z'])|\[2~", text)
    check("hammer: 30 presses in a row leave VOCO running and type no stray key", voco_pid() == pid and not stray, f"same process={voco_pid() == pid} stray={stray} typed={text[-240:]!r}")
    check("hammer: recording after an even number of presses", None, f"still recording={left_on}")
    good("hammer: a dictation works after the presses")
    took = {}
    for d in (.3, .7, 1.2, 2.0):
        KEY(); time.sleep(.8); play(REPO / "tests/fixtures/speech" / CLIPS[SHORT[0]]["file"]).wait(); time.sleep(.6); KEY(); time.sleep(d); KEY(); time.sleep(1.6); took[d] = recording(); stop_now()
    check("hammer: a press this many seconds after Stop starts the next dictation", None, str(took))
    me("for i in $(seq 60); do voco --toggle & done; wait", 90); time.sleep(4); left_on = stop_now()
    check("hammer: 60 voco --toggle at once leave VOCO running", voco_pid() == pid, f"still recording afterwards={left_on}")
    good("hammer: a dictation works after the storm")
    for n in (2, 5):   # twice quickly, as a double press, then five times
        before = terminal_text()
        for _ in range(n): KEY(); time.sleep(.09)
        time.sleep(3); on = recording(); stop_now(); log(f"{n} quick presses: recording={on}")
    good("hammer: a dictation works after double presses")
    close_terminal(); quit_voco(); N[0] += 1
    me(f"systemd-run --user --collect -q --unit=lab-voco-{N[0]} -- {'/snap/bin/voco' if SNAP else '/usr/bin/voco'}")
    for _ in range(8): KEY(); time.sleep(.6)
    ok = wait("VOCO", voco_pid, 30) and wait("the speech worker", worker_ready, 90); time.sleep(8); left_on = stop_now()
    check("hammer: presses while VOCO starts leave it running", bool(ok) and bool(voco_pid()), f"recording after the launch={left_on}")
    open_terminal(); good("hammer: a dictation works after presses during the launch")


def marathon():
    """One dictation far longer than the usual, then words around a long silence and around noise."""
    if not open_terminal(): return
    rounds = LAB.get("rounds", 3); wav, ref = joined(ALL * rounds, "marathon"); seconds = 71 * rounds
    limit = 600; over = seconds > limit + 60; m0 = mark()
    before = terminal_text(); s0 = stats(); KEY(); time.sleep(.8); live0 = recording(); p = play(wav); t0 = time.monotonic(); trace = []
    while p.poll() is None:
        time.sleep(30); trace.append((int(time.monotonic() - t0), len(terminal_text()) - len(before), recording()))
        if len(trace) % 4 == 0: log("marathon", trace[-1], stats())
    time.sleep(.7); live1 = recording()
    if not over: KEY()
    after = settle(terminal_text, before, seconds=45); got = after[len(before):]
    if over: # Ten minutes is VOCO's documented limit: what was said in them must be there, and VOCO must say that it stopped.
        n = len(words(got)); e = wer(" ".join(words(ref)[:n]), got); told = notices(m0)
        check(f"marathon: a dictation past the ten-minute limit holds the ten minutes", live0 and not live1 and n > 1000 and e <= .1 and "[2~" not in got, f"wer={e:.3f} words={n} recording at the end={live1} (seconds, characters, recording)={trace[-12:]} | before: {s0} | after: {stats()}")
        check("marathon: VOCO says that the dictation ended at its limit", any("minutes" in x for x in told), str(told))
        good("marathon: the next dictation after the limit") or good("marathon: the second dictation after the limit")
    else:
        e = wer(ref, got); check(f"marathon: one dictation of {seconds} s", live0 and live1 and e <= .1 and "[2~" not in got, f"wer={e:.3f} live at the start={live0} at the end={live1} words={len(words(got))} of {len(words(ref))} (seconds, characters, recording)={trace} | before: {s0} | after: {stats()}")
    if e > .1: log("marathon tail:", repr(got[-600:]))
    ref2 = CLIPS[SHORT[0]]["reference"] + " " + CLIPS[LONGER[0]]["reference"]
    for label, quiet in (("90 s of silence", None), ("60 s of room noise", "noise")):
        if quiet: subprocess.run(["sox", "-n", "-r", "16000", "-c", "1", str(W / "noise.wav"), "synth", "60", "pinknoise", "vol", "0.015"], check=True)
        before = terminal_text(); m = mark(); KEY(); time.sleep(.8); play(REPO / "tests/fixtures/speech" / CLIPS[SHORT[0]]["file"]).wait()
        play(W / "noise.wav").wait() if quiet else time.sleep(90)
        mid = settle(terminal_text, before, seconds=4)[len(before):]; live = recording(); play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]).wait(); time.sleep(.7); KEY()
        got = settle(terminal_text, before)[len(before):]; e = wer(ref2, got)
        check(f"marathon: words, {label}, then words", (live and e <= .2) if not quiet else None, f"still recording after it={live} wer={e:.2f} typed by then={mid!r} all={got!r} said={notices(m)}")


def chaos():
    """The parts of VOCO fail under it while it dictates."""
    if not open_terminal(): return
    ready = lambda: (wait("the speech worker", worker_ready, 60), time.sleep(5))
    r = during("chaos: the speech worker is killed", lambda: me("pkill -9 -f 'stream_worker[.]py'"))
    check("chaos: a killed speech worker ends the dictation, and VOCO says so", r["alive"] and r["closed"] and bool(r["said"]), str({k: r[k] for k in ("closed", "took", "still", "alive", "said")}))
    good("chaos: a press right after the worker died", lead=.8) or good("chaos: the second dictation after the worker died")
    r = during("chaos: the speech worker hangs", lambda: me("pkill -STOP -f 'stream_worker[.]py'"), mend=lambda: me("pkill -CONT -f 'stream_worker[.]py'"), grace=20)
    check("chaos: a hung speech worker ends the dictation, and VOCO says so", r["alive"] and r["closed"] and bool(r["said"]), str({k: r[k] for k in ("closed", "took", "still", "alive", "said")}))
    ready(); good("chaos: a dictation works after the worker hung") or good("chaos: the second dictation after the worker hung")
    kill_web = """v=$(pgrep -x voco | head -1); for p in $(pgrep WebKitWebProces); do a=$p; while [ "${a:-1}" -gt 1 ]; do [ "$a" = "$v" ] && kill -9 $p && echo killed $p; a=$(ps -o ppid= -p $a | tr -d ' '); done; done"""
    r = during("chaos: VOCO's window process is killed", lambda: log(me(kill_web)[1]), grace=20)
    check("chaos: a killed window process ends the dictation, and VOCO says so", r["alive"] and r["closed"] and bool(r["said"]), str({k: r[k] for k in ("closed", "took", "still", "alive", "said")}))
    time.sleep(6); good("chaos: a dictation works after the window process died") or good("chaos: the second dictation after the window process died")
    r = during("chaos: VOCO itself stands still for 6 s", lambda: me("p=$(pgrep -x voco | head -1); kill -STOP $p; sleep 6; kill -CONT $p"), ends=False)
    e = wer(r["ref"], r["got"]); check("chaos: VOCO stopped for 6 s either keeps every word or ends the dictation and says so", r["alive"] and not r["still"] and (e <= .2 or bool(r["said"])), f"wer={e:.2f} " + str({k: r[k] for k in ("still", "alive", "said")}))
    good("chaos: a dictation works after VOCO stood still")
    r = during("chaos: VOCO is killed", lambda: me("pkill -9 -x voco"), ends=True, grace=8)
    left = me("sleep 2; pgrep -fa 'stream_worker[.]py' | head -3; grep -l 'VOCO virtual keyboard' /sys/class/input/*/name 2>/dev/null | head -2")[1]
    check("chaos: a killed VOCO leaves no open microphone, worker or keyboard behind", r["closed"] and not left, f"closed={r['closed']} left={left!r}")
    b = terminal_text(); q.chord("a"); time.sleep(.5); typed = terminal_text()[len(b):]; check("chaos: no key is left held after VOCO was killed", typed == "a", repr(typed))
    helpers = me("""for p in $(pgrep -x xclip; pgrep -x wl-copy); do echo "$(cat /proc/$p/comm) blocks $(grep SigBlk /proc/$p/status | cut -f2)"; done""")[1].replace("\n", "; ")
    check("chaos: clipboard helpers the killed VOCO left, and the signals they block", None, helpers)
    close_terminal(); ok = start_voco(); launch(); time.sleep(4); q.shot("after-kill"); log("VOCO after it was killed shows\n" + names()[:1500])
    extra = me("dconf dump /org/gnome/settings-daemon/plugins/media-keys/ 2>/dev/null | grep -i shift")[1] if DE == "gnome" else ""
    check("chaos: VOCO starts again after it was killed", bool(ok) and "voco-shift" not in extra, f"started={ok} {extra}")
    q.chord("esc"); time.sleep(1); open_terminal(); good("chaos: a dictation works after VOCO was killed and started again") or good("chaos: the second dictation after VOCO was killed")


def audio():
    """The sound system changes under VOCO."""
    if not open_terminal(): return
    sound = lambda: wait("the sound server", lambda: "Default Source" in me("LC_ALL=C pactl info 2>&1")[1] and me("LC_ALL=C pactl list short sources | grep -v monitor | grep -c .")[1].strip() not in ("", "0"), 40, 1)
    renew = "systemctl --user restart pipewire pipewire-pulse wireplumber 2>&1 || (pulseaudio -k; sleep 1; pulseaudio --start)"
    log(me(renew)[1]); sound(); time.sleep(4); good("audio: a dictation works after the sound server restarted at rest") or good("audio: the second dictation after the sound server restarted")
    r = during("audio: the sound server restarts", lambda: me(renew), grace=20, mend=lambda: (sound(), time.sleep(4)))
    check("audio: a sound server restart ends the dictation, and VOCO says so", r["alive"] and r["closed"] and bool(r["said"]), str({k: r[k] for k in ("closed", "took", "still", "alive", "said")}))
    good("audio: a dictation works after that restart") or good("audio: the second dictation after that restart")
    was = me("LC_ALL=C pactl get-default-source")[1].strip(); me("LC_ALL=C pactl load-module module-null-sink sink_name=labfake >/dev/null")
    r = during("audio: the default microphone changes", lambda: me("LC_ALL=C pactl set-default-source labfake.monitor"), ends=False)
    e = wer(r["ref"], r["got"]); check("audio: a dictation keeps its microphone when the default changes", r["alive"] and e <= .2, f"wer={e:.2f} said={r['said']}")
    me(f"LC_ALL=C pactl set-default-source {shlex.quote(was)}; LC_ALL=C pactl unload-module module-null-sink"); time.sleep(2); good("audio: a dictation works with the default microphone back")
    card = sh("ls /sys/bus/pci/drivers/snd_hda_intel/ | grep -m1 0000")[1].strip()
    if card:
        r = during("audio: the microphone is unplugged", lambda: sh(f"echo -n {card} > /sys/bus/pci/drivers/snd_hda_intel/unbind"), grace=20,
            mend=lambda: (log("sources without the card:", me("LC_ALL=C pactl list short sources")[1]), sh(f"echo -n {card} > /sys/bus/pci/drivers/snd_hda_intel/bind"), sound(), time.sleep(5)))
        check("audio: an unplugged microphone ends the dictation, and VOCO says so", r["alive"] and r["closed"] and bool(r["said"]), str({k: r[k] for k in ("closed", "took", "still", "alive", "said")}))
        log("sources with the card back:", me("LC_ALL=C pactl list short sources; LC_ALL=C pactl get-default-source")[1])
        good("audio: a dictation works with the microphone plugged in again") or good("audio: the second dictation with the microphone back")
    me("LC_ALL=C pactl set-source-mute @DEFAULT_SOURCE@ 1"); before = terminal_text(); m = mark(); KEY(); time.sleep(.8); live = recording(); play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]).wait(); time.sleep(2)
    still = recording(); stop_now(); got = settle(terminal_text, before, seconds=6)[len(before):]; me("LC_ALL=C pactl set-source-mute @DEFAULT_SOURCE@ 0")
    check("audio: a muted microphone", None, f"started={live} still recording after 15 s={still} typed={got!r} said={notices(m)}")
    time.sleep(1); good("audio: a dictation works after the microphone was unmuted")


def away():
    """The session leaves the screen: a text console, and where the desktop tells logind, its lock."""
    if not open_terminal(): return
    vt = sh("fgconsole")[1].strip()
    if vt.isdigit():
        r = during("away: a switch to a text console", lambda: sh("chvt 5"), grace=8)
        me("voco --toggle"); time.sleep(2.5); opened = recording(); sh(f"chvt {vt}"); time.sleep(4); extra = terminal_text()
        check("away: a switch to a text console stops the dictation, and VOCO says so", r["alive"] and r["closed"] and bool(r["said"]), str({k: r[k] for k in ("closed", "took", "alive", "said")}))
        check("away: nothing starts while the session is not on the screen", not opened, f"recording={opened}")
        stop_now(); q.click(640, 420); time.sleep(.6); good("away: a dictation works back in the session")
    close_terminal()
    if DE == "gnome" or (DE == "kde" and SESSION == "wayland"): lock_test()


def load():
    """Other programs take the processor."""
    if not open_terminal(): return
    hog = lambda units: [me(f"systemd-run --user -q --collect --unit=lab-hog{u} bash -c 'for i in $(seq {CPUS}); do (while :; do :; done) & done; wait'") for u in range(units)]
    calm_ = lambda: me("systemctl --user stop 'lab-hog*' 2>/dev/null; true")
    for label, units in (("as many busy programs as processors", 1), ("four times as many busy programs as processors", 4)):
        hog(units); time.sleep(2); wav, ref = joined(LONG3, "load"); before = terminal_text(); m = mark(); pid = voco_pid()
        KEY(); time.sleep(1.2); live = recording(); play(wav).wait(); time.sleep(1); open_ = recording(); stop_now(15); got = settle(terminal_text, before, seconds=30)[len(before):]; calm_()
        e = wer(ref, got); told = notices(m)
        check(f"load: with {label}, VOCO keeps the words or ends the dictation and says so", voco_pid() == pid and (e <= .2 or bool(told)), f"started={live} still recording at the end of speech={open_} wer={e:.2f} said={told} got={got[-200:]!r}")
        time.sleep(5); good(f"load: a dictation works once the computer is free again ({units})") or good(f"load: the second dictation after the load ({units})")


def config():
    """Settings files a crash, a full disk or a hand could leave behind."""
    orig = me(f"cat {CONFIG}/config.json")[1]; log("config", orig[:400]); sums = lambda: me(f"cd {CONFIG} && sha256sum config.json 2>&1 | cut -c1-20; ls -la . | head -12")[1]
    def with_(label, make, undo="true", root=False):
        quit_voco(); (sh if root else me)(make); a = sums(); launch(seconds=25); time.sleep(9); ok = worker_ready(); shown = names()[:700]; pid = voco_pid(); q.chord("esc"); time.sleep(1); KEY(); time.sleep(2.5); on = recording(); stop_now(); b = sums()
        check(f"config: {label}: VOCO starts and leaves the file alone", bool(pid) and a.split("\n")[0] == b.split("\n")[0], f"runs={bool(pid)} worker={bool(ok)} shortcut starts a dictation={on} | shows: {shown!r} | before {a!r} after {b!r}")
        q.shot("config-" + re.sub(r"[^a-z0-9]+", "-", label.lower())[:30]); quit_voco(); me("pkill -9 -x voco"); (sh if root else me)(undo)
    put = f"cat > {CONFIG}/config.json"
    with_("cut off in the middle", f"head -c 30 {CONFIG}/config.json > {CONFIG}/c && mv {CONFIG}/c {CONFIG}/config.json")
    with_("random bytes", f"head -c 300000 /dev/urandom > {CONFIG}/config.json")
    with_("the wrong types", f"""echo '{{"hotkey": 5, "myWords": "x", "onboardingCompleted": "yes", "englishSpelling": [1]}}' > {CONFIG}/config.json""")
    with_("a folder in its place", f"rm -f {CONFIG}/config.json; mkdir {CONFIG}/config.json", f"rmdir {CONFIG}/config.json")
    theirs = f"/home/tester/{CONFIG[2:]}/config.json"
    with_("not readable", f"""echo '{{"hotkey": "Alt+D"}}' > {theirs}; chown root:root {theirs}; chmod 600 {theirs}""", f"rm -f {theirs}", root=True)
    with_("empty", f": > {CONFIG}/config.json")
    sh(f"cat > /home/tester/{CONFIG[2:]}/config.json; chown tester: /home/tester/{CONFIG[2:]}/config.json; chmod 600 /home/tester/{CONFIG[2:]}/config.json", stdin=orig)
    # A folder VOCO can't write, then a state folder with no room left.
    me(f"chmod 500 {CONFIG}"); ok = start_voco(25); open_terminal(); good("config: a dictation works with a settings folder VOCO can't write"); close_terminal(); quit_voco(); me(f"chmod 700 {CONFIG}")
    sh(f"mkdir -p /home/tester/{STATE[2:]}; chown tester: /home/tester/{STATE[2:]}; mount -t tmpfs -o size=16k,uid=$(id -u tester),gid=$(id -g tester),mode=700 tmpfs /home/tester/{STATE[2:]}; head -c 20000 /dev/zero > /home/tester/{STATE[2:]}/fill 2>/dev/null; df -h /home/tester/{STATE[2:]} | tail -1", quiet=False)
    ok = start_voco(25); open_terminal(); good("config: a dictation works with no room left for VOCO's own files"); close_terminal(); quit_voco(); sh(f"umount /home/tester/{STATE[2:]}")
    start_voco(25); rc, out = me("timeout 15 voco; echo exit $?; pgrep -x voco | wc -l", 40)
    check("config: a second VOCO steps aside for the first", out.split()[-1] == "1" and "exit 124" not in out, out[-200:]); time.sleep(4); q.chord("esc"); time.sleep(1)   # the popover takes the keyboard a moment after it shows
    open_terminal(); good("config: a dictation works with the settings back")


def fixes():
    """Each fault this run found and fixed, asked of the real desktop again."""
    review = f"{STATE}/crash-recovery/recovered.json"; bin_ = "/snap/bin/voco" if SNAP else "/usr/bin/voco"
    kept = lambda: me(f"cat {review} 2>/dev/null")[1]; count = lambda: kept().count('"id"') or kept().count("text")
    def start(env="", wait_ready=True):
        N[0] += 1; me(f"systemd-run --user --collect -q --unit=lab-voco-{N[0]} {env} -- {bin_}"); ok = wait("VOCO", voco_pid, 30)
        if wait_ready: wait("the speech worker", worker_ready, 90); time.sleep(6)
        return ok
    def speech(ids=None):
        for i in ids or SHORT: play(REPO / "tests/fixtures/speech" / CLIPS[i]["file"]).wait()
    if not open_terminal(): return
    # Words of a dictation that a Quit or a sign-out ends.
    a = count(); KEY(); time.sleep(.8); p = play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]); time.sleep(5); me("pkill -TERM -x voco"); gone = wait("VOCO to end", lambda: not voco_pid(), 10, .3); p.wait(); time.sleep(1); still_on = recording()
    left = me("sleep 3; pgrep -a xclip; pgrep -a wl-copy")[1]; me("for p in $(pgrep -x xclip; pgrep -x wl-copy); do kill -TERM $p; done; sleep 1"); still = me("pgrep -a xclip; pgrep -a wl-copy")[1]
    check("fixes: the clipboard helper VOCO leaves behind can be asked to stop", not still, f"left={left!r} after SIGTERM={still!r}")
    # A dictation before the speech worker is ready: every word waits for it.
    start(wait_ready=False); wait("VOCO's shortcut", lambda: me("ls ${XDG_RUNTIME_DIR}/voco/*.sock ${XDG_RUNTIME_DIR}/snap.voco/*.sock 2>/dev/null")[1].strip(), 20, .3); time.sleep(2.5); b = count(); m = mark(); before = terminal_text(); me("voco --toggle"); time.sleep(.8); live = recording(); speech(LONG3); time.sleep(.7); me("voco --toggle"); got = settle(terminal_text, before, seconds=25)[len(before):]; e = wer(" ".join(CLIPS[i]["reference"] for i in LONG3), got)
    check("fixes: a dictation ended by a stop signal is in Review at the next start", bool(gone) and not still_on and b > a, f"VOCO ended={bool(gone)} entries before={a} after={b} microphone still open={still_on}")
    check("fixes: a dictation right after VOCO opens keeps every word", live and e <= .2, f"recording={live} wer={e:.2f} got={got!r} said={notices(m)}"); stop_now(); wait("the speech worker", worker_ready, 90)
    if not SNAP: # The packaged worker behind a start of 5 s, as on a slow disk.
        me("mkdir -p ~/slow; printf '#!/bin/sh\nsleep 5\nexec /usr/bin/python3 \"$@\"\n' > ~/slow/python; chmod 755 ~/slow/python"); quit_voco(); start("--setenv=VOCO_STREAM_PYTHON=/home/tester/slow/python"); time.sleep(4)
        me("pkill -9 -f 'stream_worker[.]py'"); time.sleep(1.5); m = mark(); before = terminal_text(); KEY(); time.sleep(.8); live = recording(); speech(LONG3); time.sleep(.7); KEY(); got = settle(terminal_text, before, seconds=25)[len(before):]; e = wer(" ".join(CLIPS[i]["reference"] for i in LONG3), got)
        check("fixes: a dictation whose speech worker takes 5 s to start keeps every word", live and e <= .2, f"recording={live} wer={e:.2f} got={got!r} said={notices(m)}"); stop_now(); quit_voco(); start()
    # A press while VOCO couldn't read its settings.
    orig = me(f"cat {CONFIG}/config.json")[1]; quit_voco(); me(f"echo '{{' > {CONFIG}/config.json"); launch(seconds=25); time.sleep(9); q.chord("esc"); time.sleep(.6); KEY(); time.sleep(20)
    sh(f"cat > /home/tester/{CONFIG[2:]}/config.json", stdin=orig); launch(); time.sleep(3); ok = press("Retry loading settings", 20); time.sleep(12); on = recording(); shown = names()[:300]; stop_now(); q.chord("esc")
    check("fixes: repaired settings start no dictation from an old press", bool(ok) and not on, f"pressed Retry={bool(ok)} recording by itself={on} shows={shown!r}")
    quit_voco(); start(); open_terminal(); good("fixes: a dictation works after the settings were repaired")
    # The lock where VOCO's own session name leads nowhere, and a desktop that shows no notifications.
    if DE in ("gnome", "kde") and not SNAP:
        quit_voco(); start("--setenv=XDG_SESSION_ID=999"); open_terminal(); before = terminal_text(); KEY(); time.sleep(.8); live = recording(); p = play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]); time.sleep(4); q.chord("meta_l+l"); ok = wait("the lock", locked, 10, .3); time.sleep(2); on = recording(); p.wait()
        check("fixes: the lock stops a dictation although VOCO was told another session", bool(ok) and not on, f"recording before={live} locked={bool(ok)} recording behind the lock={on}")
        q.chord("esc"); time.sleep(1)
        for _ in range(3):
            q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret")
            if wait("unlock", lambda: not locked(), 30, .5): break
        time.sleep(2); stop_now(); quit_voco(); start(); q.click(640, 420)
    open_terminal(); good("fixes: a dictation works at the end of it all")


def idle():
    """What VOCO costs while nothing is said."""
    seconds = LAB.get("idle", 180); time.sleep(20)
    rc, out = me(f"""python3 - <<'P'
import os, time
def look():
    r = {{}}
    for p in filter(str.isdigit, os.listdir('/proc')):
        try:
            c = open(f'/proc/{{p}}/cmdline').read().replace(chr(0), ' '); e = open(f'/proc/{{p}}/comm').read().strip()
            if e == 'voco' or 'stream_worker' in c or (e.startswith('WebKit') and 'voco' in open(f"/proc/{{open(f'/proc/{{p}}/stat').read().rsplit(')', 1)[1].split()[1]}}/comm").read()):
                s = open(f'/proc/{{p}}/stat').read().rsplit(')', 1)[1].split(); w = 0
                for t in os.listdir(f'/proc/{{p}}/task'):
                    w += sum(int(l.split()[1]) for l in open(f'/proc/{{p}}/task/{{t}}/status') if l.startswith('voluntary_ctxt'))
                m = dict(l.split(':') for l in open(f'/proc/{{p}}/smaps_rollup').read().splitlines()[1:])
                r[p] = ('worker' if 'stream_worker' in c else e, int(s[11]) + int(s[12]), int(m['Pss'].split()[0]) // 1024, w)
        except (OSError, KeyError, IndexError, ValueError): pass
    return r
a = look(); time.sleep({seconds}); b = look()
print('; '.join(f"{{n}} cpu={{(t - a[p][1]) / {seconds}:.2f}}% wakeups={{(w - a[p][3]) / {seconds}:.0f}}/s mem={{m}}MB" for p, (n, t, m, w) in b.items() if p in a))
P""", seconds + 60)
    worst = max([float(x) for x in re.findall(r"cpu=([0-9.]+)%", out)] or [99]); wake = max([float(x) for x in re.findall(r"wakeups=([0-9.]+)/s", out)] or [9999])
    check(f"idle: {seconds} s at rest costs under 1.5 % of a processor and 150 wake-ups a second, with no microphone open", worst < 1.5 and wake < 150 and not recording(), out)


def layout():
    """Caps Lock, and keyboard layouts where the keys are elsewhere."""
    if not open_terminal(): return
    q.chord("caps_lock"); time.sleep(.5); ok = good("layout: a dictation with Caps Lock on"); q.chord("caps_lock"); time.sleep(.5)
    b = terminal_text(); q.chord("a"); time.sleep(.4); check("layout: Caps Lock is off again", terminal_text()[len(b):] == "a", repr(terminal_text()[len(b):]))
    if DE == "gnome": set_ = lambda l: me("gsettings set org.gnome.desktop.input-sources sources " + shlex.quote("[" + ", ".join("('xkb', '%s')" % x for x in l) + "]"))
    elif SESSION == "x11": set_ = lambda l: me(f"setxkbmap -layout {','.join(x.split('+')[0] for x in l)} -variant {','.join((x.split('+') + [''])[1] for x in l)}")
    else: return
    def under(label, l, chord):
        global KEY
        set_(l); time.sleep(4); old = KEY; KEY = lambda: q.chord(chord)
        try: good(f"layout: {label}") or good(f"layout: {label}, second try")
        finally: stop_now(); KEY = old
    if DE == "gnome": # A shortcut of the desktop's own, to tell VOCO's faults from the desktop's.
        k = "org.gnome.settings-daemon.plugins.media-keys"; at = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/labcontrol/"; had = me(f"gsettings get {k} custom-keybindings")[1].strip().splitlines()[-1]
        for a, v in (("name", "lab"), ("command", "sh -c 'echo x >> /tmp/lab-control'"), ("binding", "<Super>y")): me(f"gsettings set {k}.custom-keybinding:{at} {a} {shlex.quote(v)}")
        me(f"gsettings set {k} custom-keybindings {shlex.quote((had[:-1] + ', ' if had.startswith('[') and had != '[]' else '[') + repr(at) + ']')}"); time.sleep(3)
    def control(label, chord):
        if DE != "gnome": return
        n = lambda: int(me("cat /tmp/lab-control 2>/dev/null | wc -l")[1].split()[-1]); a = n(); q.chord(chord); time.sleep(1.5); b = n()
        check(f"layout: the desktop's own shortcut Super+Y {label}", None, f"ran {b - a} times; keyboard: {me('gsettings get org.gnome.desktop.input-sources sources; gsettings get org.gnome.desktop.input-sources mru-sources; gsettings get org.gnome.desktop.input-sources xkb-options')[1]!r}")
    control("on the US layout", "meta_l+y")
    under("Super+X on a German keyboard", ["de"], "meta_l+x")
    under("Super+X on a French keyboard", ["fr"], "meta_l+x")
    under("Super+X on Dvorak, where X is the key marked B", ["us+dvorak"], "meta_l+b")
    control("on Dvorak, where Y is the key marked T", "meta_l+t")
    under("Super+X with Russian first and English second", ["ru", "us"], "meta_l+x")
    control("with Russian first and English second", "meta_l+y")
    under("Super+X with Russian alone", ["ru"], "meta_l+x")
    if DE == "gnome" and SESSION == "wayland" and LAB["distro"] == "ubuntu2404" and not SNAP: # Its input method takes Super with a letter first; the guide names Alt+D.
        swap = lambda a, b: (quit_voco(), me(f"sed -i 's/\"hotkey\": \"{a}\"/\"hotkey\": \"{b}\"/' {CONFIG}/config.json"), start_voco(), open_terminal())
        set_(["us"]); swap("Super+X", "Alt+D"); time.sleep(4); under("Alt+D with Russian alone, which the guide recommends there", ["ru"], "alt+d"); set_(["us"]); swap("Alt+D", "Super+X"); time.sleep(4)
    if DE == "gnome":
        set_(["us", "ru"]); time.sleep(3); b = terminal_text(); q.chord("meta_l+spc"); time.sleep(2); q.chord("x"); time.sleep(.6); log("after Super+Space the X key types", repr(terminal_text()[len(b):]))
        good("layout: Super+X with English first, after switching to Russian") or good("layout: Super+X with English first, after switching to Russian, second try"); control("with English first, after switching to Russian", "meta_l+y"); stop_now()
    set_(["us"]); time.sleep(4); good("layout: a dictation works with the US layout back")


def apps():
    """The same speech into every kind of app: each must hold the same words."""
    got = {}
    for t in ("terminal", "editor", "browser"):
        opener, read, close = TARGETS[t]; name = opener()
        if not name: close(); continue
        text, ref, live = dictate(read, LONG5); got[name] = text; e = wer(ref, text)
        check(f"apps: {name} holds the words", live and e <= .1 and "[2~" not in text, f"wer={e:.2f} got={text!r}"); close()
    names_ = list(got)
    for a in names_[1:]:
        d = wer(got[names_[0]], got[a]); check(f"apps: {a} holds the same words as {names_[0]}", d <= .05, f"difference={d:.3f}")


def focus():
    """X11: VOCO keeps a hidden window on the screen. Who has the keyboard after another window closes?"""
    if SESSION != "x11": return
    sh("(apt-get install -yq xdotool xterm || dnf -yq install xdotool xterm) >/dev/null 2>&1", timeout=400)
    who = lambda: " | ".join(x for x in me("w=$(xdotool getwindowfocus 2>&1); echo \"window $w\"; xdotool getwindowname $w 2>&1; ps -o comm= -p $(xdotool getwindowpid $w 2>/dev/null) 2>/dev/null")[1].split("\n") if x)
    def closes(label, dictating=False):
        if not open_terminal(): return
        before = terminal_text()
        if dictating: KEY(); time.sleep(1.2)
        app("xterm -e sleep 600", f"lab-x{N[0]}"); N[0] += 1; time.sleep(3); there = who(); me("pkill -x xterm"); time.sleep(2.5); w = who()
        if dictating:
            play(REPO / "tests/fixtures/speech" / CLIPS[SHORT[0]]["file"]).wait(); time.sleep(.8); KEY(); got = settle(terminal_text, before)[len(before):]; e = wer(CLIPS[SHORT[0]]["reference"], got)
            check(f"focus: {label}", e <= .34 and "voco" not in w.lower(), f"with the window open: {there} | after it closed: {w} | wer={e:.2f} got={got!r}")
        else:
            q.chord("k"); time.sleep(.8); typed = terminal_text()[len(before):]
            check(f"focus: {label}", typed == "k" and "voco" not in w.lower(), f"with the window open: {there} | after it closed: {w} | typed={typed!r}")
            if typed != "k": q.shot("focus-" + re.sub(r"[^a-z0-9]+", "-", label.lower())[:40]); q.click(640, 420); time.sleep(.6)
            good(f"focus: {label}, and a dictation reaches it")
        close_terminal()
    quit_voco(); start_voco(); time.sleep(4)   # as a login starts it: VOCO's window was never opened
    closes("VOCO's window never opened: the keyboard goes to the window behind the one that closed")
    closes("the same, a second time")
    launch(); time.sleep(4); q.chord("esc"); time.sleep(2)
    closes("after VOCO's window was opened and put away: the keyboard goes to the window behind")
    closes("the same, a second time after that")
    closes("a window opens and closes during a dictation: the words reach the window behind", dictating=True)
    closes("after that dictation: the keyboard goes to the window behind")


def menus():
    """What the second run found: words said while GNOME's own menu is open, a Stop pressed as VOCO's window dies, and the keyboard as VOCO starts."""
    if not open_terminal(): return
    if DE == "gnome" and not SNAP:
        # GNOME's calendar has the keyboard for the middle of the dictation.
        wav, ref = joined(LONG3, "menu"); before = terminal_text(); m = mark(); KEY(); time.sleep(.8); live = recording(); p = play(wav); time.sleep(3)
        q.chord("meta_l+v"); time.sleep(.5); open_ = terminal_text(); q.shot("menu-open"); time.sleep(6); typed = terminal_text()[len(open_):]
        q.chord("esc"); p.wait(); time.sleep(1.5); KEY(); got = settle(terminal_text, before)[len(before):]; e = wer(ref, got)
        check("menus: words said while GNOME's calendar is open go into the field once it is closed", live and e <= .2 and not recording(), f"wer={e:.2f} typed while it was open={typed!r} got={got!r} said={notices(m)}")
        # The overview is open as the person stops.
        before = terminal_text(); m = mark(); KEY(); time.sleep(.8); p = play(wav); time.sleep(3); q.chord("meta_l"); p.wait(); time.sleep(1); me("voco --toggle"); time.sleep(5); live = recording(); q.chord("esc"); time.sleep(1)
        if live: stop_now()
        got = settle(terminal_text, before, seconds=6)[len(before):]; clip = me("wl-paste -n 2>/dev/null || xclip -o -selection clipboard 2>/dev/null")[1]; e = wer(ref, got + " " + clip)
        check("menus: a dictation that ends behind the overview keeps its words", None, f"still recording={live} wer with the clipboard={e:.2f} got={got!r} clipboard={clip!r} said={notices(m)}")
        q.click(640, 420); time.sleep(.6); good("menus: a dictation works afterwards")
    kill_web = """v=$(pgrep -x voco | head -1); for p in $(pgrep WebKitWebProces); do a=$p; while [ "${a:-1}" -gt 1 ]; do [ "$a" = "$v" ] && kill -9 $p && echo killed $p; a=$(ps -o ppid= -p $a | tr -d ' '); done; done"""
    stop_now(); m = mark(); KEY(); time.sleep(3); live = recording(); killed = me(kill_web)[1]; t = time.monotonic(); KEY(); late = time.monotonic() - t; time.sleep(4); again = recording()
    check("menus: a Stop pressed as VOCO's window dies starts no dictation", None if late > 1.2 else live and bool(killed) and not again, f"recording before={live} {killed} pressed after {late:.1f} s, recording after={again} said={notices(m)}")
    stop_now(); time.sleep(5); good("menus: a dictation works after that") or good("menus: the second dictation after that")
    # A login starts VOCO while the person already types.
    quit_voco(); before = terminal_text(); N[0] += 1; sent = ""
    subprocess_start = f"systemd-run --user --collect -q --unit=lab-voco-{N[0]} -- {'/snap/bin/voco' if SNAP else '/usr/bin/voco'}"; me(subprocess_start)
    for i in range(160): c = "abcdefghij"[i % 10]; q.chord(c, .03); sent += c
    time.sleep(1.5); got = terminal_text()[len(before):]; check("menus: no key is lost while VOCO starts", got == sent, f"{len(sent) - len(got)} of {len(sent)} lost: {got!r}" if got != sent else "")
    q.chord("ret"); wait("the speech worker", worker_ready, 90); time.sleep(6); good("menus: a dictation works after that start"); close_terminal()


def access():
    """Keyboard accessibility settings and a layout option that change what VOCO's own key presses do."""
    global KEY
    if not open_terminal(): return
    old, cmd = KEY, lambda: me(f"{'/snap/bin/voco' if SNAP else 'voco'} --toggle")
    def tell(label, on, off, after=None):
        global KEY
        log(label, "->", on()[1][-200:]); time.sleep(4); KEY = cmd; m = mark()
        try:
            got, ref, live = dictate(terminal_text, LONGER); e = wer(ref, got); time.sleep(2.5); n = notices(m)
            ok = "[2~" not in got and (e <= .34 or (not got.strip() and bool(n)))
            check(label, ok, f"started={live} wer={e:.2f} got={got[-200:]!r} said={n}")
            if not ok: q.shot("access-" + re.sub(r"[^a-z0-9]+", "-", label.lower())[:40])
            if after: after()
        finally: stop_now(); off(); time.sleep(4); KEY = old
    if DE == "gnome":
        g = "gsettings set org.gnome.desktop.a11y.keyboard"
        tell("access: with Slow Keys on, the words arrive or VOCO says why not", lambda: me(f"{g} slowkeys-enable true; gsettings get org.gnome.desktop.a11y.keyboard slowkeys-delay"), lambda: me(f"{g} slowkeys-enable false"))
        tell("access: with Bounce Keys on, the words arrive or VOCO says why not", lambda: me(f"{g} bouncekeys-enable true; gsettings get org.gnome.desktop.a11y.keyboard bouncekeys-delay"), lambda: me(f"{g} bouncekeys-enable false"))
    elif SESSION == "x11":
        sh("apt-get install -yq xkbset >/dev/null 2>&1", timeout=300)
        tell("access: with Slow Keys on, the words arrive or VOCO says why not", lambda: me("xkbset sl 300; xkbset q | grep -i slow"), lambda: me("xkbset -sl"))
        tell("access: with Bounce Keys on, the words arrive or VOCO says why not", lambda: me("xkbset bo 300; xkbset q | grep -i bounce"), lambda: me("xkbset -bo"))
    # "Left Shift switches the layout", with two layouts to switch between.
    if DE == "gnome":
        s_ = "gsettings set org.gnome.desktop.input-sources"
        on = lambda: me(f"""{s_} sources "[('xkb', 'us'), ('xkb', 'de')]"; {s_} xkb-options "['grp:lshift_toggle']"; gsettings get org.gnome.desktop.input-sources xkb-options""")
        off = lambda: me(f"""{s_} xkb-options "[]"; {s_} sources "[('xkb', 'us')]" """)
    elif SESSION == "x11": on, off = (lambda: me("setxkbmap -layout us,de -option grp:lshift_toggle; setxkbmap -query")), (lambda: me("setxkbmap -option '' -layout us"))
    elif DE == "sway": on, off = (lambda: me("swaymsg 'input type:keyboard xkb_layout \"us,de\"'; swaymsg 'input type:keyboard xkb_options grp:lshift_toggle'")), (lambda: me("swaymsg 'input type:keyboard xkb_options \"\"'; swaymsg 'input type:keyboard xkb_layout us'"))
    elif DE == "hyprland": on, off = (lambda: me("hyprctl keyword input:kb_layout us,de; hyprctl keyword input:kb_options grp:lshift_toggle")), (lambda: me("hyprctl keyword input:kb_options ''; hyprctl keyword input:kb_layout us"))
    elif DE == "kde":
        k = "kwriteconfig6 --file kxkbrc --group Layout"; load = "dbus-send --session --type=signal /Layouts org.kde.keyboard.reloadConfig"
        on = lambda: me(f"{k} --key Use true; {k} --key LayoutList us,de; {k} --key ResetOldOptions true; {k} --key Options grp:lshift_toggle; {load}; cat ~/.config/kxkbrc")
        off = lambda: me(f"{k} --key LayoutList us; {k} --key Options ''; {load}")
    else: return close_terminal()
    def same():
        b = terminal_text(); q.chord("y"); time.sleep(.8); t = terminal_text()[len(b):]
        check("access: the layout is the one it was before the dictation", t == "y", f"the key marked Y typed {t!r}")
    tell("access: with Left Shift set to switch layouts, the words arrive or VOCO says why not", on, off, same)
    close_terminal()


def reinstall():
    """The package is reinstalled and removed under a running VOCO, then installed again."""
    if SNAP: return
    p = package(); again = (f"export DEBIAN_FRONTEND=noninteractive; apt-get install --reinstall -y /var/tmp/lab/{p.name}" if FAMILY != "fedora" else f"dnf reinstall -y /var/tmp/lab/{p.name}")
    rc, out = sh(f"{again} 2>&1 | tail -6", timeout=900); pid = voco_pid(); check("reinstall: the package reinstalls while VOCO runs", rc == 0 and bool(pid), out[-400:])
    open_terminal(); good("reinstall: the running VOCO still dictates"); close_terminal()
    rc, out = sh("(command -v apt-get >/dev/null && apt-get remove -y voco || dnf -y remove voco) 2>&1 | tail -4", timeout=300); time.sleep(3)
    left = sh("for p in /usr/lib/voco /usr/share/voco /usr/bin/voco /usr/libexec/voco-update-helper /usr/libexec/voco-browser-host /usr/lib/udev/rules.d/70-voco-uinput.rules /usr/share/applications/VOCO.desktop /usr/share/gnome-shell/extensions/voco-panel@sergiopesch.com /usr/lib/modules-load.d/voco-uinput.conf /usr/share/doc/voco; do test -e $p && echo LEFT $p; done; true")[1]
    check("reinstall: removal leaves nothing of the package behind", rc == 0 and "LEFT" not in left, f"{out[-200:]} {left}")
    m = mark(); KEY(); time.sleep(3); on = recording(); stop_now(); time.sleep(2)
    check("reinstall: a VOCO whose package was removed under it", None, f"still runs={bool(voco_pid())} shortcut starts a dictation={on} said={notices(m)}")
    quit_voco(); me("pkill -9 -x voco; pkill -9 -f 'stream_worker[.]py'; true")
    auto = me("cat ~/.config/autostart/*oco* 2>/dev/null | head -8")[1]; log("autostart entry after removal:", auto)
    rc, out = sh(("export DEBIAN_FRONTEND=noninteractive; apt-get install -y " if FAMILY != "fedora" else "dnf install -y ") + f"/var/tmp/lab/{p.name} 2>&1 | tail -4", timeout=900)
    ok = rc == 0 and start_voco(); kept = me(f"cat {CONFIG}/config.json")[1]
    check("reinstall: installed again, VOCO starts with the settings it had", bool(ok) and '"onboardingCompleted":true' in kept.replace(" ", ""), f"{out[-200:]} settings {kept[:300]!r}")
    open_terminal(); good("reinstall: a dictation works after installing again")


def unlock():
    for _ in range(3):
        if not locked(): return True
        q.chord("esc"); time.sleep(1); q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret"); wait("unlock", lambda: not locked(), 12, .5)
    return not locked()
def sleep_(seconds=10):
    """Suspends the computer to memory and wakes it. Says whether it really slept."""
    sh("systemctl suspend", timeout=25); slept = wait("sleep", lambda: q.q("query-status")["status"] == "suspended", 30, 1); time.sleep(seconds)
    if slept: q.q("system_wakeup")
    for u in ("root", "tester"): subprocess.run(SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    up(); time.sleep(8); unlock(); time.sleep(2); return bool(slept)
def suspend():
    """The computer sleeps, at rest and in the middle of a dictation."""
    me("gsettings set org.gnome.desktop.screensaver lock-enabled false 2>/dev/null; gsettings set org.gnome.desktop.screensaver ubuntu-lock-on-suspend false 2>/dev/null; kwriteconfig6 --file kscreenlockerrc --group Daemon --key LockOnResume false 2>/dev/null; true")
    pid = voco_pid(); slept = sleep_()
    if not slept: return check("suspend: this virtual computer would not sleep", None, str(q.q("query-status")))
    check("suspend: VOCO is still there after the computer slept", voco_pid() == pid and not recording(), stats())
    q.chord("ctrl"); time.sleep(2); q.click(640, 420); time.sleep(3)
    if text_console(): q.shot("screen-off-after-waking"); return check("suspend: this virtual computer's screen stayed off after waking, so nothing more can be asked of it", None, "")
    if not open_terminal(): return
    good("suspend: a dictation works after waking") or good("suspend: the second dictation after waking")
    r = during("suspend: the computer sleeps", lambda: sleep_(), ends=False, at=4)
    check("suspend: a sleep in the middle of a dictation leaves VOCO running and at rest", r["alive"] and not r["still"], str({k: r[k] for k in ("live", "still", "alive", "said")}) + f" typed={r['got'][-160:]!r}")
    q.click(640, 420); time.sleep(.6); good("suspend: a dictation works after sleeping in the middle of one") or good("suspend: the second dictation after that sleep")


def capslock():
    """Caps Lock on during a dictation: do the last words come at once? On Debian 13's X11 session twice they came only after it was off again."""
    traced = lambda on: me(f"systemctl --user {'set' if on else 'unset'}-environment VOCO_HOTKEY_TRACE{'=1' if on else ''} VOCO_PERFORMANCE_LOG{'=1' if on else ''}")
    quit_voco(); traced(True); start_voco()
    if not open_terminal(): return
    now = lambda: float(me("python3 -c 'import time; print(time.monotonic())'")[1].split()[-1])
    lines = lambda t: "\n".join(f"  {json.loads(l)['t']:.2f} {json.loads(l)['b']!r}" for l in me("cat /tmp/lab-term.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{") and json.loads(l)["t"] >= t)
    if SESSION == "x11": app("sh -c 'exec python3 /home/tester/guest/xmask.py > /tmp/lab-mask 2>&1'", "lab-mask")
    for n, on in enumerate((False, True, True, False, True)):
        me(f"rm -f {STATE}/hotkey-trace.jsonl")
        if on: q.chord("caps_lock"); time.sleep(.6)
        before = terminal_text(); t = now(); got, ref, live = dictate(terminal_text, SHORT); stopped = now(); time.sleep(5); late = terminal_text()[len(before):]
        if on: q.chord("caps_lock")
        time.sleep(4); later = terminal_text()[len(before):]; ok = live and wer(ref, got) <= .34 and got == later
        check(f"capslock: with Caps Lock {'on' if on else 'off'} every word is there after Stop, dictation {n + 1}", ok, f"live={live} at once={got!r} 5 s later={late!r} and 4 s after that={later!r}")
        if not ok or n < 2:
            log(f"from {t:.2f}, read until {stopped:.2f}, what the terminal got:\n" + lines(t))
            if SESSION == "x11": log("the X server's modifiers:\n" + "\n".join("  " + l for l in me("cat /tmp/lab-mask")[1].splitlines() if l[:1].isdigit() and float(l.split()[0]) >= t - 1))
            me(f"tail -n 40 {STATE}/hotkey-trace.jsonl | cut -c1-260; ls -la {STATE}; tail -n 6 {STATE}/performance.jsonl | cut -c1-1500", quiet=False)
            me("journalctl --user -b --no-pager --since '-40 s' | grep -i voco | grep -v libEGL | tail -25 | cut -c1-260", quiet=False)
    me("systemctl --user stop lab-mask 2>/dev/null"); traced(False); close_terminal(); quit_voco(); start_voco()


WATCH = r"""import gi, json, subprocess, threading, time
from gi.repository import Gio, GLib
out = open("/tmp/lab-watch.jsonl", "a", buffering=1); mutex = threading.Lock()
def note(what, value): 
    with mutex: out.write(json.dumps({"t": time.time(), "what": what, "value": value}) + chr(10))
def props(c, s, path, i, n, p):
    for k, v in p.unpack()[1].items():
        if k in ("LockedHint", "Active"): note(k + " " + path.rsplit("/", 1)[-1], v)
bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.DBus.Properties", "PropertiesChanged", None, "org.freedesktop.login1.Session", 0, props)
bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Session", "Lock", None, None, 0, lambda c, s, path, *r: note("Lock " + path.rsplit("/", 1)[-1], True))
def mic():
    while True:
        p = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE, text=True, env={"LC_ALL": "C", "PATH": "/usr/bin", "XDG_RUNTIME_DIR": GLib.get_user_runtime_dir()})
        for l in p.stdout:
            if "source-output" in l and "change" not in l: note("mic", "new" in l)
        note("pactl ended", p.wait()); time.sleep(1)
threading.Thread(target=mic, daemon=True).start(); note("watching", True); GLib.MainLoop().run()
"""
def watched(since): return [e for e in (json.loads(l) for l in me("cat /tmp/lab-watch.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{")) if e["t"] >= since]
def guest_time(): return float(me("date +%s.%N")[1].split()[-1])
def desk(user="tester"): return me(f"for s in $(loginctl list-sessions --no-legend | awk '$3==\"{user}\"{{print $1}}'); do loginctl show-session $s -p Id -p Type -p Seat -p State | tr '\n' ' '; echo; done | grep -E 'Type=(x11|wayland)' | grep Seat=seat0 | grep -v closing | grep -o 'Id=[^ ]*' | cut -d= -f2 | head -1")[1].strip()
def watch():
    sh("cat > /home/tester/lab-watch.py; chown tester: /home/tester/lab-watch.py", stdin=WATCH); me("rm -f /tmp/lab-watch.jsonl"); app("python3 /home/tester/lab-watch.py", "lab-watch")
    wait("the watcher", lambda: bool(watched(0)), 15)
    me("systemctl --user set-environment VOCO_HOTKEY_TRACE=1 VOCO_PERFORMANCE_LOG=1"); quit_voco(); start_voco()
def evidence(since):
    log("watched:", [(round(e["t"] - since, 2), e["what"], e["value"]) for e in watched(since - 1)])
    me(f"tail -n 30 {STATE}/hotkey-trace.jsonl | cut -c1-240; tail -n 14 {STATE}/performance.jsonl | cut -c1-500; pactl list source-outputs | grep -E 'Source Output|Driver|Corked|application' ; journalctl --user -b --no-pager --since '-40 s' | grep -i voco | tail -15 | cut -c1-260", quiet=False)


def locks():
    """The screen locks at any moment of a dictation: no microphone stays open behind the lock, and none opens there."""
    if DE not in ("gnome", "kde") or not open_terminal(): return
    watch(); open_terminal(); wav, _ = joined(LONG3, "locks"); bad, took = [], []; sid = desk()
    # Seconds from the press to the lock: while VOCO starts, while words go out, and after the press that stops.
    moments = [(t, None) for t in (0, .05, .1, .15, .2, .3, .45, .7, 1, 1.5, 2.2, 2.9, 3.6, 4.3, 5, 5.7)] + [(3.5, t) for t in (0, .05, .15, .3, .6, 1)] + [(.1, "loginctl"), (.4, "loginctl"), (3, "loginctl")]
    for i, (after, stop) in enumerate(moments):
        stop_now(); p = play(wav); time.sleep(.3); t0 = guest_time(); KEY(); time.sleep(after)
        if isinstance(stop, (int, float)): KEY(); time.sleep(stop)
        if stop == "loginctl": sh(f"loginctl lock-session {sid}")
        else: q.key("meta_l", True); time.sleep(.08); q.chord("l"); q.key("meta_l", False)
        ok = wait("the lock", locked, 10, .2); time.sleep(3); open_ = recording(); w = watched(t0)
        at = next((e["t"] for e in w if e["what"].startswith("LockedHint") and e["value"]), None); shut = max((e["t"] for e in w if e["what"] == "mic" and not e["value"]), default=None); opened = [round(e["t"] - at, 2) for e in w if e["what"] == "mic" and e["value"] and at and e["t"] > at]
        late = round(shut - at, 2) if at and shut else None; took.append(late)
        if not ok or open_ or opened or (late or 0) > 1.5: bad.append((i, after, stop, dict(locked=bool(ok), open=open_, closed=late, opened=opened))); q.shot(f"lock-{i}"); evidence(t0)
        # A dictation that starts behind the lock would listen to whoever is there.
        if i % 6 == 2: me("voco --toggle"); time.sleep(2); recording() and bad.append((i, "a start behind the lock"))
        p.terminate(); p.wait(); sh(f"loginctl unlock-session {sid}"); un = wait("the unlock", lambda: not locked(), 15, .3); time.sleep(1.5)
        if recording(): bad.append((i, after, stop, "a microphone is open after the unlock")); evidence(t0); stop_now()
        if not un: bad.append((i, after, stop, "no unlock")); break
    check(f"locks: {len(moments)} locks at any moment of a dictation leave no microphone open", not bad, f"{len(moments) - len(bad)} of {len(moments)}; the microphone closed this many seconds after logind said so: {took}; trouble (round, seconds before the lock, seconds after Stop or how): {bad}")
    stop_now(); q.click(640, 420); time.sleep(.6); good("locks: a dictation works after all of them"); close_terminal()


def people():
    """A second person's desktop comes to the front during a dictation: the microphone closes, and stays closed."""
    if DE != "gnome": return
    sh("""id second >/dev/null 2>&1 || useradd -m -c 'Blake Second' -s /bin/bash second; echo second:tester | chpasswd; H=/home/second; mkdir -p $H/.config; echo yes > $H/.config/gnome-initial-setup-done; chown -R second: $H
cd $H; for a in "org.gnome.desktop.session idle-delay 0" "org.gnome.desktop.screensaver lock-enabled false" "org.gnome.shell welcome-dialog-last-shown-version 99.0"; do sudo -u second dbus-run-session gsettings set $a 2>&1 | head -2; done""", quiet=False)
    if not open_terminal(): return
    watch(); open_terminal(); wav, _ = joined(LONG3, "people"); one = desk(); active = lambda sid: me(f"loginctl show-session {sid} -p Active --value")[1].strip() == "yes"
    def leaves(label, go, arrived, lead):
        """Starts a dictation, has `go` bring the other desktop, and says what was wrong."""
        stop_now(); p = play(wav); time.sleep(.3); t0 = guest_time(); KEY(); time.sleep(lead); go(); ok = wait(label, arrived, 15, .2); time.sleep(3); open_ = recording(); w = watched(t0)
        away = next((e["t"] for e in w if e["what"].startswith("Active") and not e["value"]), None); shut = max((e["t"] for e in w if e["what"] == "mic" and not e["value"]), default=None); opened = [round(e["t"] - away, 2) for e in w if e["what"] == "mic" and e["value"] and away and e["t"] > away]
        late = round(shut - away, 2) if away and shut else None; p.terminate(); p.wait()
        if not ok or open_ or opened or (late or 0) > 1.5: evidence(t0); q.shot("people-" + re.sub(r"[^a-z0-9]+", "-", label)[:30]); return late, dict(label=label, lead=lead, arrived=bool(ok), open=open_, closed=late, opened=opened)
        return late, None
    greeter = lambda: me("gdbus call --system --dest org.gnome.DisplayManager --object-path /org/gnome/DisplayManager/LocalDisplayFactory --method org.gnome.DisplayManager.LocalDisplayFactory.CreateTransientDisplay 2>&1", quiet=False)
    late, wrong = leaves("the greeter", greeter, lambda: not active(one), 4)
    check("people: a dictation ends as the greeter takes the screen", not wrong, f"the microphone closed {late} s after logind said so; {wrong}")
    time.sleep(5); two = ""
    for _ in range(3):
        if not click_words("Blake", 10) and click_words("listed?", 6): time.sleep(2); q.type("second"); q.chord("ret")
        time.sleep(3); q.type("tester"); q.chord("ret")
        if two := wait("the second person's desktop", lambda: desk("second"), 50, 2): break
        q.shot("people-greeter")
    if not two: check("people: the second person signs in", False, sh("loginctl list-sessions")[1]); sh(f"loginctl activate {one}"); return
    time.sleep(15); q.shot("people-second"); bad, took = [], []; toggles = []
    for i in range(12):
        sh(f"loginctl activate {one}"); wait("the first person", lambda: active(one), 15, .3); time.sleep(2.5)
        if recording(): bad.append((i, "a microphone is open back at the first person's")); stop_now()
        if locked(): sh(f"loginctl unlock-session {one}"); time.sleep(2)
        late, wrong = leaves("the second person's desktop", lambda: sh(f"loginctl activate {two}"), lambda: active(two), (0, .1, .25, .5, 1, 1.8, 2.5, 3.2, 3.9, 4.6, 5.3, 6)[i]); took.append(late)
        if wrong: bad.append((i, wrong))
        if i % 4 == 1: me("voco --toggle"); time.sleep(2); recording() and bad.append((i, "a start from behind")); 
    check("people: twelve switches to another person's desktop leave no microphone open", not bad, f"{12 - len(bad)} of 12; the microphone closed this many seconds after logind said so: {took}; trouble: {bad}")
    sh(f"loginctl activate {one}"); wait("the first person", lambda: active(one), 15, .3); time.sleep(3)
    if locked(): sh(f"loginctl unlock-session {one}"); time.sleep(2)
    stop_now(); q.click(640, 420); time.sleep(.6); good("people: a dictation works once the person is back"); sh(f"loginctl terminate-session {two}"); close_terminal()


# ── Everyday programs, each as a person installs it ─────────────────────
DAY = "/home/tester/everyday"
def put(path, text): sh(f"mkdir -p $(dirname {path}); cat > {path}; chown -R tester: $(dirname {path})", stdin=text)
def saved(path):
    """What an office file holds, after Ctrl+S."""
    q.chord("ctrl+s"); time.sleep(3); q.chord("esc")
    return me(f"python3 - <<'E'\nimport re,zipfile,html\nx=zipfile.ZipFile('{path}').read('content.xml').decode()\nx=x[x.index('<office:body'):]\nx=re.sub(r'<text:s[^>]*/>',' ',x)\nprint(html.unescape(re.sub('<[^>]+>','',x)),end='')\nE")[1]
def get(url, name): return sh(f"test -s /root/{name} || wget -q -O /root/{name} '{url}' || curl -fsSL -o /root/{name} '{url}'; ls -l /root/{name}; " + (f"dnf -y install /root/{name}" if FAMILY == "fedora" else f"DEBIAN_FRONTEND=noninteractive apt-get install -yq /root/{name}") + " 2>&1 | tail -3", timeout=900)
def add(*names): return sh((f"dnf -yq install --skip-unavailable {' '.join(names)}" if FAMILY == "fedora" else f"apt-get update -q >/dev/null 2>&1; DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends {' '.join(names)}") + " 2>&1 | tail -3", timeout=1500)
RPM_ = lambda: FAMILY == "fedora"
def day_vscode():
    get(f"https://update.code.visualstudio.com/latest/linux-{'rpm' if RPM_() else 'deb'}-x64/stable", "code." + ("rpm" if RPM_() else "deb"))
    put("/home/tester/codeprof/User/settings.json", json.dumps({"files.autoSave": "afterDelay", "files.autoSaveDelay": 200, "telemetry.telemetryLevel": "off", "workbench.startupEditor": "none", "security.workspace.trust.enabled": False, "update.mode": "none", "workbench.tips.enabled": False, "chat.disableAIFeatures": True, "workbench.welcomePage.walkthroughs.openOnInstall": False, "editor.quickSuggestions": {"other": "off"}, "editor.unicodeHighlight.ambiguousCharacters": False}))
    sh("chown -R tester: /home/tester/codeprof"); me(f"mkdir -p {DAY}; : > {DAY}/vscode.txt")
    return f"code --user-data-dir /home/tester/codeprof --password-store=basic --disable-workspace-trust --skip-welcome --skip-release-notes --new-window --wait {DAY}/vscode.txt", lambda: me(f"cat {DAY}/vscode.txt")[1], "codepro[f]", 14
def day_vscode_terminal():
    run = day_vscode(); me("rm -f /tmp/lab-term.jsonl")
    put("/home/tester/codeprof/User/keybindings.json", '[{"key": "f6", "command": "workbench.action.terminal.new"}]'); sh("chown -R tester: /home/tester/codeprof")
    def into():
        # A key of its own: Ctrl+` is another character's key on some of these machines, and the palette's first answer changes.
        q.chord("f6"); time.sleep(6); q.type("python3"); q.chord("spc"); q.type("t"); q.chord("ret"); time.sleep(3); me(": > /tmp/lab-term.jsonl")
    me("ln -sfn ~/guest/term.py ~/t"); return run[0], terminal_text, run[2], 14, into
def chrome(page):
    if not me("command -v google-chrome")[0] == 0: get("https://dl.google.com/linux/direct/google-chrome-stable_current_" + ("x86_64.rpm" if RPM_() else "amd64.deb"), "chrome." + ("rpm" if RPM_() else "deb"))
    me("rm -f /tmp/lab-web.*"); app("python3 /home/tester/guest/web.py", "lab-web"); time.sleep(1)
    return f"google-chrome --user-data-dir=/home/tester/chromeprof --no-first-run --no-default-browser-check --password-store=basic --disable-search-engine-choice-screen --start-maximized http://127.0.0.1:8765/{page}", browser_text, "chromepro[f]", 12
def day_chrome(): return chrome("")
def day_chrome_rich(): return chrome("edit")
def office(kind):
    add(*(("libreoffice-writer", "libreoffice-calc", "libreoffice-gtk3") if RPM_() else ("libreoffice-writer", "libreoffice-calc", "libreoffice-gtk3")))
    ext = {"writer": "odt", "calc": "ods"}[kind]; path = f"{DAY}/{kind}.{ext}"
    me(f"mkdir -p {DAY}; cd {DAY}; rm -f {kind}.*; echo ' ' > {kind}.{'txt' if kind == 'writer' else 'csv'}; soffice --headless --convert-to {ext} {kind}.{'txt' if kind == 'writer' else 'csv'}", 120)
    return f"soffice --norestore --nologo --{kind} {path}", lambda: (kind == "calc" and (q.chord("ret"), time.sleep(.5)), saved(path))[1], "soffic[e]", 16, (lambda: (q.chord("esc"), time.sleep(.5), q.chord("f2"), time.sleep(.6))) if kind == "calc" else (lambda: q.chord("esc"))
def day_writer(): return office("writer")
def day_calc(): return office("calc")
def day_emacs():
    add("emacs" if RPM_() else "emacs-gtk"); put(f"{DAY}/emacs.el", f'(setq inhibit-startup-screen t auto-save-visited-interval 1)\n(find-file "{DAY}/emacs.txt")\n(auto-save-visited-mode 1)\n'); me(f": > {DAY}/emacs.txt")
    return f"emacs -Q -l {DAY}/emacs.el", lambda: me(f"cat {DAY}/emacs.txt")[1], "emacs[.]el", 8
def day_gvim():
    add("vim-X11" if RPM_() else "vim-gtk3"); log("Shift+Insert in the distribution's own GVim files:", sh("grep -rn 'S-Insert' /etc/vimrc /etc/gvimrc /etc/vim /etc/vimrc.local /usr/share/vim/vimfiles 2>/dev/null | head -4")[1]); me(f"mkdir -p {DAY}; : > {DAY}/gvim.txt")
    # As docs/troubleshooting.md has it, where the distribution's own file maps no Shift+Insert.
    return "gvim -f " + ("-c 'map! <S-Insert> <C-R>+' " if RPM_() else "") + f"-c 'set noswapfile' -c 'autocmd TextChangedI * silent write' -c startinsert {DAY}/gvim.txt", lambda: me(f"cat {DAY}/gvim.txt")[1].rstrip("\n"), "gvim[.]txt", 6
def day_kitty(): add("kitty"); me("rm -f /tmp/lab-term.jsonl"); return "kitty -o remember_window_size=no -o confirm_os_window_close=0 python3 /home/tester/guest/term.py", terminal_text, "guest/term[.]py", 8
def day_alacritty(): add("alacritty"); me("rm -f /tmp/lab-term.jsonl"); return "alacritty -e python3 /home/tester/guest/term.py", terminal_text, "guest/term[.]py", 8
def day_thunderbird():
    add("thunderbird"); P = "/home/tester/tbprof"
    prefs = {"mail.accountmanager.accounts": "account1", "mail.accountmanager.defaultaccount": "account1", "mail.accountmanager.localfoldersserver": "server1", "mail.account.account1.server": "server1", "mail.account.account1.identities": "id1",
        "mail.server.server1.type": "none", "mail.server.server1.hostname": "Local Folders", "mail.server.server1.name": "Local Folders", "mail.server.server1.userName": "nobody", "mail.server.server1.directory-rel": "[ProfD]Mail/Local Folders",
        "mail.identity.id1.fullName": "Lab", "mail.identity.id1.useremail": "lab@example.com", "mail.identity.id1.valid": True, "mail.identity.id1.draft_folder": "mailbox://nobody@Local%20Folders/Drafts", "mail.identity.id1.compose_html": False,
        "mail.provider.suppress_dialog_on_startup": True, "mail.spotlight.firstRunDone": True, "mailnews.start_page.enabled": False, "datareporting.policy.dataSubmissionEnabled": False, "app.donation.eoy.version.viewed": 999, "mail.shell.checkDefaultClient": False, "mail.compose.autosave": False}
    put(f"{P}/user.js", "".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items())); sh(f"chown -R tester: {P}")
    def read(): q.chord("ctrl+s"); time.sleep(4); return re.sub(r"\s+", " ", me(f"python3 - <<'E'\nimport mailbox,glob\nm=[x for f in glob.glob('{P}/Mail/Local Folders/Drafts') for x in mailbox.mbox(f)]\nprint(m[-1].get_payload() if m else '',end='')\nE")[1])
    def into(): q.chord("ctrl+n"); time.sleep(8); q.click(640, 480); time.sleep(1)
    return f"thunderbird --no-remote --profile {P}", read, "tbpro[f]", 25, into
def nowhere():
    """A dictation into a window with no text field: VOCO must say so, and no word is lost."""
    if me("command -v zenity")[0]: add("zenity")
    m = mark(); app("zenity --info --text lab --width 500", "lab-day"); time.sleep(5); live = speak(LONGER); said = notices(m); q.shot("day-nowhere")
    me("systemctl --user stop lab-day; true"); m2 = mark(); opener, read, close = TARGETS["terminal"]; opener(); before = read(); q.chord("shift+insert"); time.sleep(2); got = read()[len(before):]; close()
    check("everyday nowhere: VOCO says that no app took the words", live and bool(said), f"live={live} notices={said[:4]} a paste in a terminal then gives {got!r}, which should be {' '.join(CLIPS[i]['reference'] for i in LONGER)!r}")
EVERYDAY = dict(vscode=day_vscode, vscode_terminal=day_vscode_terminal, chrome=day_chrome, chrome_rich=day_chrome_rich, writer=day_writer, calc=day_calc, emacs=day_emacs, gvim=day_gvim, kitty=day_kitty, alacritty=day_alacritty, thunderbird=day_thunderbird)


def speak(ids):
    KEY(); time.sleep(.9); live = recording()
    for i in ids: play(REPO / "tests/fixtures/speech" / CLIPS[i]["file"]).wait(); time.sleep(.25)
    time.sleep(.7); KEY(); wait("the microphone to close", lambda: not recording(), 20, .4); time.sleep(3); return live


def everyday():
    """Three dictations into each program a person has: every word, once, one space between two dictations."""
    nowhere()
    clips = [SHORT, LONGER, ["1919-142785-0000"]]; ref = " ".join(CLIPS[i]["reference"] for c in clips for i in c)
    for name, prepare_ in EVERYDAY.items():
        try: cmd, read, pattern, seconds, *into = prepare_()
        except Exception as e: check(f"everyday {name}: the lab's own steps", None, repr(e)); continue
        m = mark(); app(cmd, "lab-day"); time.sleep(seconds); q.click(640, 420); time.sleep(1)
        if into: into[0](); time.sleep(1)
        if me(f"pgrep -f '{pattern}'")[0]: check(f"everyday {name}", None, "it didn't open, so nothing was tried"); q.shot(f"day-{name}"); continue
        lives = [speak(c) for c in clips]; q.shot(f"day-{name}"); got = read(); e = wer(ref, got)
        if not got.strip(): time.sleep(3); got = read(); e = wer(ref, got)
        twice = re.findall(r"  +", got.strip()); stuck = re.findall(r"[.?!][A-Za-z]", got)
        check(f"everyday {name}: every word once", e <= .2 and "[2~" not in got and not stuck, f"live={lives} wer={e:.2f} double spaces={len(twice)} stuck={stuck} notices={notices(m)[:4]} got={got!r}")
        if name.startswith("vscode"): q.chord("ctrl+q"); time.sleep(5)  # Killed, it leaves a crash record.
        me(f"systemctl --user stop lab-day lab-web; pkill -f '{pattern}'; true"); time.sleep(2)


def orca_state(): return me("busctl --user list --no-legend 2>/dev/null | awk '{print $1}' | grep -iE 'orca|a11y' | tr '\n' ' '; pgrep -af '[/]orca' | head -2; orca --version 2>/dev/null")[1]
def reader():
    """The Orca screen reader runs: it takes the Insert key for itself, which VOCO pastes with."""
    if me("command -v orca")[0]: add("orca")
    targets = ("terminal", "editor", "browser") if DE == "gnome" else ("terminal", "browser")
    def words_arrive(label):
        for t in targets:
            opener, read, close = TARGETS[t]; name = opener()
            if not name: close(); continue
            m = mark(); before = read(); lives = [speak(c) for c in (SHORT, LONGER)]; got = read()[len(before):]; ref = " ".join(CLIPS[i]["reference"] for c in (SHORT, LONGER) for i in c); e = wer(ref, got)
            limit = SNAP and DE == "gnome" and label.startswith("with Orca") and not got  # Without the panel the portal's single Insert is Orca's: docs/troubleshooting.md.
            ok = check(f"{label}: {name}", None if limit else e <= .25 and "[2~" not in got, f"live={lives} wer={e:.2f} notices={notices(m)[:3]} got={got!r}"); ok or q.shot(re.sub("[^a-z0-9]+", "-", f"{label}-{t}".lower())); close()
    def orca(on):
        if DE == "gnome": me(f"gsettings set org.gnome.desktop.a11y.applications screen-reader-enabled {str(on).lower()}")
        elif on: app("orca --replace", "lab-orca")
        if not on: me("systemctl --user stop lab-orca 2>/dev/null; sleep 1; pkill -f '[/]orca'; true")
        r = wait("Orca to start" if on else "Orca to end", lambda: (me("pgrep -f '[/]orca'")[0] == 0) == on, 40); time.sleep(12 if on else 3); return r
    me("systemctl --user set-environment VOCO_PERFORMANCE_LOG=1"); quit_voco(); start_voco()
    if not orca(True): return check("reader: Orca starts", None, orca_state())
    log("Orca:", orca_state()); q.shot("reader-on"); words_arrive("with Orca")
    log("keys:", me(f"grep -ao '\"paste_keys\":\"[a-z]*\"' {STATE}/performance.jsonl | sort | uniq -c")[1])
    if me("gsettings list-relocatable-schemas | grep -x org.gnome.Orca.Keybindings")[0] == 0:
        K = "gsettings set org.gnome.Orca.Keybindings:/org/gnome/orca/default/keybindings/ keyboard-layout "
        orca(False); me(K + "laptop"); orca(True); words_arrive("with Orca's laptop layout"); orca(False); me(K + "desktop")
    else: orca(False)
    targets = ("terminal",); words_arrive("after Orca"); me("systemctl --user unset-environment VOCO_PERFORMANCE_LOG")


SCENARIOS = dict(everyday=everyday, reader=reader, locks=locks, people=people, capslock=capslock, hammer=hammer, marathon=marathon, chaos=chaos, audio=audio, away=away, load=load, config=config, idle=idle, layout=layout, apps=apps, reinstall=reinstall, suspend=suspend, focus=focus, access=access, fixes=fixes, menus=menus,
    held=lambda: held_key(), stops=lambda: (busy_stops(), num_lock_stops(), killed_pastes()))


def journey():
    """Install, first launch to Done, sign out and in, first words. Then the plan."""
    global KEY
    tools()
    if SNAP: install_snap()
    else: install()
    wait("a calm computer", lambda: float(sh("cut -d' ' -f1 /proc/loadavg")[1].split()[0]) < .9, 240, 5)
    if not LAB.get("upgrade"):
        if SNAP: launch(seconds=40); setup(started=False)
        elif DE == "gnome" or OTHER[DE][1]: setup()
        else: restart(); wait("VOCO", voco_pid, 40); setup(started=False)
    if SESSION == "wayland" and DE != "gnome": bind_f8(); KEY = lambda: q.chord("f8")
    restart(); listen()
    check("VOCO starts at login", bool(wait("VOCO at login", voco_pid, 60)), me(f"cat {HOME}/.config/autostart/*oco* 2>/dev/null | head -12")[1]); wait("worker", worker_ready, 60); time.sleep(8); q.shot("signed-in")
    me("voco --version; voco --check-desktop-input; echo exit $?; voco --check-panel; echo exit $?", quiet=False)
    check("no microphone is open while VOCO rests", not recording(), me("LC_ALL=C pactl list short source-outputs")[1])
    log("at rest:", stats()); crashes("start")
    m = mark(); me("notify-send 'lab check' 'can the lab hear notifications'; gdbus call --session --dest org.freedesktop.portal.Desktop --object-path /org/freedesktop/portal/desktop --method org.freedesktop.portal.Notification.AddNotification labcheck \"{'title': <'lab portal check'>, 'body': <'heard'>}\" 2>&1 | tail -1"); time.sleep(2)
    check("the lab hears the desktop's notifications", None, str(notices(m)))
    suite("first words", ("terminal", "editor") if DE == "gnome" else ("terminal",), clips=(SHORT, LONGER))
    for name in PLAN:
        group(f"scenario: {name}"); t = time.monotonic()
        try: SCENARIOS[name]()
        except Exception as e:
            traceback.print_exc(); check(f"{name}: the lab's own steps", False, repr(e))
            try: q.shot(f"exception-{name}")
            except Exception: pass
        try: well(name)
        except Exception: traceback.print_exc()
        log(f"scenario {name} took {time.monotonic() - t:.0f} s"); end()
    if LAB.get("perf"): performance("all")
    me("journalctl --user -b --no-pager | grep -iE 'voco' | grep -viE 'systemd|performance|lab-' | tail -60 | cut -c1-300", quiet=False)
    sh("tail -40 ~tester/voco.log 2>/dev/null | cut -c1-300; coredumpctl list --no-pager 2>/dev/null | tail -5; ls /var/crash 2>/dev/null; journalctl -b --no-pager | grep -E 'apparmor=.DENIED.*voco|avc:.*voco' | tail -8 | cut -c1-300; dmesg | grep -v audit | tail -5", quiet=False)


host_audio()
try:
    prepare(); desktop(); journey()
except SystemExit: raise
except Exception as e:
    traceback.print_exc(); check("lab", False, repr(e))
    try: q.shot("exception")
    except Exception: pass
summary(); qemu.kill()
sys.exit(any(ok is False for _, ok, _ in RESULTS))
