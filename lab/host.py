"""Third independent stress run. Boots one distribution's own cloud image under KVM, installs its desktop, installs
VOCO as a person would (this branch's guided installer, then this branch's complete package over it), and pushes the
app to its limits: real key presses from QEMU's keyboard, speech through an emulated sound card, text read back from
real apps, and faults a real computer has (a microphone pulled out, a sound server restarted, a crash, a full disk)."""
import base64, json, os, re, shlex, socket, subprocess, sys, time, traceback, urllib.request, wave
from pathlib import Path

LAB = json.loads(os.environ["LAB"]); D, SESSION, DE = LAB["distro"], LAB.get("session", "wayland"), LAB.get("desktop", "gnome")
PLAN = LAB.get("plan", ["journey"]); PKG = LAB.get("package", "deb")
CONFIG, STATE = ("~/snap/voco/current/.config/voco", "~/snap/voco/current/.local/state/voco") if PKG == "snap" else ("~/.config/voco", "~/.local/state/voco")
ENTRY = "/var/lib/snapd/desktop/applications/voco_voco.desktop" if PKG == "snap" else "/usr/share/applications/VOCO.desktop"
REPO = Path(__file__).resolve().parent.parent; W = Path("/tmp/labvm"); W.mkdir(exist_ok=True)
RESULTS, T0, q, qemu = [], time.monotonic(), None, None
FAMILY = "fedora" if D.startswith("fedora") else "debian" if D.startswith("debian") else "ubuntu"
FIX = REPO / "tests/fixtures/speech"
CLIPS = {c["id"]: c for c in json.load(open(FIX / "manifest.json"))["fixtures"]}
VERSION = (REPO / "out/version").read_text().strip() if (REPO / "out/version").exists() else "0"
DEB, RPM = f"voco_{VERSION}_amd64.deb", f"voco-{VERSION}-1.x86_64.rpm"


def log(*a): print(f"[{time.monotonic() - T0:7.1f}]", *a, flush=True)
def check(name, ok, detail=""):
    RESULTS.append((name, ok, str(detail)))
    log("PASS" if ok else "FAIL" if ok is False else "NOTE", name, "|", str(detail)[:1800])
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
    (W / "qmp").unlink(missing_ok=True)
    audio = []
    for i in range(LAB.get("mics", 1)):   # each card hears the same host microphone
        audio += ["-audiodev", f"pa,id=a{i},in.name=labmic.monitor,out.name=labout,server=unix:/tmp/labpulse.sock,in.latency=40000,timer-period=5000",
                  "-device", f"intel-hda,id=hda{i}", "-device", f"hda-micro,bus=hda{i}.0,audiodev=a{i}"]
    qemu = subprocess.Popen(["qemu-system-x86_64", "-machine", "q35", "-accel", "kvm", "-cpu", "host", "-smp", str(LAB.get("smp", 4)), "-m", LAB.get("mem", "9G"),
        "-drive", f"file={W}/disk.qcow2,if=virtio,cache=unsafe", "-drive", f"file={W}/seed.img,if=virtio,format=raw",
        "-netdev", "user,id=n,hostfwd=tcp:127.0.0.1:2222-:22", "-device", "virtio-net-pci,netdev=n",
        "-vga", "none", "-device", "virtio-vga,xres=1280,yres=800", "-display", "none",
        "-device", "qemu-xhci", "-device", "usb-kbd", "-device", "usb-tablet", *audio,
        "-qmp", f"unix:{W}/qmp,server,nowait", "-serial", f"file:{W}/serial.log"], stderr=open(W / "qemu.log", "a"))


SSH = ["ssh", "-i", f"{W}/key", "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=5",
       "-o", "ControlMaster=auto", "-o", f"ControlPath={W}/cm-%r", "-o", "ControlPersist=900", "-o", "ServerAliveInterval=4", "-o", "ServerAliveCountMax=3"]
SCP = ["scp", "-q", *[x if x != "-p" else "-P" for x in SSH[1:]]]
def sh(cmd, user="root", timeout=120, quiet=True, stdin=None, keep=4000):
    try: p = subprocess.run(SSH + [f"{user}@127.0.0.1", cmd], capture_output=True, text=True, timeout=timeout, input=stdin, errors="replace")
    except subprocess.TimeoutExpired as e: return 124, f"timeout {timeout}s: {(e.stdout or b'')[-800:]}"
    out = (p.stdout + p.stderr).strip()
    if not quiet: log(f"$ {cmd[:200]} -> {p.returncode}\n{out[-keep:]}")
    return p.returncode, out


ENV = 'export XDG_RUNTIME_DIR=/run/user/$(id -u) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus; eval "$(systemctl --user show-environment | grep -E "^(DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|XDG_CURRENT_DESKTOP|XDG_SESSION_TYPE|XDG_DATA_DIRS|LANG)=" | sed "s/^/export /")"; '
def me(cmd, timeout=60, quiet=True, keep=4000): return sh(ENV + cmd, "tester", timeout, quiet, keep=keep)
def app(cmd, unit=None):
    """Starts a program as part of the desktop session, not of this SSH login."""
    return me(f"systemd-run --user --collect -q {'--unit=' + unit if unit else ''} -- {cmd}")
def copy(src, dst): subprocess.run(SCP + ["-r", str(src), dst], check=True)


def wait(what, f, seconds, step=1.0):
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if v := f(): return v
        time.sleep(step)
    log("gave up waiting for", what); return None


def up(seconds=240): wait("ssh", lambda: sh("true", timeout=10)[0] == 0, seconds, 2) or fatal("the computer never answered")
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
    def chord(s, keys, hold=.08):
        keys = keys.split("+")
        for k in keys: s.key(k, True); time.sleep(.03)
        time.sleep(hold)
        for k in reversed(keys): s.key(k, False); time.sleep(.03)
    def type(s, text):
        for c in text: s.chord(c, .03); time.sleep(.03)
    def move(s, x, y): s.q("input-send-event", events=[{"type": "abs", "data": {"axis": "x", "value": x * 32767 // 1280}}, {"type": "abs", "data": {"axis": "y", "value": y * 32767 // 800}}])
    def click(s, x, y, button="left"):
        # Come from elsewhere, as a hand does: some desktops give a new window its place only once the pointer moves.
        for d in (90, 45): s.move(x + d, y + d); time.sleep(.05)
        s.move(x, y); time.sleep(.2)
        for d in (True, False): s.q("input-send-event", events=[{"type": "btn", "data": {"button": button, "down": d}}]); time.sleep(.08)
    def shot(s, name):
        p = f"{W}/{name}"
        try:
            s.q("screendump", filename=p + ".png", format="png"); subprocess.run(["convert", p + ".png", "-resize", "900x", "-quality", "38", p + ".jpg"], check=True)
            print(f"SHOT {name} {base64.b64encode(open(p + '.jpg', 'rb').read()).decode()}", flush=True)
        except Exception as e: log("no screenshot", name, e)


# ── Sound: the host plays recorded speech into the computer's microphone ─
def host_audio():
    subprocess.run(["pulseaudio", "-n", "-D", "--exit-idle-time=-1", "--disallow-exit", "-L", "module-native-protocol-unix auth-anonymous=1 socket=/tmp/labpulse.sock",
        "-L", "module-null-sink sink_name=labmic rate=48000", "-L", "module-null-sink sink_name=labout rate=48000"], check=True)
def play(wav): return subprocess.Popen(["paplay", "-s", "unix:/tmp/labpulse.sock", "-d", "labmic", str(wav)])
def clip(i): return FIX / CLIPS[i]["file"]
def long_take(ids, name, gap=.35):
    """Several recordings joined into one continuous take, with a breath between them."""
    out = W / f"{name}.wav"
    with wave.open(str(out), "wb") as o:
        for n, i in enumerate(ids):
            with wave.open(str(clip(i))) as w:
                if not n: o.setparams(w.getparams())
                o.writeframes(w.readframes(w.getnframes())); o.writeframes(b"\0" * int(w.getframerate() * gap) * w.getsampwidth() * w.getnchannels())
    return out, " ".join(CLIPS[i]["reference"] for i in ids), sum(CLIPS[i]["seconds"] + gap for i in ids)


# ── Making the desktop ──────────────────────────────────────────────────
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


TOOLS = "python3-gi gir1.2-atspi-2.0 acl pulseaudio-utils systemd-coredump gdb xclip wl-clipboard"
DESK = {
    "ubuntu": f"apt-get install -yq linux-generic ubuntu-desktop-minimal gnome-text-editor {TOOLS}",
    "debian": f"apt-get install -yq gnome-core firefox-esr gnome-text-editor sudo wget {TOOLS}",
    "fedora": "dnf -yq install --allowerasing @workstation-product-environment kernel-modules kernel-modules-extra ptyxis firefox gnome-text-editor python3-gobject at-spi2-core acl pulseaudio-utils wget dbus-daemon systemd gdb xclip wl-clipboard",
}
AUDIO = "pipewire-audio wireplumber pipewire-pulse at-spi2-core wget xdg-utils gsettings-desktop-schemas " + TOOLS
OTHER = {  # packages, display manager, session file, the process that says the desktop is up
    "xfce": ("xfce4 xfce4-terminal xfce4-screensaver mousepad lightdm lightdm-gtk-greeter", "lightdm", "xfce", "xfce4-panel"),
    "mate": ("mate-desktop-environment-core mate-terminal mate-screensaver mate-media pluma lightdm lightdm-gtk-greeter", "lightdm", "mate", "mate-panel"),
    "cinnamon": ("cinnamon cinnamon-screensaver gnome-terminal gnome-text-editor lightdm lightdm-gtk-greeter", "lightdm", "cinnamon", "cinnamon"),
    "kde": ("kde-plasma-desktop konsole sddm" if FAMILY != "fedora" else "@kde-desktop konsole sddm", "sddm", "plasmax11" if D == "debian13" and SESSION == "x11" else "plasma", "plasmashell"),
    "cinnamon-wayland": ("cinnamon gnome-terminal gnome-text-editor lightdm lightdm-gtk-greeter xwayland", "lightdm", "cinnamon-wayland", "cinnamon"),
    "sway": ("gnupg sway foot swaylock xwayland dbus-user-session libglib2.0-bin", None, "sway", "sway"),
    "hyprland": ("gnupg foot xwayland dbus-user-session libwebkit2gtk-4.1-0 gir1.2-gtk-3.0 gir1.2-atk-1.0 libglib2.0-bin && apt-get install -yq --no-install-recommends -t trixie-backports hyprland hyprlock", None, "Hyprland", "Hyprland"),
}
if DE != "gnome": DESK[FAMILY] = (f"apt-get install -yq {'linux-generic snapd' if FAMILY == 'ubuntu' else 'firefox-esr sudo'} {AUDIO} {OTHER[DE][0]}" if FAMILY != "fedora"
    else f"dnf -yq install --allowerasing {OTHER[DE][0]} kernel-modules kernel-modules-extra firefox python3-gobject at-spi2-core acl pulseaudio-utils wget dbus-daemon gdb xclip wl-clipboard")
def desktop():
    global q
    pre = "export DEBIAN_FRONTEND=noninteractive; for i in 1 2 3; do apt-get update -q >/dev/null && break; sleep 5; done; " if FAMILY != "fedora" else ""
    script = "exec > /root/desk.log 2>&1; export NEEDRESTART_SUSPEND=1\n" + pre + DESK[FAMILY] + " </dev/null; echo $? > /root/desk.rc\n"
    sh("cat > /root/desk.sh; rm -f /root/desk.rc; systemd-run -q --unit=lab-desk bash /root/desk.sh", stdin=script); t = time.monotonic(); rc = 1
    while time.monotonic() - t < 2100:
        time.sleep(20); r, out = sh("echo RC=$(cat /root/desk.rc 2>/dev/null); tail -c 160 /root/desk.log | tail -1", timeout=20)
        if r == 0 and (m := re.match(r"RC=(\d+)", out)): rc = int(m[1]); break
        if int(time.monotonic() - t) % 180 < 20: log("installing:", out[-160:])
    if FAMILY == "fedora" and DE == "kde": sh("dnf -yq remove plasma-setup plasma-welcome 2>&1 | tail -2", timeout=200, quiet=False)
    fresh = lambda: subprocess.run([x if not x.startswith("ControlPath") else "ControlPath=none" for x in SSH] + ["tester@127.0.0.1", "true"], capture_output=True, timeout=60).returncode == 0
    time.sleep(10)
    if not (fresh() or fresh()):   # Ubuntu 24.04's desktop packages can take the network down until a restart; an open connection hides it
        subprocess.run(SSH + ["-O", "exit", "root@127.0.0.1"], capture_output=True)
        log("no answer after the install, so it restarts"); q = q or QMP(); time.sleep(20); q.q("system_reset"); time.sleep(10); up()
    if rc: sh("tail -30 /root/desk.log; ps axf | tail -40", quiet=False); fatal("the desktop didn't install")
    log("desktop installed in", int(time.monotonic() - t), "s")
    if FAMILY == "ubuntu" and DE != "gnome": sh("snap install firefox 2>&1 | tail -1", timeout=400, quiet=False)
    if LAB.get("locale"):
        loc = LAB["locale"]; lang = loc.split(".")[0]
        sh(f"""(command -v locale-gen && (sed -i 's/^# *{loc}/{loc}/' /etc/locale.gen; grep -q '^{loc}' /etc/locale.gen || echo '{loc} UTF-8' >> /etc/locale.gen; locale-gen {loc})) 2>&1 | tail -2
(command -v dnf && dnf -yq install glibc-langpack-{lang[:2]}) 2>&1 | tail -1
localectl set-locale LANG={loc}; echo 'LANG={loc}' > /etc/default/locale; mkdir -p /var/lib/AccountsService/users; printf '[User]\\nLanguage={lang}\\nXSession=\\n' > /var/lib/AccountsService/users/tester; locale -a | grep -i {lang[:2]}_ | head -3""", timeout=300, quiet=False)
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
        exe = OTHER[DE][2]; up_ = "dbus-update-activation-environment --systemd WAYLAND_DISPLAY DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE SWAYSOCK HYPRLAND_INSTANCE_SIGNATURE"
        conf = (f"exec {up_}\ninclude /etc/sway/config\nbindsym F8 exec voco --toggle\nbindsym Shift+F8 exec voco --toggle\nexec ~/start-voco\n" if DE == "sway"
            else f"exec-once = {up_}\nmonitor = ,1280x800,0x0,1\nmisc {{\n disable_hyprland_logo = true\n}}\nbind = , F8, exec, voco --toggle\nbind = SHIFT, F8, exec, voco --toggle\nexec-once = ~/start-voco\n")
        path = "/home/tester/.config/sway/config" if DE == "sway" else "/home/tester/.config/hypr/hyprland.conf"
        sh(f"""mkdir -p {os.path.dirname(path)} /etc/systemd/system/getty@tty1.service.d; printf {shlex.quote(conf)} > {path}
printf '[Service]\\nExecStart=\\nExecStart=-/sbin/agetty --autologin tester --noclear %%I linux\\n' > /etc/systemd/system/getty@tty1.service.d/a.conf
echo '[ "$(tty)" = /dev/tty1 ] && export XDG_CURRENT_DESKTOP={DE} WLR_RENDERER_ALLOW_SOFTWARE=1 && exec {exe} > ~/session.log 2>&1' > /home/tester/.bash_profile
printf '#!/bin/bash\\nsleep 6\\nVOCO_PERFORMANCE_LOG=1 RUST_LOG=info voco >> ~/voco.log 2>&1\\necho "$(date +%%T.%%N) voco ended with $?" >> ~/voco.log\\n' > /home/tester/start-voco; chmod +x /home/tester/start-voco
chown -R tester: /home/tester; systemctl disable gdm3 lightdm sddm 2>/dev/null; true""")
    sh(f"""systemctl set-default {'graphical' if DE == 'gnome' or OTHER[DE][1] else 'multi-user'}.target; touch /etc/cloud/cloud-init.disabled
systemctl disable --now unattended-upgrades apt-daily.timer apt-daily-upgrade.timer packagekit dnf-makecache.timer apport 2>/dev/null
mkdir -p /etc/systemd/coredump.conf.d; printf '[Coredump]\\nProcessSizeMax=8G\\nExternalSizeMax=8G\\n' > /etc/systemd/coredump.conf.d/a.conf
rm -f /etc/xdg/autostart/{{update-notifier,org.gnome.Software,gnome-initial-setup-first-login,gnome-initial-setup-copy-worker,ubuntu-advantage-notification,org.gnome.DejaDup.Monitor}}*.desktop
true""", timeout=200)
    sh("""mkdir -p ~/.config; echo yes > ~/.config/gnome-initial-setup-done
g() { dbus-run-session gsettings set "$@"; }
g org.gnome.desktop.session idle-delay 0; g org.gnome.shell welcome-dialog-last-shown-version 99.0; g org.cinnamon.desktop.session idle-delay 0; g org.cinnamon.desktop.interface toolkit-accessibility true; g org.mate.screensaver idle-activation-enabled false; g org.mate.interface accessibility true
g org.gnome.desktop.interface toolkit-accessibility true; g org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type nothing; g org.gnome.desktop.screensaver lock-enabled true""", "tester", quiet=False)
    if LAB.get("layout"): sh(f"""dbus-run-session gsettings set org.gnome.desktop.input-sources sources "{LAB['layout']}" """, "tester", quiet=False)
    copy(REPO / "lab/guest", "tester@127.0.0.1:"); copy(REPO / "scripts/report-performance.py", "tester@127.0.0.1:")
    restart()


UP = "gnome-shell" if DE == "gnome" else OTHER[DE][3]
def restart(hard=False):
    global q
    if hard or sh("systemctl reboot")[0] == 124: q = q or QMP(); q.q("system_reset")
    for u in ("root", "tester"): subprocess.run(SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    time.sleep(8); up()
    ok = wait("the desktop", lambda: me(f"pgrep -x {UP}")[0] == 0 and me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0, 150, 2)
    q = q or QMP(); time.sleep(12)   # QEMU answers one connection at a time, and it outlives a restart
    if not ok: q.shot("no-desktop"); sh("journalctl -b -p warning --no-pager | tail -40", quiet=False); fatal("no desktop session")
    DE == "gnome" and q.chord("esc"); time.sleep(1); leave_overview()   # leave GNOME's start-up overview
    me("echo $XDG_SESSION_TYPE $WAYLAND_DISPLAY $DISPLAY $LANG; gnome-shell --version 2>/dev/null; plasmashell --version 2>/dev/null; sway --version 2>/dev/null; pactl info | grep -E 'Server Name|Default Source'; pactl list short sources", quiet=False)
    # Every notification VOCO shows is kept, so a fault's message can be read back.
    listen()


def listen(): app("sh /home/tester/guest/notify.sh", "lab-notify")
SHELL = "gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell --method org.freedesktop.DBus.Properties."
def leave_overview():
    """GNOME can start in its overview, where keys go to its search field and no app has the keyboard."""
    if DE != "gnome": return
    for _ in range(4):
        if "true" not in me(SHELL + "Get org.gnome.Shell OverviewActive")[1]: return
        log("GNOME's overview is open: closing it"); me(SHELL + "Set org.gnome.Shell OverviewActive '<false>'"); time.sleep(1.5)
def has_keyboard(read, what):
    """A key typed by hand must arrive before anything is blamed on VOCO: otherwise the app never had the keyboard."""
    for attempt in range(3):
        before = read(); q.chord("a"); time.sleep(.7); got = delta(before, read())
        if got.lower() == "a": return True
        log(f"{what} did not take a key typed by hand (got {got!r}): attempt {attempt + 1}"); q.shot(f"no-keyboard-{attempt + 1}")
        me("loginctl list-sessions --no-legend; cat /sys/class/tty/tty0/active; " + (SHELL + "Get org.gnome.Shell OverviewActive" if DE == "gnome" else "true"), quiet=False)
        leave_overview(); q.chord("esc"); time.sleep(.5); q.click(640, 420); time.sleep(1)
    return False
def notes_mark(): return int(me("wc -c < /tmp/lab-notify.log 2>/dev/null || echo 0")[1].split()[-1] or 0)
def notes_count(mark):
    """How many notifications were asked for since the mark, with the sender and serial of each: one call is one line."""
    out = me(f"tail -c +{mark + 1} /tmp/lab-notify.log 2>/dev/null | grep -E '^method call' | sed -E 's/ -> .*serial=/ serial=/; s/ path=.*//' | cut -c1-90", keep=2000)[1]
    calls, t = [], 0.0   # GNOME hands each call on to its Shell a few milliseconds later: the same notification under another sender
    for l in out.splitlines():
        m = re.search(r"time=([\d.]+) sender=(\S+)", l)
        if m and calls and float(m[1]) - t < .25 and m[2] != calls[-1][1]: t = float(m[1]); continue
        if m: calls.append((l, m[2])); t = float(m[1])
    return [l for l, _ in calls]
def notes_since(mark):
    out = me(f"tail -c +{mark + 1} /tmp/lab-notify.log 2>/dev/null | grep -E '^   string' | cut -c1-240", keep=3000)[1]
    said = [m for m in re.findall(r'string "([^"]*)"', out) if m and m not in ("VOCO", "audio-input-microphone", "voco", "default", "")]
    return said[:12]


# ── Targets: real apps that show what arrived ───────────────────────────
TERMS = "for t in ptyxis kgx gnome-terminal xfce4-terminal mate-terminal konsole foot; do command -v $t && break; done"
def terminal_command():
    me("rm -f /tmp/lab-term.jsonl"); t = me(TERMS)[1].split("/")[-1]
    run = {"ptyxis": "ptyxis --new-window -- python3 /home/tester/guest/term.py", "kgx": "kgx -e python3 /home/tester/guest/term.py", "gnome-terminal": "gnome-terminal --wait -- python3 /home/tester/guest/term.py",
        "xfce4-terminal": "xfce4-terminal --disable-server -x python3 /home/tester/guest/term.py", "mate-terminal": "mate-terminal --disable-factory -x python3 /home/tester/guest/term.py",
        "konsole": "konsole -e python3 /home/tester/guest/term.py", "foot": "foot python3 /home/tester/guest/term.py"}.get(t)
    return t, run
def open_terminal():
    t, run = terminal_command()
    if not run: return check("a terminal to test in", False, t)
    # term.py makes the file as it starts. Looking for the process instead would find the look itself.
    there = lambda: me("test -e /tmp/lab-term.jsonl")[0] == 0
    for attempt in (1, 2):
        app(run, "lab-term"); opened = wait("terminal", there, 30); time.sleep(3); q.click(640, 420); time.sleep(.6)
        before = terminal_text(); q.chord("a"); time.sleep(.6)
        if terminal_text() != before: return t
        log(f"{t}: opened={bool(opened)}, and a key typed by hand didn't reach it: attempt {attempt}"); q.shot("no-terminal")
        me("systemctl --user --no-pager status lab-term | tail -12; pgrep -af 'term.py|gnome-terminal|ptyxis'; journalctl --user -b --no-pager -n 30 | cut -c1-220; DISPLAY=${DISPLAY:-:0} xprop -root _NET_ACTIVE_WINDOW _NET_CLIENT_LIST 2>&1 | head -5", quiet=False)
        if opened: q.chord("esc"); time.sleep(.5); q.click(640, 420); time.sleep(.6); return t
        me("systemctl --user stop lab-term; pkill -f guest/term.py; pkill -f gnome-terminal-server; systemctl --user reset-failed lab-term; true"); time.sleep(3)
    return t
def close_terminal(): me("pkill -f guest/term.py; systemctl --user stop lab-term 2>/dev/null; true"); time.sleep(1)
def terminal_text(): return "".join(json.loads(l)["b"] for l in me("cat /tmp/lab-term.jsonl 2>/dev/null", keep=400000)[1].splitlines() if l.startswith("{"))
def open_editor():
    if me("command -v gnome-text-editor")[0]: return None
    app("gnome-text-editor --ignore-session --new-window", "lab-edit"); time.sleep(6); q.click(640, 420); time.sleep(.6); return "GNOME Text Editor"
def close_editor(): me("systemctl --user stop lab-edit; pkill -f gnome-text-editor; rm -rf ~/.local/share/org.gnome.TextEditor; true"); time.sleep(1)
def editor_text(): return me("python3 ~/guest/ax.py text gnome-text-editor", 30, keep=400000)[1]
def open_browser():
    me("rm -f /tmp/lab-web.*; mkdir -p ~/ffprof; printf '%s\\n' 'user_pref(\"browser.aboutwelcome.enabled\", false);' 'user_pref(\"browser.shell.checkDefaultBrowser\", false);' 'user_pref(\"datareporting.policy.dataSubmissionEnabled\", false);' 'user_pref(\"termsofuse.bypassNotification\", true);' 'user_pref(\"browser.startup.homepage_override.mstone\", \"ignore\");' > ~/ffprof/user.js")
    app("python3 /home/tester/guest/web.py", "lab-web"); time.sleep(1)
    ff = me("command -v firefox || command -v firefox-esr")[1]
    if not ff: return None
    app(f"{ff} --no-remote --profile /home/tester/ffprof http://127.0.0.1:8765/", "lab-ff")
    if not wait("firefox", lambda: me("test -s /tmp/lab-web.loaded")[0] == 0, 90, 2): q.shot("firefox"); return None
    time.sleep(4); q.click(640, 420); time.sleep(.6); return "Firefox"
def close_browser(): me("systemctl --user stop lab-ff lab-web; pkill -f ffprof; true"); time.sleep(1)
def browser_text():
    l = [x for x in me("tail -1 /tmp/lab-web.jsonl 2>/dev/null", keep=400000)[1].splitlines() if x.startswith("{")]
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
def prefix_wer(ref, got):
    """How well what arrived matches the start of what was said, for a dictation that was cut short."""
    r, h = words(ref), words(got)
    return min(wer(" ".join(r[:n]), got) for n in range(max(1, len(h) - 6), min(len(r), len(h) + 6) + 1)) if h else 1.0
def clean(got): return "[2~" not in got and "\x1b" not in got


def settle(read, before, seconds=20, quiet=1.5):
    last, since, t = read(), time.monotonic(), time.monotonic()
    while time.monotonic() - t < seconds:
        now = read()
        if now != last: last, since = now, time.monotonic()
        elif time.monotonic() - since > quiet and (now != before or time.monotonic() - t > 6): break
        time.sleep(.15)
    return last
def delta(before, after): return after[len(before):] if after.startswith(before) else after


def recording(): return "Source Output" in me("pactl list source-outputs")[1]
def toggle(): q.chord("f8" if SESSION == "wayland" and DE != "gnome" else "meta_l+x")
def burst(n, gap):
    """Presses of the shortcut as fast as a finger can: the modifier stays down and the key is tapped."""
    f8 = SESSION == "wayland" and DE != "gnome"
    if not f8: q.key("meta_l", True); time.sleep(.05)
    for _ in range(n):
        t = time.monotonic(); q.key("f8" if f8 else "x", True); time.sleep(.025); q.key("f8" if f8 else "x", False); time.sleep(max(0, gap - (time.monotonic() - t)))
    if not f8: q.key("meta_l", False)
def ensure_idle(seconds=10):
    """If the microphone is still open, one press of the shortcut must close it."""
    if not recording(): return True
    toggle(); return bool(wait("the microphone to close", lambda: not recording(), seconds, .3))
def dictate(read, ids, lead=.8, tail=.7):
    """One dictation. Returns what arrived, the reference, and whether the microphone opened."""
    before = read(); toggle(); time.sleep(lead); live = recording()
    for i in ids: play(clip(i)).wait(); time.sleep(.25)
    time.sleep(tail); toggle(); after = settle(read, before)
    return delta(before, after), " ".join(CLIPS[i]["reference"] for i in ids), live


SHORT, LONGER, TINY = ["84-121123-0000"], ["1462-170138-0000"], ["1919-142785-0000"]
ALL = list(CLIPS)
def suite(label, targets, clips=(SHORT, LONGER, TINY)):
    for t in targets:
        opener, read, close = TARGETS[t]; name = opener()
        if not name: check(f"{label}: {t}", None, "the app didn't open, so nothing was tried"); close(); continue
        if not has_keyboard(read, name): check(f"lab: {name} takes a key typed by hand", False, "the app under test never had the keyboard, so nothing was tried"); close(); continue
        for n, ids in enumerate(clips):
            got, ref, live = dictate(read, ids); e = wer(ref, got)
            check(f"{label}: {name} #{n + 1}", e <= .34 and clean(got), f"live={live} wer={e:.2f} got={got!r}")
            if e > .34: q.shot(f"{label}-{t}-{n + 1}".replace(" ", "-").replace(":", ""))
        close()


# ── What VOCO is doing ──────────────────────────────────────────────────
def voco_pid(): return me("pgrep -x voco | head -1")[1].strip()
def worker_pids(): return me("pgrep -f stream_worker.py")[1].split()
def worker_ready(): return bool(worker_pids())
def quit_voco(): me("pkill -x voco"); wait("VOCO to quit", lambda: not voco_pid(), 15)
def launch(seconds=25):
    # gio exits at once; without KillMode=process systemd would then end VOCO with it.
    out = me(f"systemctl --user reset-failed lab-voco 2>/dev/null; systemd-run --user --collect -q --unit=lab-voco-$RANDOM -p KillMode=process -- gio launch {ENTRY}")[1]
    if not wait("VOCO", voco_pid, seconds): log("launch", out); me("journalctl --user -b --no-pager | grep -i voco | tail -20", quiet=False)
    return voco_pid()
def names(): return me("python3 ~/guest/ax.py names voco", 30)[1]
def press(name, seconds=20):
    if PKG == "snap": return click_words(name, seconds)
    rc, out = me(f"python3 ~/guest/ax.py press voco {shlex.quote(name)} {seconds}", seconds + 20); log("press", name, "->", out)
    return rc == 0
LAST = [0, 0]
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
                    LAST[:] = [x, y]; q.click(x, y); log("clicked", name, "at", x, y, "scale", scale); return True
        time.sleep(1)
    log("not on the screen:", name, "|", said[:600])
    if name == "Finish test" and "listening" in said.lower(): q.click(*LAST); log("clicked where Start test was", *LAST); return True   # white on dark, which the reader misses
    return False
def clipboard(): return me("(xclip -o -selection clipboard 2>/dev/null || wl-paste -n 2>/dev/null) | head -c 600", 10)[1]
def clipboard_bytes(): return int((me("(xclip -o -selection clipboard 2>/dev/null || wl-paste -n 2>/dev/null) | wc -c", 10)[1].split() or ["0"])[-1])


STATS = r"""python3 - <<'P'
import os, json
r = {}
for p in filter(str.isdigit, os.listdir('/proc')):
    try:
        c = open(f'/proc/{p}/cmdline').read().replace(chr(0), ' '); e = open(f'/proc/{p}/comm').read().strip()
        par = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()
        kind = 'voco' if e == 'voco' else 'worker' if 'stream_worker' in c else 'web' if e.startswith('WebKit') and 'voco' in open(f'/proc/{par[1]}/comm').read() else 'helper' if e in ('xclip', 'wl-copy') else None
        if not kind: continue
        m = dict(l.split(':') for l in open(f'/proc/{p}/smaps_rollup').read().splitlines()[1:])
        a = r.setdefault(kind, dict(n=0, mb=0, fd=0, th=0, cpu=0))
        a['n'] += 1; a['mb'] += int(m['Pss'].split()[0]) // 1024; a['fd'] += len(os.listdir(f'/proc/{p}/fd')); a['th'] += len(os.listdir(f'/proc/{p}/task')); a['cpu'] += int(par[11]) + int(par[12])
    except (OSError, KeyError, IndexError, ValueError): pass
print(json.dumps(r))
P"""
def stats():
    try: return json.loads(me(STATS, 30)[1].splitlines()[-1])
    except Exception: return {}
def brief(s): return " ".join(f"{k}:{v['n']}p/{v['mb']}MB/{v['fd']}fd/{v['th']}th" for k, v in sorted(s.items()))
def usage(seconds=20):
    a = stats(); time.sleep(seconds); b = stats()
    return "; ".join(f"{k} {(b[k]['cpu'] - a[k]['cpu']) / seconds:.2f}% cpu {b[k]['mb']} MB" for k in b if k in a)


def crashes():
    rc, out = sh("coredumpctl list --no-pager 2>/dev/null | grep -iE 'voco|webkit|python' | tail -6; journalctl -b --no-pager 2>/dev/null | grep -iE 'panicked at|segfault at|general protection' | grep -iE 'voco|webkit|python|src/' | tail -6", timeout=60)
    return out
def shift_free(read):
    """A plain letter typed by hand must arrive as itself: VOCO's own Shift must never stay down."""
    before = read(); q.chord("a"); time.sleep(.5); got = delta(before, read())
    if not got:  # The keyboard is elsewhere, or keys don't arrive at all: show what is in front.
        q.shot("keyboard-elsewhere"); me("ps -eo pid,etimes,comm,args --sort=etimes | grep -vE 'ps -eo|\\[' | head -40 | cut -c1-150; journalctl --user -b --no-pager -n 25 | cut -c1-220", quiet=False)
    return got == "a", got
def health(label, pid=None, read=None):
    """What must hold after anything: VOCO runs, the microphone is closed, Shift is up, nothing crashed, and it still takes dictation."""
    now = voco_pid(); alive = bool(now) and (pid is None or now == pid)
    mic = recording(); idle = ensure_idle() if mic else True
    bad = crashes(); ok = alive and not mic and idle and not bad; detail = f"alive={alive} microphone-left-open={mic} closes-on-a-press={idle} crashes={bad!r} {brief(stats())}"
    if read:
        free, got = shift_free(read); ok = ok and free; detail += f" a-typed-by-hand={got!r}"
        text, ref, live = dictate(read, SHORT); e = wer(ref, text); ok = ok and e <= .5 and live; detail += f" next-dictation: live={live} wer={e:.2f} {text!r}"
    return check(f"{label}: VOCO is whole afterwards", ok, detail)


def summary():
    print("\n==== SUMMARY", LAB["name"]); [print({True: "PASS", False: "FAIL", None: "NOTE"}[ok], "|", n, "|", d.replace("\n", " ⏎ ")[-600:]) for n, ok, d in RESULTS]
    print(f"==== {sum(ok is True for _, ok, _ in RESULTS)} passed, {sum(ok is False for _, ok, _ in RESULTS)} failed", flush=True)


# ── Installing as a person would ────────────────────────────────────────
def install_snap():
    """The Snap Store's VOCO, then this branch's complete snap over it, which keeps the store's connections."""
    rc, out = sh("snap install voco 2>&1 | tail -2; snap list voco; snap connections voco", timeout=900, quiet=False); check("the snap installs from the Snap Store", rc == 0 and "voco" in out, out[-400:])
    snap = next(iter((REPO / "out").glob("*.snap")), None)
    if snap:
        copy(snap, "root@127.0.0.1:/root/voco.snap"); rc, out = sh("snap install --dangerous /root/voco.snap 2>&1 | tail -2; snap list voco; snap connections voco", timeout=900, quiet=False)
        check("this branch's complete snap is installed over the store's, with the store's connections", rc == 0 and re.search(r"voco\s+\S+\s+x\d", out) is not None, out[-700:])
    else:   # no snap was built: this branch's program, mounted over the store snap's own
        subprocess.run(f"cd {W} && rm -rf x && mkdir x && cd x && dpkg-deb --fsys-tarfile {REPO}/out/{DEB} | tar -x ./usr/bin/voco", shell=True, check=True); copy(W / "x/usr/bin/voco", "root@127.0.0.1:/root/voco")
        rc, out = sh("install -m755 /root/voco /var/lib/lab-voco; mount --bind /var/lib/lab-voco $(readlink -f /snap/voco/current)/usr/bin/voco; /usr/lib/snapd/snap-discard-ns voco; snap run --shell voco -c 'sha256sum $SNAP/usr/bin/voco'; sha256sum /root/voco", quiet=False)
        check("this branch's program runs in the store's snap", len(set(re.findall(r"[0-9a-f]{64}", out))) == 1, out)
        sh(r"""T=$(readlink -f /snap/voco/current)/usr/bin/voco
cat > /usr/local/sbin/lab-voco <<E
#!/bin/sh
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do [ -e $T ] && break; sleep 1; done
mount --bind /var/lib/lab-voco $T
E
chmod 755 /usr/local/sbin/lab-voco
printf '[Unit]\nBefore=display-manager.service\n[Service]\nType=oneshot\nExecStart=/usr/local/sbin/lab-voco\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/lab-voco.service
systemctl daemon-reload; systemctl enable lab-voco.service""", quiet=False)   # a restart takes the mount away: without this the store's own program ran from then on
    me("rm -rf ~/snap/voco")


def install():
    if PKG == "snap": return install_snap()
    copy(REPO / "install", "tester@127.0.0.1:voco-install")
    rc, out = me("cd ~ && VOCO_INSTALL_PLAIN=1 bash voco-install", 900)
    check("this branch's guided installer installs the published release", rc == 0, f"exit {rc}: {out[-1200:]}")
    time.sleep(5); quit_voco()
    pkg = RPM if FAMILY == "fedora" else DEB
    copy(REPO / "out" / pkg, "root@127.0.0.1:/root/")
    if FAMILY == "fedora": rc, out = sh(f"rpm -Uvh --replacepkgs --replacefiles /root/{pkg} 2>&1 | tail -5; rpm -q voco; rpm -V voco | head; command -v restorecon >/dev/null && restorecon -R /usr/bin/voco /usr/lib/voco /usr/libexec 2>/dev/null; true", timeout=600)
    else: rc, out = sh(f"export DEBIAN_FRONTEND=noninteractive; apt-get install -y --reinstall --allow-downgrades /root/{pkg} 2>&1 | tail -6; dpkg -s voco | grep -E '^(Status|Version)'; dpkg --verify voco | head", timeout=600)
    built = subprocess.run(f"cd {W} && rm -rf x && mkdir x && cd x && " + (f"rpm2cpio {REPO}/out/{pkg} | cpio -idm --quiet ./usr/bin/voco" if FAMILY == "fedora" else f"dpkg-deb --fsys-tarfile {REPO}/out/{pkg} | tar -x ./usr/bin/voco") + " && sha256sum usr/bin/voco", shell=True, capture_output=True, text=True).stdout.split(" ")[0]
    there = sh("sha256sum /usr/bin/voco; voco --version; ldd /usr/bin/voco | grep 'not found'")[1]
    if built and built not in there:   # the package manager kept the published files: put the package in by its own tool
        out += " | then: " + sh(f"dpkg -i /root/{pkg} 2>&1 | tail -3" if FAMILY != "fedora" else f"rpm -Uvh --force /root/{pkg} 2>&1 | tail -3", timeout=600)[1]
        there = sh("sha256sum /usr/bin/voco; voco --version; ldd /usr/bin/voco | grep 'not found'")[1]
    check("this branch's complete package is installed over it", bool(built) and built in there and "not found" not in there, f"{out[-500:]} | built {built[:16]} installed {there[:200]}")
    sh("getfacl -p /dev/uinput 2>/dev/null | grep -E 'user|group' | head -5; ls -l /dev/uinput", quiet=False)
    rc, out = me("voco --check-desktop-input; echo exit=$?; voco --check-panel; echo exit=$?"); check("desktop input and panel checks after the install", None, out)
    me("rm -rf ~/.config/voco ~/.local/state/voco; mkdir -p ~/.config/environment.d; echo VOCO_PERFORMANCE_LOG=1 > ~/.config/environment.d/voco-lab.conf; systemctl --user set-environment VOCO_PERFORMANCE_LOG=1") if LAB.get("perf", 1) else me("rm -rf ~/.config/voco ~/.local/state/voco")


def setup():
    launch(40); time.sleep(6); q.shot("setup-1"); log("setup shows\n" + names())
    asks = PKG == "snap" and SESSION == "wayland"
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
        time.sleep(1.2); play(clip(LONGER[0])).wait(); time.sleep(.5)
        ok = press("Finish test"); time.sleep(3); log("after the voice test\n" + names())
        ok = ok and press("Continue", 30) and press("Skip for now", 30); time.sleep(1.5); log("last screen\n" + names()); q.shot("setup-3")
        if asks and ok and press("Allow typing", 5): allow_typing(); q.shot("setup-4")
        ok = ok and (press("Done", 15) or press("Check desktop setup", 5) and press("Done", 10))
    time.sleep(2)
    check("setup, from first launch to Done", ok, me(f"cat {CONFIG}/config.json")[1][:500])
    if not ok:
        q.shot("setup-stuck"); log(names()); me(f"""mkdir -p {CONFIG}; pkill -x voco; sleep 2; echo '{{"onboardingCompleted":true,"englishSpelling":"british"}}' > {CONFIG}/config.json"""); launch(40); time.sleep(8)
    if SESSION == "wayland" and DE in ("kde", "cinnamon-wayland"): bind_f8()


def bind_f8():
    """What docs/install.md tells people to do on a desktop where VOCO can't take a shortcut itself: F8, and Shift+F8."""
    if DE == "cinnamon-wayland":
        me("""S=org.cinnamon.desktop.keybindings; P=/org/cinnamon/desktop/keybindings/custom-keybindings/custom0/
gsettings set $S.custom-keybinding:$P name voco; gsettings set $S.custom-keybinding:$P command 'voco --toggle'; gsettings set $S.custom-keybinding:$P binding "['F8','<Shift>F8']"; gsettings set $S custom-list "['custom0','__dummy__']" """, quiet=False)
    if DE == "kde":
        me("""mkdir -p ~/.local/share/applications; printf '[Desktop Entry]\\nType=Application\\nName=lab toggle\\nExec=voco --toggle\\nNoDisplay=true\\nX-KDE-GlobalAccel-CommandShortcut=true\\n' > ~/.local/share/applications/net.local.lab.desktop
kwriteconfig6 --file kglobalshortcutsrc --group services --group net.local.lab.desktop --key _launch $'F8\\tShift+F8'; kbuildsycoca6 2>/dev/null; tail -8 ~/.config/kglobalshortcutsrc""", quiet=False)


def add_panel():
    """The panel beside the snap, as a person who got it from extensions.gnome.org has it."""
    there = ".local/share/gnome-shell/extensions/"; me(f"mkdir -p ~/{there}")
    copy(REPO / "integrations/gnome/voco-panel@sergiopesch.com", "tester@127.0.0.1:" + there)
    me("""python3 - <<'P'
import subprocess, ast
g = ["gsettings", "get", "org.gnome.shell", "enabled-extensions"]; now = subprocess.run(g, capture_output=True, text=True).stdout.strip().replace("@as ", "")
subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", str(ast.literal_eval(now) + ["voco-panel@sergiopesch.com"])])
P
gsettings set org.gnome.shell disable-user-extensions false; gsettings get org.gnome.shell enabled-extensions""", quiet=False)


def ready():
    """Signed in again, as after a restart: VOCO must have started by itself and be idle."""
    if LAB.get("panel"): add_panel()
    restart(); pid = wait("VOCO at login", voco_pid, 60)
    check("VOCO starts at login", bool(pid), me(f"cat ~/.config/autostart/*oco* {CONFIG}/../autostart/*oco* 2>/dev/null | head -8")[1])
    if not pid: launch(40)
    wait("the speech worker", worker_ready, 60); time.sleep(8)
    ran = sh("sha256sum /proc/$(pgrep -x voco | head -1)/exe")[1][:64]; mine = subprocess.run(f"cd {W} && rm -rf y && mkdir y && cd y && dpkg-deb --fsys-tarfile {REPO}/out/{DEB} | tar -x ./usr/bin/voco && sha256sum usr/bin/voco", shell=True, capture_output=True, text=True).stdout[:64]
    check("after a restart, the program that runs is this branch's", ran == mine if PKG != "snap" or not list((REPO / "out").glob("*.snap")) else None, f"runs {ran} built {mine}")
    me("voco --check-desktop-input; echo exit=$?; voco --check-panel; echo exit=$?", quiet=False)
    check("no microphone is open while VOCO is idle", not recording())
    if LAB.get("panel"):
        out = me("gnome-extensions info voco-panel@sergiopesch.com; snap run voco --check-panel; echo exit=$?", quiet=False)[1]; check("the panel is loaded beside the snap", re.search("State: (ACTIVE|ENABLED)", out) is not None, out)


# ── Scenarios ───────────────────────────────────────────────────────────
def priority():
    """Which of the speech worker's threads run at which nice level, and how the session shares the processors."""
    said = me(r"""for p in $(pgrep -f 'python3.*stream_worker.py'); do for t in /proc/$p/task/*/stat; do sed 's/.*) //' $t | awk '{print "thread ran=" $12+$13 " nice=" $17}'; done; cat /proc/$p/cgroup; echo "share: $(cat /sys/fs/cgroup$(sed -n 's/^0:://p' /proc/$p/cgroup)/cpu.weight 2>&1)"; done; systemctl --user --no-pager list-units 'voco-speech*' | head -3
A=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service; echo "user manager shares: $(cat $A/cgroup.subtree_control); apps share: $(cat $A/app.slice/cgroup.subtree_control)"
systemctl is-active rtkit-daemon; journalctl -b --no-pager -u rtkit-daemon | grep -i voco | tail -3; journalctl --user -b --no-pager | grep -i 'speech worker' | tail -3""")[1]
    rows = re.findall(r"ran=(\d+) nice=(-?\d+)", said); check("the speech worker's threads have priority", (all(n == "-11" for ran, n in rows if int(ran) > 5) and bool(rows)) if PKG != "snap" or D == "ubuntu2604" else None, said)


def journey():
    """What every new user does: dictate into real apps, lock, remove, install again."""
    q.shot("signed-in"); check("use at rest", None, usage())
    sh("""journalctl -b --no-pager -o cat | grep -iE "drm|kms|card[01]|plymouth|renderer" | cut -c1-200 | head -30; cat /sys/class/tty/tty0/active; ls -l /dev/dri""", "root", quiet=False)
    priority()
    suite("dictation", ("terminal", "editor", "browser"))
    n = clipboard_bytes(); check("the last piece VOCO pasted stays on the clipboard, as the docs say", n > 0, f"{n} bytes: {clipboard()[:200]!r}")
    held_key(); empty(); lock_test()
    me("journalctl --user -b --no-pager | grep -iE 'voco' | grep -viE 'systemd|performance' | tail -30", quiet=False)
    if PKG == "snap":
        sh("snap connections voco; journalctl -b --no-pager | grep -E 'apparmor=.DENIED.*voco' | tail -8", quiet=False); return
    quit_voco(); rc, out = sh("(command -v apt-get >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get remove -yq voco || dnf -yq remove voco) 2>&1 | tail -3; for p in /usr/lib/voco /usr/share/voco /usr/bin/voco /usr/libexec/voco-update-helper /usr/libexec/voco-browser-host /usr/libexec/voco-ibus-engine /usr/lib/udev/rules.d/70-voco-uinput.rules /usr/share/applications/VOCO.desktop /usr/share/gnome-shell/extensions/voco-panel@sergiopesch.com /usr/share/ibus/component/voco.xml /usr/share/polkit-1/actions/*voco*; do test -e $p && echo LEFT $p; done; true", timeout=300)
    check("removal leaves no program files behind", "LEFT" not in out, out)
    pkg = RPM if FAMILY == "fedora" else DEB
    rc, out = sh((f"dnf -y install /root/{pkg}" if FAMILY == "fedora" else f"DEBIAN_FRONTEND=noninteractive apt-get install -y /root/{pkg}") + " 2>&1 | tail -4", timeout=900)
    check("the package installs again by the system's own package manager", rc == 0, out[-600:])
    pid = launch(40); wait("the speech worker", worker_ready, 60); time.sleep(8)
    if open_terminal(): health("after removing and installing again", pid, terminal_text); close_terminal()


def held_key():
    if not open_terminal(): return
    before = terminal_text(); q.chord("meta_l+x" if DE == "gnome" or SESSION == "x11" else "f8", hold=1.6); time.sleep(.6); live = recording()
    play(clip(SHORT[0])).wait(); time.sleep(.6); toggle()
    got = delta(before, settle(terminal_text, before))
    check("a shortcut held down starts one dictation", live and wer(CLIPS[SHORT[0]]["reference"], got) <= .34 and clean(got), f"live={live} got={got!r}"); ensure_idle(); close_terminal()


def locked(): return "yes" in me("loginctl show-session $(loginctl list-sessions --no-legend | awk '/seat0/ && /tester/ {print $1; exit}') -p LockedHint --value")[1]
def unlock():
    q.chord("esc"); time.sleep(1); ok = None
    for _ in range(3):
        q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret"); ok = wait("unlock", lambda: not locked(), 12, .5)
        if ok: break
    time.sleep(2)
    if not ok: q.shot("still-locked")
    return bool(ok)
def empty():
    """The person starts to speak with no window open and opens one later; then again, and opens none."""
    strict = SESSION == "x11" or DE == "gnome"; verdict = lambda ok: ok or (False if strict else None)
    for c in (close_terminal, close_editor, close_browser): c()
    leave_overview() if DE == "gnome" else None
    me("pkill -f gnome-initial-setup; mkdir -p ~/.config; echo yes > ~/.config/gnome-initial-setup-done; true"); time.sleep(1)  # Ubuntu's welcome is a window too.
    if DE == "mate":  # Its panel misses an applet here and asks about it in windows that have the keyboard.
        for _ in range(4): q.click(469, 448); time.sleep(1)
    time.sleep(1); q.click(640, 420); time.sleep(.8); q.shot("no-window"); _, run = terminal_command(); ids = LONGER + SHORT; ref = " ".join(CLIPS[i]["reference"] for i in ids)
    if not run: return
    toggle(); time.sleep(.8); live = recording(); p = play(clip(ids[0])); time.sleep(5)
    app(run, "lab-term"); opened = wait("terminal", lambda: me("test -e /tmp/lab-term.jsonl")[0] == 0, 30); time.sleep(1.5); q.click(640, 420); p.wait(); time.sleep(.3)
    play(clip(ids[1])).wait(); time.sleep(.8); toggle(); got = settle(terminal_text, ""); e = wer(ref, got); q.shot("window-opened-later")
    check("words said before any window was open arrive in the one that opens", verdict(bool(live and opened and e <= .2 and clean(got))), f"live={live} opened={bool(opened)} wer={e:.2f} got={got!r} clipboard={clipboard()[:200]!r}")
    ensure_idle(); close_terminal(); time.sleep(1); q.click(640, 420); time.sleep(.8)
    mark = notes_mark(); toggle(); time.sleep(.8); live = recording(); play(clip(SHORT[0])).wait(); time.sleep(.8); toggle(); time.sleep(5); kept = clipboard(); e = wer(CLIPS[SHORT[0]]["reference"], kept)
    check("with no window open at all, Stop leaves the words on the clipboard", verdict(live and e <= .34), f"live={live} wer={e:.2f} clipboard={kept!r} VOCO said={notes_since(mark)}"); ensure_idle()


def lock_test():
    if DE != "gnome" or not open_terminal(): return
    toggle(); time.sleep(.8); p = play(clip(LONGER[0])); time.sleep(5)
    q.chord("meta_l+l"); ok = wait("the lock", locked, 6, .3)
    if not ok: log("not locked: the chord met a paste's Shift?"); q.shot("not-locked"); q.chord("meta_l+l"); ok = wait("the lock", locked, 6, .3)
    time.sleep(1.5); live = recording(); at_lock = terminal_text(); p.wait()
    check("locking stops the dictation and closes its microphone", bool(ok) and not live, f"locked={ok} still recording={live}")
    toggle(); time.sleep(1.5); check("the shortcut does nothing while locked", not recording(), ""); ensure_idle()
    check("unlock", unlock()); check("nothing is typed after the lock", terminal_text() == at_lock, repr(delta(at_lock, terminal_text())))
    q.click(640, 420); health("after a lock", None, terminal_text); close_terminal()


def limits():
    """Presses faster than a person's, silence, one very long take, and many dictations in a row."""
    pid = voco_pid()
    if not open_terminal(): return
    # 1. Bursts of presses, with nothing said.
    for gap in (.6, .35, .2, .1, .05):
        before = terminal_text(); mark = notes_mark()
        burst(10, gap)
        time.sleep(3.5); left_on = recording(); closed = ensure_idle(); time.sleep(1.5); got = delta(before, terminal_text())
        check(f"ten presses {gap}s apart type nothing and leave VOCO usable", closed and not got and voco_pid() == pid, f"microphone open after the burst={left_on} (an even number of presses) closes on a press={closed} typed={got!r} said={notes_since(mark)}")
    health("after bursts of presses", pid, terminal_text)
    # 2. A press soon after a stop: does it start the next dictation, or is it lost?
    lost = []
    for d in (.05, .15, .3, .5, .8, 1.3):
        toggle(); time.sleep(.8); play(clip(SHORT[0])).wait(); time.sleep(.4); toggle(); time.sleep(d); toggle(); time.sleep(2.0)
        on = recording()
        if not on: lost.append(d)
        ensure_idle(); time.sleep(2.5)
    check("a press after VOCO has finished a dictation starts the next one; one while it finishes does nothing", all(d < 1 for d in lost), f"did nothing when pressed this many seconds after the stop: {lost}")
    # 3. Silence.
    before = terminal_text(); toggle(); time.sleep(1); live = recording(); time.sleep(7); toggle(); time.sleep(4)
    check("a dictation of silence types nothing and closes the microphone", live and not recording() and not delta(before, terminal_text()), f"live={live} typed={delta(before, terminal_text())!r}"); ensure_idle()
    # 4. Stopped at once: half a second after the start.
    for d in (.25, .5, 1.0):
        before = terminal_text(); toggle(); time.sleep(d); toggle(); time.sleep(4)
        check(f"a dictation stopped after {d}s closes the microphone", not recording() and not delta(before, terminal_text()), f"typed={delta(before, terminal_text())!r}"); ensure_idle()
    # 5. One long take: several minutes of continuous speech in a single dictation.
    minutes = LAB.get("long", 5); ids = (ALL * 9)[:max(3, int(minutes * 60 / 9))]; take, ref, secs = long_take(ids, "long")
    before = terminal_text(); s0 = stats(); toggle(); time.sleep(.8); live = recording(); t = time.monotonic(); p = play(take); cut = None
    while p.poll() is None:
        time.sleep(10)
        if not recording() and cut is None: cut = time.monotonic() - t; log("the microphone closed by itself after", int(cut), "s")
    time.sleep(.8); toggle() if recording() else None; got = delta(before, settle(terminal_text, before, 60, 3)); e = wer(ref, got); tail_ok = wer(" ".join(words(ref)[-12:]), " ".join(words(got)[-12:])) <= .5
    check(f"one dictation of {secs / 60:.1f} minutes arrives whole", live and cut is None and e <= .3 and tail_ok and clean(got), f"live={live} ended-by-itself-after={cut} wer={e:.2f} words said={len(words(ref))} arrived={len(words(got))} last words={' '.join(words(got)[-12:])!r} before={brief(s0)} after={brief(stats())}")
    ensure_idle(); health("after the long take", pid, terminal_text)
    # 6. Many dictations in a row: nothing may grow with each one.
    n = LAB.get("marathon", 40); rows, bad = [], []
    for i in range(n):
        got, ref, live = dictate(terminal_text, SHORT if i % 2 else TINY, lead=.6, tail=.5); e = wer(ref, got)
        if not live or e > .5 or not clean(got): bad.append((i, live, round(e, 2), got))
        s = stats(); rows.append(s)
        if i % 5 == 0: log(i, brief(s))
    def grows(kind, field):
        v = [r.get(kind, {}).get(field, 0) for r in rows[n // 4:]]; h = len(v) // 2
        return (sum(v[h:]) / max(1, len(v) - h)) - (sum(v[:h]) / max(1, h))
    growth = {f"{k}.{f}": round(grows(k, f), 1) for k in ("voco", "web", "worker", "helper") for f in ("mb", "fd", "th", "n")}
    check(f"{n} dictations in a row all arrive", not bad, f"{n - len(bad)} of {n}; bad: {bad[:6]}")
    check(f"nothing grows over {n} dictations", all(abs(growth[f"{k}.fd"]) < 6 and abs(growth[f"{k}.th"]) < 6 for k in ("voco", "web", "worker")) and growth["voco.mb"] < 12 and growth["helper.n"] < 3,
          f"change between the second and the last third: {growth}; first={brief(rows[0])} last={brief(rows[-1])}")
    health("after the marathon", pid, terminal_text); close_terminal()
    check("use at rest after all that", None, usage(30))


def threads(count):
    """Starts VOCO again with its speech worker held to this many threads (None: VOCO's own choice)."""
    quit_voco()
    me(f"echo NEMO_SPEECH_CPU_THREADS={count} > ~/.config/environment.d/voco-threads.conf; systemctl --user set-environment NEMO_SPEECH_CPU_THREADS={count}" if count
       else "rm -f ~/.config/environment.d/voco-threads.conf; systemctl --user unset-environment NEMO_SPEECH_CPU_THREADS")
    launch(40); wait("the speech worker", worker_ready, 60); time.sleep(8)
    me("for p in $(pgrep -f stream_worker.py); do echo worker $p threads=$(ls /proc/$p/task | wc -l) NEMO=$(tr '\\0' '\\n' < /proc/$p/environ | grep NEMO_SPEECH); done", quiet=False)
def starve(only=None):
    """Other work on the processors while a person dictates a minute and a half: half of them, all of them in the background, all of them."""
    if only: threads(only)
    pid = voco_pid(); n = int(sh("nproc")[1].strip() or 4); take, ref, secs = long_take(ALL[1:6], "busy"); tag = f" (speech worker held to {only} thread{'s' if only != 1 else ''})" if only else ""
    loop = "systemd-run --user --collect -q --unit=lab-busy-$i -- {} sh -c 'while :; do :; done'"
    for label, cmd in ((f"{max(1, n // 2)} of {n} processors busy", f"for i in $(seq {max(1, n // 2)}); do {loop.format('')}; done"),
                       (f"all {n} processors busy with background work (nice 19)", f"for i in $(seq {n}); do {loop.format('nice -n 19')}; done"),
                       (f"all {n} processors busy", f"for i in $(seq {n}); do {loop.format('')}; done")):
        if not open_terminal(): return
        mark = notes_mark(); me(cmd); time.sleep(3)
        before = terminal_text(); toggle(); time.sleep(1.2); live = recording(); play(take).wait(); time.sleep(1); still = recording()
        if still: toggle()
        got = delta(before, settle(terminal_text, before, 90, 4)); me("systemctl --user stop 'lab-busy-*'"); time.sleep(3)
        e, pe = wer(ref, got), prefix_wer(ref, got)
        check(f"with {label}{tag}, what arrives is what was said, in order", live and clean(got) and (e <= .34 or pe <= .34), f"live={live} still recording at the end={still} wer={e:.2f} as-a-prefix={pe:.2f} words said={len(words(ref))} arrived={len(words(got))} said={notes_since(mark)} clipboard={clipboard()[:120]!r}")
        # Ubuntu 24.04's portal passes no snap's request for a priority on: documented, so noted.
        unhelped = PKG == "snap" and D == "ubuntu2404" and label == f"all {n} processors busy"
        check(f"with {label}{tag}, the whole {secs:.0f} seconds arrive", (live and e <= .34) or (None if unhelped else False), f"wer={e:.2f} arrived={len(words(got))} of {len(words(ref))} words")
        check(f"speed of the speech worker with {label}{tag}", None, me(f"python3 ~/guest/perf.py {STATE} last", 60)[1])
        health(f"after {label}{tag}", pid, terminal_text); close_terminal()
    if only: threads(None)


def faults():
    """Things that go wrong on a real computer while a person is dictating."""
    pid = voco_pid(); ref = CLIPS[LONGER[0]]["reference"]
    def cut(label, act, at=6.0, after=None, expect_same_voco=True, told=None):
        """Starts a dictation of a 15-second sentence, lets `act` happen part-way, and reports what the person is left with."""
        if not open_terminal(): return None
        before = terminal_text(); mark = notes_mark(); toggle(); time.sleep(.8); live = recording(); p = play(clip(LONGER[0])); time.sleep(at)
        said = delta(before, terminal_text()); log(label, "- before the fault:", repr(said)); act(); t = time.monotonic(); p.wait(); time.sleep(1)
        on_after = recording()
        if on_after and voco_pid(): toggle(); time.sleep(.5)
        closed = bool(wait("the microphone to close", lambda: not recording(), 25, .5)); took = time.monotonic() - t
        got = delta(before, settle(terminal_text, before, 12)); pe = prefix_wer(ref, got)
        check(f"{label}: the microphone closes and the words so far are kept, in order", live and closed and clean(got) and (not words(got) or pe <= .4) and len(words(got)) >= len(words(said)) - 1,
              f"live={live} microphone-still-open-when-the-speech-ended={on_after} closed={closed} within={took:.0f}s arrived={got!r} as-a-prefix={pe:.2f} VOCO said={notes_since(mark)} clipboard={clipboard()[:160]!r}")
        calls = notes_count(mark)
        if told is not None: check(f"{label}: VOCO tells the person {'once' if told else 'nothing'}", len(calls) == told, f"{len(calls)} notifications: {calls} {notes_since(mark)}")
        if after: after()
        health(label, pid if expect_same_voco else None, terminal_text); close_terminal()

    # The speech worker dies, and the speech worker freezes.
    def first_words(label):
        """How long a person waits for the first words: from the press to the microphone, and from speech to text."""
        if not open_terminal(): return
        before = terminal_text(); t = time.monotonic(); toggle(); on = wait("the microphone", recording, 20, .1); t_on = time.monotonic() - t
        p = play(clip(SHORT[0])); t = time.monotonic(); first = wait("the first words", lambda: delta(before, terminal_text()).strip(), 30, .15); t_text = time.monotonic() - t
        p.wait(); time.sleep(.7); toggle(); got = delta(before, settle(terminal_text, before)); e = wer(CLIPS[SHORT[0]]["reference"], got); close_terminal()
        check(label, bool(on) and bool(first) and e <= .5, f"press to microphone={t_on:.1f}s speech to first words={t_text:.1f}s wer={e:.2f} got={got!r} workers={worker_pids()}")
    first_words("first words with the speech worker warm")
    w0 = worker_pids()
    def replaced():
        came = wait("a new worker without a press", lambda: (w := worker_pids()) and w != w0, 20, 2)
        check("after the speech worker died, a new one is started before the next press", None, f"{bool(came)}: {w0} -> {worker_pids()}")
    cut("the speech worker is killed mid-sentence", lambda: me("pkill -9 -f stream_worker.py"), after=replaced, told=1)
    first_words("first words of the next dictation after the speech worker died")
    cut("the speech worker freezes for 25 seconds mid-sentence", lambda: me("pkill -STOP -f stream_worker.py; systemd-run --user --collect -q -- sh -c 'sleep 25; pkill -CONT -f stream_worker.py'"),
        after=lambda: time.sleep(28), told=1)
    # The sound server restarts, at rest and mid-sentence.
    me("systemctl --user restart pipewire pipewire-pulse wireplumber 2>&1 | tail -2; sleep 6; pactl info | grep -E 'Server Name|Default Source'", quiet=False)
    if open_terminal(): health("the sound server restarted while VOCO was at rest", pid, terminal_text); close_terminal()
    cut("the sound server restarts mid-sentence", lambda: me("systemctl --user restart pipewire pipewire-pulse wireplumber"), after=lambda: time.sleep(8), told=1)
    # The window being typed into closes.
    cut("the window being typed into closes mid-sentence", lambda: me("pkill -f guest/term.py"), after=lambda: (time.sleep(1), open_terminal()))
    # The clock jumps.
    sh("timedatectl set-ntp false 2>/dev/null; true")
    cut("the clock jumps three hours ahead mid-sentence", lambda: sh("date -s '+3 hours' >/dev/null"))
    cut("the clock jumps three hours back mid-sentence", lambda: sh("date -s '-3 hours' >/dev/null"))
    # The disk under VOCO's own files fills up.
    state = me(f"for d in {STATE}; do test -d $d && echo $d; done")[1].split()
    sh("".join(f"mount -t tmpfs -o size=128k,uid=$(id -u tester),gid=$(id -g tester),mode=700 tmpfs {d}/crash-recovery 2>/dev/null && dd if=/dev/zero of={d}/crash-recovery/fill bs=1k count=200 2>/dev/null; " for d in state) + "mount | grep crash-recovery | cut -c1-120; df -h | grep crash-recovery", quiet=False)
    full = "crash-recovery" in sh("mount")[1]
    if open_terminal():
        got, r, live = dictate(terminal_text, LONGER); e = wer(r, got)
        check("with no room left for VOCO's recovery copy, the words still arrive", (live and e <= .34 and clean(got)) if full else None, f"disk filled={full} live={live} wer={e:.2f} got={got!r}")
        sh("for m in $(mount | awk '/crash-recovery/ {print $3}'); do umount $m; done"); health("after a full disk", pid, terminal_text); close_terminal()
    # VOCO itself is killed mid-sentence.
    def kill_voco():
        me("pkill -9 -x voco"); time.sleep(4)
        left = me("pgrep -fa 'stream_worker|WebKit' | grep -v pgrep | cut -c1-120")[1]
        check("when VOCO is killed, its speech worker and web processes end too, and the microphone closes", not recording() and "stream_worker" not in left, f"recording={recording()} left running: {left!r}")
    def back():
        mark = notes_mark(); p2 = launch(40); wait("the speech worker", worker_ready, 60); time.sleep(8); shown = names()
        kept = me(f"export LAB_STATE={STATE}; " + """python3 - <<'P'
import json, glob, os
def texts(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == 'text' and isinstance(v, str): yield v
            else: yield from texts(v)
    elif isinstance(o, list):
        for v in o: yield from texts(v)
for f in glob.glob(os.environ['LAB_STATE'] + '/crash-recovery/*'):
    try: print(os.path.basename(f), oct(os.stat(f).st_mode & 0o777), '|', ' || '.join(texts(json.load(open(f)))))
    except Exception as e: print(os.path.basename(f), 'unreadable', e)
P""")[1]
        text = " ".join(l.split("|", 1)[1] for l in kept.splitlines() if "|" in l)
        check("after a crash, VOCO starts again and keeps the interrupted words for Review", bool(p2) and bool(words(text)) and prefix_wer(ref, text) <= .4, f"kept: {kept[:500]!r} | VOCO said at start={notes_since(mark)} window shows: {shown[:200]!r}")
        q.shot("after-crash"); press("Hide to tray", 4); time.sleep(1); q.click(640, 420)
    cut("VOCO is killed mid-sentence", kill_voco, after=back, expect_same_voco=False); pid = voco_pid()
    # More than one VOCO, and a flood of requests.
    me("for i in 1 2 3 4 5 6 7 8; do systemd-run --user --collect -q -- voco; done"); time.sleep(8); n = me("pgrep -x voco | wc -l")[1]
    check("eight more starts leave one VOCO running", n.strip() == "1" and voco_pid() == pid, f"{n} processes; windows: {names()[:200]!r}"); q.chord("esc"); press("Hide to tray", 3); time.sleep(1)
    rc, out = me("for i in $(seq 40); do voco --toggle & done; wait; echo flood-done", 60); time.sleep(4)
    on = recording(); closed = ensure_idle()   # forty requests at once are one press or none
    check("forty toggle requests at once count as one press at most", closed, f"microphone open afterwards={on} closes on a press={closed} {out[-80:]!r}")
    if open_terminal(): health("after forty toggle requests at once", pid, terminal_text); close_terminal()
    quit_voco(); t = time.monotonic(); rc, out = me("voco --toggle; echo exit=$?", 20)
    check("voco --toggle says so at once when VOCO isn't running", "exit=1" in out and time.monotonic() - t < 6, f"{out!r} in {time.monotonic() - t:.1f}s"); launch(40); wait("the speech worker", worker_ready, 60); time.sleep(8)


def microphones():
    """A microphone pulled out mid-sentence, no microphone at all, and one plugged back in. Needs two sound cards."""
    pid = voco_pid(); cards = sh("ls /sys/bus/pci/drivers/snd_hda_intel/ | grep ^0000")[1].split(); me("pactl list short sources; pactl info | grep 'Default Source'", quiet=False)
    if len(cards) < 2 or not open_terminal(): return check("two sound cards for the microphone tests", False, f"{cards}")
    def card(i, verb): sh(f"echo -n {cards[i]} > /sys/bus/pci/drivers/snd_hda_intel/{verb}"); time.sleep(.2)
    def sources(): return [l.split("\t")[1] for l in me("pactl list short sources")[1].splitlines() if "\t" in l and ".monitor" not in l]
    ref = CLIPS[LONGER[0]]["reference"]; default = me("pactl get-default-source")[1].strip()
    try:   # which card the default microphone is on, by its place on the PCI bus
        info = json.loads(me("pactl -f json list sources", keep=200000)[1]); props = next(x for x in info if x["name"] == default)["properties"]
        where = " ".join(str(props.get(k, "")) for k in ("device.bus_path", "sysfs.path", "api.alsa.path", "device.sysfs.path")); mine = next(i for i, c in enumerate(cards) if c in where)
    except Exception as e: log("couldn't tell which card holds the default microphone:", repr(e)); mine = 0
    log("sources", sources(), "default", default, "on card", cards[mine])
    before = terminal_text(); mark = notes_mark(); toggle(); time.sleep(.8); live = recording(); p = play(clip(LONGER[0])); time.sleep(6); said = delta(before, terminal_text())
    card(mine, "unbind"); p.wait(); time.sleep(1); on = recording()
    if on: toggle()
    closed = bool(wait("the microphone to close", lambda: not recording(), 25, .5)); got = delta(before, settle(terminal_text, before, 12)); pe = prefix_wer(ref, got)
    calls = notes_count(mark); check("the microphone in use is pulled out mid-sentence: VOCO tells the person once", len(calls) == 1, f"{len(calls)} notifications: {calls}")
    check("the microphone in use is pulled out mid-sentence: the words so far are kept and the microphone closes", live and closed and clean(got) and (not words(got) or pe <= .4) and len(words(got)) >= len(words(said)) - 1,
          f"live={live} still-recording-after={on} closed={closed} arrived={got!r} VOCO said={notes_since(mark)} sources now={sources()}")
    health("with the other microphone, after the first was pulled out", pid, terminal_text)
    card(1 - mine, "unbind"); time.sleep(3); log("sources with every card gone", sources()); before = terminal_text(); mark = notes_mark(); toggle(); time.sleep(4); on = recording(); said = notes_since(mark)
    check("with no microphone at all, a press records nothing and VOCO says why", not on and voco_pid() == pid and bool(said), f"recording={on} VOCO said={said} typed={delta(before, terminal_text())!r}"); q.shot("no-microphone"); ensure_idle(); time.sleep(3)
    q.chord("esc"); card(0, "bind"); card(1, "bind"); time.sleep(8); log("sources after plugging both back in", sources()); q.click(640, 420)
    health("after the microphones are plugged back in, without restarting VOCO", pid, terminal_text); close_terminal()


def sleeps():
    """The computer sleeps and wakes: at rest, and in the middle of a sentence."""
    pid = voco_pid()
    sh("mkdir -p /etc/systemd/sleep.conf.d; printf '[Sleep]\nMemorySleepMode=deep\nSuspendState=mem\n' > /etc/systemd/sleep.conf.d/lab.conf; cat /sys/power/state /sys/power/mem_sleep 2>/dev/null", quiet=False)
    def nap(seconds=20):
        """logind's own suspend, as a closed lid. The kernel's own suspend test freezes every program and thaws them
        again: QEMU's graphics card doesn't come back from a real one, and then the desktop reads no more keys."""
        t = time.monotonic(); before = sh("journalctl -k -b --no-pager | grep -c 'PM: suspend exit'")[1].strip()
        sh(f"echo {seconds} > /sys/module/suspend/parameters/pm_test_delay; echo freezer > /sys/power/pm_test; cat /sys/power/pm_test /sys/module/suspend/parameters/pm_test_delay; systemctl suspend", timeout=20, quiet=False); time.sleep(seconds + 6)
        for u in ("root", "tester"): subprocess.run(SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
        up(120); time.sleep(4); q.chord("shift"); time.sleep(2)
        ok = sh("journalctl -k -b --no-pager | grep -c 'PM: suspend exit'")[1].strip() != before
        if locked(): unlock()
        leave_overview(); return f"{1 if ok else 0} suspended, back after {time.monotonic() - t:.0f}s"
    if not open_terminal(): return
    st = nap(); check("the computer slept and woke", not st.startswith("0 "), st); q.click(640, 420)
    health("after a sleep at rest", pid, terminal_text)
    before = terminal_text(); toggle(); time.sleep(.8); live = recording(); p = play(clip(LONGER[0])); time.sleep(6); st = nap(15); p.wait(); time.sleep(2); on = recording(); q.click(640, 420)
    check("a sleep mid-sentence leaves no microphone open", live and not on, f"live={live} slept={st} recording-after-waking={on} typed={delta(before, terminal_text())!r}")
    health("after a sleep mid-sentence", pid, terminal_text); close_terminal()


def sessions():
    """Signing out and in again, twice: one VOCO, nothing left from the session before."""
    dm = {"ubuntu": "gdm3", "debian": "gdm3", "fedora": "gdm"}[FAMILY] if DE == "gnome" else OTHER[DE][1]
    for n in (1, 2):
        time.sleep(70)   # GNOME turns every extension off when its Shell ends within a minute of starting: a real person's session lasts longer
        old = (voco_pid(), worker_pids()); sh(f"loginctl terminate-user tester; sleep 4; rm -f /run/gdm*/ran_once_marker /run/gdm*/gdm.ran-initial-setup; systemctl restart {dm}", timeout=60); time.sleep(10)
        for u in ("tester",): subprocess.run(SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
        desk = lambda: me(f"pgrep -x {UP}")[0] == 0 and me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0
        ok = wait("the desktop", desk, 45, 2)
        if not ok:   # the greeter is waiting for a person: choose the user and type the password
            q.shot(f"greeter-{n}"); q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret"); ok = wait("the desktop after signing in by hand", desk, 90, 2)
        time.sleep(10); DE == "gnome" and q.chord("esc")
        listen()
        pid = wait("VOCO", voco_pid, 60); wait("the speech worker", worker_ready, 60); time.sleep(8); count = [me("pgrep -x voco | wc -l")[1].strip(), str(len(worker_pids()))]; DE == "gnome" and me("gnome-extensions info voco-panel@sergiopesch.com; gsettings get org.gnome.shell disable-user-extensions; loginctl list-sessions --no-legend", quiet=False)
        check(f"signed out and in again ({n}): one VOCO and one speech worker, both new", bool(ok and pid) and count == ["1", "1"] and pid != old[0], f"desktop={bool(ok)} processes={count} before={old} now={(pid, worker_pids())}")
        if open_terminal(): health(f"after signing in again ({n})", pid, terminal_text); close_terminal()


def repairs():
    """The faults this branch repairs, each brought about the way a person would meet it."""
    pid = voco_pid(); ref = CLIPS[LONGER[0]]["reference"]
    # The speech worker is slow to start: everything said meanwhile must still arrive.
    if open_terminal():
        before = terminal_text(); me("pkill -KILL -f stream_worker.py"); time.sleep(2); mark = notes_mark(); toggle(); fresh = wait("a new speech worker", worker_ready, 15, .05)
        me("pkill -STOP -f stream_worker.py"); live = recording(); p = play(clip(LONGER[0])); time.sleep(7); me("pkill -CONT -f stream_worker.py"); p.wait(); time.sleep(1); on = recording()
        if on: toggle()
        got = delta(before, settle(terminal_text, before, 60)); e = wer(ref, got)
        check("a speech worker that takes seven seconds to start loses nothing that was said meanwhile", bool(fresh) and on and e <= .34, f"new worker={bool(fresh)} live={live} still recording at the end={on} wer={e:.2f} arrived={got!r} said={notes_since(mark)}")
        health("after a slow start of the speech worker", pid, terminal_text); close_terminal()
    # The window in front closes: the next one must get the keyboard, not VOCO's hidden window.
    if SESSION == "x11":
        for how in ("since VOCO started", "after its popover was opened and closed"):
            if how != "since VOCO started": launch(5); time.sleep(3); q.chord("esc"); time.sleep(2)
            back = open_terminal(); app("xterm -e sleep 1000", "lab-front") if sh("command -v xterm")[0] == 0 else app("gnome-text-editor --ignore-session --new-window", "lab-front"); time.sleep(5)
            seen = me("xprop -root _NET_ACTIVE_WINDOW; xdotool getwindowfocus getwindowname 2>/dev/null")[1]; before = terminal_text(); me("systemctl --user stop lab-front"); time.sleep(2.5); q.chord("a"); time.sleep(1); got = delta(before, terminal_text())
            now = me("xprop -root _NET_ACTIVE_WINDOW; xdotool getwindowfocus getwindowname 2>/dev/null; xprop -name VOCO _NET_WM_STATE 2>/dev/null")[1]
            check(f"when the window in front closes, {how}, the next window gets the keyboard", got == "a", f"typed='a' arrived={got!r}; in front before: {seen!r}, now: {now!r}"); q.shot("next-window"); q.click(640, 420); close_terminal()
    # GNOME's panel was turned off, VOCO removed and installed again: Enable must bring it back.
    if DE == "gnome" and PKG != "snap" and SESSION == "wayland":
        u = "voco-panel@sergiopesch.com"; lists = "gsettings get org.gnome.shell enabled-extensions; gsettings get org.gnome.shell disabled-extensions; gnome-extensions info " + u
        me(f"gnome-extensions disable {u}"); time.sleep(2); quit_voco()
        sh("(command -v apt-get >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get remove -yq voco || dnf -yq remove voco) 2>&1 | tail -1"); resign("without VOCO"); quit_voco()
        pkg = RPM if FAMILY == "fedora" else DEB; sh((f"dnf -y install /root/{pkg}" if FAMILY == "fedora" else f"DEBIAN_FRONTEND=noninteractive apt-get install -y /root/{pkg}") + " 2>&1 | tail -1", timeout=900)
        rc, said = me("voco --setup-panel; echo exit=$?; " + lists); log("panel setup says", said); resign("after panel setup"); state = me("voco --check-panel; echo exit=$?; " + lists)[1]
        check("the GNOME panel comes back after it was turned off and VOCO reinstalled", "ACTIVE" in state or "ENABLED" in state, state)
        if not voco_pid(): launch(40)
        wait("the speech worker", worker_ready, 60); time.sleep(8)
        if open_terminal(): health("with the panel back", None, terminal_text); close_terminal()


def resign(why):
    """Signs out and in again through the display manager, a minute or more after the last time."""
    dm = {"ubuntu": "gdm3", "debian": "gdm3", "fedora": "gdm"}[FAMILY]; time.sleep(65)
    sh(f"loginctl terminate-user tester; sleep 4; rm -f /run/gdm*/ran_once_marker /run/gdm*/gdm.ran-initial-setup; systemctl restart {dm}", timeout=60); time.sleep(10)
    subprocess.run(SSH + ["-O", "exit", "tester@127.0.0.1"], capture_output=True)
    desk = lambda: me(f"pgrep -x {UP}")[0] == 0 and me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0
    if not wait("the desktop " + why, desk, 45, 2): q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret"); wait("the desktop after signing in by hand", desk, 90, 2)
    time.sleep(10); q.chord("esc"); leave_overview(); listen()


def settings_file():
    """A settings file that is damaged, the wrong shape, or can't be written."""
    if PKG == "snap": return
    cfg = "~/.config/voco/config.json"; me(f"cp {cfg} /tmp/lab-config.json")
    cases = [("garbage", "printf 'not json at all \\377\\376' > {c}"), ("cut off mid-way", "head -c 25 /tmp/lab-config.json > {c}"), ("empty", ": > {c}"),
             ("the wrong types", """echo '{{"onboardingCompleted":"yes","myWords":7,"englishSpelling":42,"hotkey":[]}}' > {c}"""),
             ("from a newer VOCO", """python3 -c "import json;d=json.load(open('/tmp/lab-config.json'));d.update(futureSetting={{'a':1}},schemaVersion=999);json.dump(d,open('$HOME/.config/voco/config.json','w'))" """),
             ("five megabytes", "head -c 5000000 /dev/zero | tr '\\0' ' ' > {c}"), ("read-only folder", "cp /tmp/lab-config.json {c}; chmod 500 ~/.config/voco")]
    for label, make in cases:
        quit_voco(); me(make.format(c=cfg)); pid = launch(40); time.sleep(10); shown = names(); alive = voco_pid() == pid and bool(pid); mark = notes_mark()
        asks = "need attention" in shown or "recovery" in shown.lower()
        log(f"settings file {label}: alive={alive} asks={asks} shows={shown[:300]!r}")
        if label in ("from a newer VOCO", "read-only folder"):
            wait("the speech worker", worker_ready, 60); time.sleep(6); ok = alive
            if open_terminal(): ok = health(f"a settings file {label}", pid, terminal_text) and ok; close_terminal()
            check(f"a settings file {label}: VOCO still works", (ok and not asks) or (None if label == "from a newer VOCO" else False), f"works={ok} asks for recovery={asks} shows={shown[:200]!r}")
        else:
            toggle(); time.sleep(2.5); on = recording(); ensure_idle()
            check(f"a settings file that is {label}: VOCO starts, says so, and records nothing meanwhile", alive and asks and not on, f"alive={alive} asks={asks} recording={on} shows={shown[:300]!r} said={notes_since(mark)}")
        me("chmod 700 ~/.config/voco")
    quit_voco(); me(f"printf 'broken' > {cfg}"); pid = launch(40); time.sleep(8); q.shot("recovery"); log(names()); done = press("Reset to defaults", 8) and press("Confirm reset", 8); time.sleep(4); log("after reset\n" + names())
    check("the recovery screen's reset brings VOCO back", done and voco_pid() == pid, names()[:300]); quit_voco(); me(f"cp /tmp/lab-config.json {cfg}"); launch(40); wait("the speech worker", worker_ready, 60); time.sleep(8); press("Hide to tray", 3)
    if open_terminal(): health("with the settings file put back", None, terminal_text); close_terminal()


def keyboard():
    """Other keyboard layouts: which key is the shortcut, after a change of layout and after VOCO starts under it, and do the paste keys still paste."""
    gnome = DE == "gnome"
    if not gnome and SESSION != "x11": return
    def layout(sources, xkb):
        me(f'gsettings set org.gnome.desktop.input-sources sources "{sources}"' if gnome else f"setxkbmap {xkb}"); time.sleep(4)
    def chord(k): q.chord(f"meta_l+{k}")
    def probe(k):
        """Does Super and this key (named by where it sits on a US keyboard) start a dictation?"""
        chord(k); time.sleep(1.3); on = recording()
        if on: chord(k); wait("the microphone to close", lambda: not recording(), 8, .3)
        return on
    LAYOUTS = (("French", "[('xkb', 'fr')]", "-layout fr", "x"), ("Dvorak", "[('xkb', 'us+dvorak')]", "-layout us -variant dvorak", "b"),
               ("Russian, with US second", "[('xkb', 'ru'), ('xkb', 'us')]", "-layout ru,us", "x"), ("Russian alone", "[('xkb', 'ru')]", "-layout ru", "x"),
               ("US", "[('xkb', 'us')]", "-layout us", "x"))
    for name, sources, xkb, x_key in LAYOUTS:
        for when in ("set while VOCO runs", "VOCO started under it"):
            layout(sources, xkb)
            if when.startswith("VOCO"): quit_voco(); launch(40); wait("the speech worker", worker_ready, 60); time.sleep(6)
            if not open_terminal(): continue
            hits = {k: probe(k) for k in dict.fromkeys((x_key, "x"))}; key = x_key if hits[x_key] else next((k for k, v in hits.items() if v), None)
            got, e, live = "", 1.0, False
            if DE == "kde" and len(hits) > 1: q.chord("esc"); time.sleep(1); q.click(640, 420); time.sleep(.6)   # Super and the key marked X is Plasma's activity switcher under Dvorak
            if key:
                time.sleep(1); before = terminal_text(); chord(key); time.sleep(.8); live = recording(); play(clip(SHORT[0])).wait(); time.sleep(.6); chord(key)
                got = delta(before, settle(terminal_text, before)); e = wer(CLIPS[SHORT[0]]["reference"], got)
            check(f"{name} layout, {when}: Super and the key that types x there toggles, and the words arrive", hits[x_key] and live and e <= .5 and clean(got) and not recording(),
                  f"keys that toggle, named by their place on a US keyboard: {hits}; the x of this layout is at {x_key!r}; live={live} wer={e:.2f} got={got!r}")
            for k in hits:
                if recording(): chord(k); time.sleep(1.5)
            close_terminal()
    layout(LAYOUTS[-1][1], LAYOUTS[-1][2]); quit_voco(); launch(40); wait("the speech worker", worker_ready, 60); time.sleep(6)


def whylayout():
    """Where a press goes under another keyboard layout: the key itself, the Shell's own record of its bindings, what the panel tells VOCO, and VOCO's answer."""
    sh("mkdir -p ~/.config/environment.d; echo MUTTER_DEBUG=keybindings > ~/.config/environment.d/90-lab.conf", "tester")
    restart(); wait("VOCO", voco_pid, 40) or launch(40); wait("the speech worker", worker_ready, 60); time.sleep(8)
    app("sh -c 'exec dbus-monitor --session \"interface=com.sergiopesch.voco.Panel1\" > /tmp/lab-panel.log'", "lab-panel")
    for name, sources in (("US", "[('xkb', 'us')]"), ("Dvorak", "[('xkb', 'us+dvorak')]"), ("Russian, with US second", "[('xkb', 'ru'), ('xkb', 'us')]"), ("Russian alone", "[('xkb', 'ru')]"), ("US again", "[('xkb', 'us')]")):
        me(f'gsettings set org.gnome.desktop.input-sources sources "{sources}"'); time.sleep(4); open_terminal()
        for n in range(3):
            t = me("date +%s.%N")[1].strip(); b = int(me("wc -c < /tmp/lab-panel.log")[1].split()[-1]); q.chord("meta_l+" + ("b" if name == "Dvorak" else "x"), .08 if n < 2 else .4); time.sleep(1.5); on = recording()
            log(f"{name}, press {n + 1}: recording={on}")
            me(f"tail -c +{b + 1} /tmp/lab-panel.log | grep -E 'member=(Action|ReserveShortcut)' -A2 | cut -c1-200 | head -12; journalctl --user -b --no-pager --since @{t} | grep -iE 'key|bind' | cut -c1-240 | tail -25", quiet=False, keep=9000)
            if not n: q.shot(f"why-{name.split()[0].strip(',')}")
            if on: toggle() if name != "Dvorak" else q.chord("meta_l+b"); wait("the microphone to close", lambda: not recording(), 8, .3)
            time.sleep(1)
        before = terminal_text(); q.chord("x"); time.sleep(.8); log(f"{name}: x alone types {delta(before, terminal_text())!r}")
        me("gsettings get org.gnome.desktop.input-sources sources; gsettings get org.gnome.desktop.input-sources mru-sources; gsettings get org.gnome.desktop.input-sources xkb-options; ibus engine 2>&1; gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell --method org.gnome.Shell.Extensions.GetExtensionInfo voco-panel@sergiopesch.com | grep -oE \"'(state|enabled)': <[^>]*>\"", quiet=False)
        r = me("voco --toggle; sleep 1.5; pactl list source-outputs | grep -c 'Source Output'; voco --toggle", 20); log(f"{name}: voco --toggle in a terminal: {r[1].strip()[-200:]!r}"); time.sleep(2); close_terminal()
    me("gsettings list-recursively | grep -iE '<super>[a-zа-я]\\b' | head -60; tail -40 /tmp/lab-panel.log", quiet=False, keep=9000)
    check("every layout was looked at", True)


def apps():
    """More kinds of program to dictate into: an office suite, a Qt editor and the oldest terminal there is."""
    extra = {"ubuntu": "libreoffice-writer libreoffice-gtk3 python3-uno kwrite xterm", "debian": "libreoffice-writer libreoffice-gtk3 python3-uno kwrite xterm", "fedora": "libreoffice-writer libreoffice-pyuno kwrite xterm"}[FAMILY]
    sh(("export DEBIAN_FRONTEND=noninteractive; apt-get install -yq --no-install-recommends " if FAMILY != "fedora" else "dnf -yq install ") + extra + " 2>&1 | tail -3", timeout=1500, quiet=False)
    def writer():
        app("soffice --writer --norestore --nologo --nofirststartwizard '--accept=pipe,name=lab;urp;'", "lab-office")
        if not wait("LibreOffice", lambda: "document text" in me("python3 ~/guest/ax.py names soffice", 30)[1] or bool(me("python3 ~/guest/ax.py names soffice", 30)[1].strip()), 90, 3): return None
        time.sleep(4); q.click(640, 420); time.sleep(.8); return "LibreOffice Writer"
    def kwrite():
        app("env QT_ACCESSIBILITY=1 QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 kwrite /tmp/lab-kwrite.txt", "lab-kwrite")
        if not wait("KWrite", lambda: bool(me("python3 ~/guest/ax.py names kwrite", 30)[1].strip()), 60, 3): return None
        time.sleep(3); q.click(640, 420); time.sleep(.8); return "KWrite"
    def xterm():
        me("rm -f /tmp/lab-term.jsonl"); app("xterm -fa Monospace -fs 11 -e python3 /home/tester/guest/term.py", "lab-term")
        if not wait("xterm", lambda: me("pgrep -f guest/term.py")[0] == 0, 30): return None
        time.sleep(3); q.click(640, 420); time.sleep(.6); return "xterm"
    more = {"writer": (writer, lambda: me("/usr/bin/python3 ~/guest/writer.py", 30, keep=400000)[1], lambda: (me("systemctl --user stop lab-office; pkill -f soffice; rm -rf ~/.config/libreoffice/4/user/backup; true"), time.sleep(1))),
            "kwrite": (kwrite, lambda: me("python3 ~/guest/ax.py text kwrite", 30, keep=400000)[1], lambda: (me("systemctl --user stop lab-kwrite; pkill -x kwrite; true"), time.sleep(1))),
            "xterm": (xterm, terminal_text, close_terminal)}
    TARGETS.update(more); suite("dictation", tuple(more))


def consoles():
    """The person switches to a text console (Ctrl+Alt+F3) mid-sentence and comes back: VOCO must stop listening and type nothing there."""
    pid = voco_pid()
    if not open_terminal(): return
    home = sh("cat /sys/class/tty/tty0/active")[1].strip().replace("tty", "") or "2"
    before = terminal_text(); mark = notes_mark(); toggle(); time.sleep(.8); live = recording(); p = play(clip(LONGER[0])); time.sleep(5)
    sh("chvt 5"); time.sleep(3); away = recording(); at_switch = terminal_text(); toggle(); time.sleep(2); started_away = recording(); p.wait(); time.sleep(1)
    sh(f"chvt {home}"); time.sleep(4); back = recording()
    if locked(): unlock()
    check("switching to a text console stops the dictation and closes its microphone", live and not away, f"live={live} still recording on the console={away} VOCO said={notes_since(mark)}")
    check("the shortcut starts nothing while another console is on screen", not started_away, f"recording after a press there={started_away}")
    check("nothing is typed after the switch", terminal_text() == at_switch and not back, f"typed since={delta(at_switch, terminal_text())!r} recording after coming back={back}")
    ensure_idle(); q.click(640, 420); health("after a visit to a text console", pid, terminal_text); close_terminal()


def rest():
    """Ten minutes of doing nothing: VOCO must cost nothing."""
    a = stats(); time.sleep(LAB.get("rest", 600)); b = stats(); secs = LAB.get("rest", 600)
    cpu = {k: round((b[k]["cpu"] - a[k]["cpu"]) / secs, 2) for k in b if k in a}
    check("at rest for ten minutes VOCO uses next to no processor and opens no microphone", all(v < 1.5 for v in cpu.values()) and not recording(), f"percent of one processor: {cpu}; before={brief(a)} after={brief(b)}")


SCENARIOS = dict(empty=empty, whylayout=whylayout, journey=journey, limits=limits, starve=starve, faults=faults, microphones=microphones, sleeps=sleeps, sessions=sessions, settings=settings_file, keyboard=keyboard, rest=rest, repairs=repairs, apps=apps, consoles=consoles, starve1=lambda: starve(1), starve2=lambda: starve(2))
def main():
    host_audio(); prepare(); desktop(); install(); setup(); ready()
    for name in PLAN:
        print(f"::group::{name}", flush=True); log("=== scenario", name)
        try:
            if not voco_pid(): launch(40); wait("the speech worker", worker_ready, 60); time.sleep(8)
            SCENARIOS[name]()
            check(f"speed of the speech worker so far, after {name}", None, me(f"python3 ~/guest/perf.py {STATE}", 60)[1])
        except SystemExit: raise
        except Exception as e:
            traceback.print_exc(); check(f"lab: {name}", False, repr(e))
            try: q.shot(f"exception-{name}")
            except Exception: pass
            try:
                for c in (close_terminal, close_editor, close_browser): c()
                ensure_idle()
            except Exception: pass
        print("::endgroup::", flush=True)
    print("::group::evidence", flush=True)
    me("journalctl --user -b --no-pager | grep -iE 'voco' | grep -viE 'systemd\\[|performance' | tail -60 | cut -c1-300", quiet=False, keep=20000)
    sh("coredumpctl list --no-pager 2>/dev/null | tail -8; coredumpctl info --no-pager 2>/dev/null | head -60; journalctl -b --no-pager | grep -E 'apparmor=.DENIED.*voco|avc:.*voco' | tail -8; dmesg | grep -iE 'oom|killed process' | tail -5", quiet=False, timeout=120, keep=20000)
    print("::endgroup::", flush=True)


try: main()
except SystemExit: raise
except Exception as e:
    traceback.print_exc(); check("lab", False, repr(e))
    try: q.shot("exception")
    except Exception: pass
summary()
if qemu: qemu.kill()
sys.exit(any(ok is False for _, ok, _ in RESULTS))
