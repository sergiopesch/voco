"""The lab's library. One distribution's own cloud image under KVM, its desktop, and VOCO from a real package;
then the hands, voice and eyes a scenario needs: QEMU's keyboard and pointer, an emulated sound card whose
microphone plays recorded speech, and text read back from real apps. Temporary: never on master. See lab/README.md."""
import base64, json, os, re, shlex, socket, subprocess, sys, time, urllib.request
from pathlib import Path

LAB = json.loads(os.environ["LAB"])
D, SESSION, DE = LAB["distro"], LAB.get("session", "wayland"), LAB.get("desktop", "gnome")
PKG = LAB.get("package", "branch")            # branch | released | snap-store | snap-branch | none
SNAP = PKG.startswith("snap")
REPO = Path(__file__).resolve().parent.parent
W = Path("/tmp/labvm"); W.mkdir(exist_ok=True)
RESULTS, T0, q, qemu = [], time.monotonic(), None, None
FAMILY = "fedora" if D.startswith("fedora") else "debian" if D.startswith("debian") else "ubuntu"
CLIPS = {c["id"]: c for c in json.load(open(REPO / "tests/fixtures/speech/manifest.json"))["fixtures"]}
SPEECH = REPO / "tests/fixtures/speech"
VERSION = json.load(open(REPO / "package.json"))["version"]
SHORT, LONGER, LONG = ["84-121123-0000"], ["1462-170138-0000"], [i for i in CLIPS][1:6]
CONFIG_DIR = "~/snap/voco/current/.config/voco" if SNAP else "~/.config/voco"
STATE_DIR = "~/snap/voco/current/.local/state/voco" if SNAP else "~/.local/state/voco"
ENTRY = "/var/lib/snapd/desktop/applications/voco_voco.desktop" if SNAP else "/usr/share/applications/VOCO.desktop"
SEED = {"onboardingCompleted": True, "englishSpelling": "british"}
LOGLEVEL = LAB.get("log", "info")


def log(*a): print(f"[{time.monotonic() - T0:7.1f}]", *a, flush=True)
def group(t): print(f"::group::{t}", flush=True)
def end(): print("::endgroup::", flush=True)
def check(name, ok, detail=""):
    """Records one result. ok: True passes, False fails the job, None is a note."""
    RESULTS.append((name, ok, str(detail)))
    log("PASS" if ok else "FAIL" if ok is False else "NOTE", name, "|", str(detail)[:1500])
    return ok
def note(name, detail=""): return check(name, None, detail)


# ── The virtual computer ────────────────────────────────────────────────
def image():
    if D == "ubuntu2404": return "https://cloud-images.ubuntu.com/releases/24.04/release/ubuntu-24.04-server-cloudimg-amd64.img"
    if D == "ubuntu2604": return "https://cloud-images.ubuntu.com/releases/26.04/release/ubuntu-26.04-server-cloudimg-amd64.img"
    if D == "debian13": return "https://cloud.debian.org/images/cloud/trixie/latest/debian-13-generic-amd64.qcow2"
    base = "https://dl.fedoraproject.org/pub/fedora/linux/releases/44/Cloud/x86_64/images/"
    page = urllib.request.urlopen(base, timeout=60).read().decode()
    return base + re.search(r'Fedora-Cloud-Base-Generic[^"<>]*?\.qcow2', page)[0]


def boot():
    """Starts the computer. LAB's cpus and ram size it (4 and 9G), as a person's laptop would differ; LAB's cpu is
    QEMU's processor model (the runner's own by default; "host,-avx2" is one without AVX2, which VOCO must refuse)."""
    global qemu
    (W / "qmp").unlink(missing_ok=True)
    pa = "server=unix:/tmp/labpulse.sock,in.latency=40000,timer-period=5000"
    qemu = subprocess.Popen(["qemu-system-x86_64", "-machine", "q35", "-accel", "kvm", "-cpu", str(LAB.get("cpu", "host")), "-smp", str(LAB.get("cpus", 4)), "-m", str(LAB.get("ram", "9G")),
        "-drive", f"file={W}/disk.qcow2,if=virtio,cache=unsafe", "-drive", f"file={W}/seed.img,if=virtio,format=raw",
        "-netdev", "user,id=n,hostfwd=tcp:127.0.0.1:2222-:22", "-device", "virtio-net-pci,netdev=n",
        "-vga", "none", "-device", "virtio-vga,xres=1280,yres=800", "-display", "none",
        "-device", "qemu-xhci,id=xhci", "-device", "usb-kbd", "-device", "usb-tablet",
        "-audiodev", f"pa,id=a,in.name=labmic.monitor,out.name=labout,{pa}",
        # A second microphone that isn't plugged in yet: q.plug_usb_mic() adds a USB sound card that hears labmic2.
        "-audiodev", f"pa,id=b,in.name=labmic2.monitor,out.name=labout,{pa}",
        "-device", "intel-hda", "-device", "hda-micro,audiodev=a",
        "-qmp", f"unix:{W}/qmp,server,nowait", "-serial", f"file:{W}/serial.log"], stderr=open(W / "qemu.log", "a"))


SSH = ["ssh", "-i", f"{W}/key", "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=5",
       "-o", "ControlMaster=auto", "-o", f"ControlPath={W}/cm-%r", "-o", "ControlPersist=900", "-o", "ServerAliveInterval=4", "-o", "ServerAliveCountMax=3"]
SCP = ["scp", "-q", "-r", *[x if x != "-p" else "-P" for x in SSH[1:]]]
def sh(cmd, user="root", timeout=120, quiet=True, stdin=None, keep=4000):
    """Runs a shell command in the computer as root (or user). Returns (exit status, output); 124 is a timeout."""
    try: p = subprocess.run(SSH + [f"{user}@127.0.0.1", cmd], capture_output=True, text=True, timeout=timeout, input=stdin, errors="replace")
    except subprocess.TimeoutExpired as e: return 124, f"timeout {timeout}s: {(e.stdout or b'')[-800:]}"
    out = (p.stdout + p.stderr).strip()
    if not quiet: log(f"$ {cmd[:160]} -> {p.returncode}\n{out[-keep:]}")
    return p.returncode, out


ENV = 'export XDG_RUNTIME_DIR=/run/user/$(id -u) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus; eval "$(systemctl --user show-environment | grep -E "^(DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|XDG_CURRENT_DESKTOP|XDG_SESSION_TYPE|XDG_DATA_DIRS|SWAYSOCK|HYPRLAND_INSTANCE_SIGNATURE)=" | sed "s/^/export /")"; '
def me(cmd, timeout=60, quiet=True, stdin=None, keep=4000):
    """Runs a shell command as the person (tester) with their desktop session's environment."""
    return sh(ENV + cmd, "tester", timeout, quiet, stdin, keep)
def app(cmd, unit=None, env=""):
    """Starts a program as part of the desktop session, not of this SSH login."""
    return me(f"systemd-run --user --collect -q {'--unit=' + unit if unit else ''} {env} -- {cmd}")
def put(local, remote, user="tester"):
    """Copies a file or folder from the runner into the computer."""
    subprocess.run(SCP + [str(local), f"{user}@127.0.0.1:{remote}"], check=True)
def py(code, user="tester", timeout=120, args=""):
    """Runs Python source in the computer, in the person's session unless user is root. Returns (status, output)."""
    return (me if user == "tester" else sh)(f"python3 - {args}", timeout=timeout, stdin=code)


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
    """QEMU's own controls: the keyboard and pointer a person would use, the screen, and plugging hardware."""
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
        """Presses keys together, by QEMU's names: meta_l+x, shift+insert, ctrl+alt+t, ret, esc, f8."""
        keys = keys.split("+")
        for k in keys: s.key(k, True); time.sleep(.03)
        time.sleep(hold)
        for k in (reversed(keys) if last_up_first else keys): s.key(k, False); time.sleep(.03)
    KEYS = {" ": "spc", "\n": "ret", "-": "minus", ".": "dot", ",": "comma", "/": "slash", ";": "semicolon", "'": "apostrophe", "=": "equal", "\t": "tab"}
    def type(s, text):
        """Types lower-case letters, digits and a few signs, as on a US keyboard."""
        for c in text: s.chord(("shift+" + c.lower()) if c.isupper() else s.KEYS.get(c, c), .03); time.sleep(.03)
    def move(s, x, y): s.q("input-send-event", events=[{"type": "abs", "data": {"axis": "x", "value": x * 32767 // 1280}}, {"type": "abs", "data": {"axis": "y", "value": y * 32767 // 800}}])
    def click(s, x, y, button="left"):
        # Come from elsewhere, as a hand does: some desktops give a new window its place only once the pointer moves.
        for d in (90, 45): s.move(x + d, y + d); time.sleep(.05)
        s.move(x, y); time.sleep(.2)
        for d in (True, False): s.q("input-send-event", events=[{"type": "btn", "data": {"button": button, "down": d}}]); time.sleep(.08)
    def shot(s, name):
        """Puts a screenshot in the job log; lab/tools/runs.py writes it out as a JPEG."""
        p = f"{W}/{re.sub(r'[^A-Za-z0-9_.-]+', '-', name)}"
        try:
            s.q("screendump", filename=p + ".png", format="png"); subprocess.run(["convert", p + ".png", "-resize", "900x", "-quality", "38", p + ".jpg"], check=True)
            print(f"SHOT {os.path.basename(p)} {base64.b64encode(open(p + '.jpg', 'rb').read()).decode()}", flush=True)
        except Exception as e: log("no screenshot", name, e)
    def plug_usb_mic(s):
        """Plugs in a USB sound card. It can only play: QEMU's usb-audio has no microphone. For one that comes and goes, see audio_common.plug()."""
        s.q("device_add", driver="usb-audio", id="usbmic", audiodev="b", bus="xhci.0")
    def unplug_usb_mic(s): s.q("device_del", id="usbmic")
    def suspend_resume(s, seconds=8):
        """What closing and opening a laptop lid does: the computer sleeps (run systemctl suspend first), then wakes."""
        time.sleep(seconds); s.q("system_wakeup")


# ── Making the desktop ──────────────────────────────────────────────────
def host_audio():
    subprocess.run(["pulseaudio", "-n", "-D", "--exit-idle-time=-1", "--disallow-exit", "-L", "module-native-protocol-unix auth-anonymous=1 socket=/tmp/labpulse.sock",
        "-L", "module-null-sink sink_name=labmic rate=48000", "-L", "module-null-sink sink_name=labmic2 rate=48000", "-L", "module-null-sink sink_name=labout rate=48000"], check=True)
def play(wav, mic=1):
    """Starts a recording playing into the computer's microphone (mic=2: the USB one). Returns the process: .wait() for its end."""
    return subprocess.Popen(["paplay", "-s", "unix:/tmp/labpulse.sock", "-d", "labmic" if mic == 1 else "labmic2", str(wav)])
def clip(i): return SPEECH / CLIPS[i]["file"]
def say(ids, mic=1, gap=.25):
    """Speaks the clips one after another and returns when the last has ended."""
    for i in ids: play(clip(i), mic).wait(); time.sleep(gap)
def reference(ids): return " ".join(CLIPS[i]["reference"] for i in ids)
def seconds(ids): return sum(float(CLIPS[i].get("duration_seconds", 5)) for i in ids)


def prepare():
    url = image(); log("image", url)
    subprocess.run(["curl", "-fsSL", "--retry", "4", "-o", f"{W}/disk.qcow2", url], check=True)
    subprocess.run(["qemu-img", "resize", "-q", f"{W}/disk.qcow2", str(LAB.get("disk", "32G"))], check=True)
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


TOOLS = "systemd-coredump gdb strace"   # every computer keeps what a crash leaves; installed after the desktop, apart from it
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
    "sway": ("gnupg sway foot swaylock xwayland wl-clipboard dbus-user-session", None, "sway", "sway"),
    "hyprland": ("gnupg foot xwayland wl-clipboard dbus-user-session libwebkit2gtk-4.1-0 gir1.2-gtk-3.0 gir1.2-atk-1.0 libglib2.0-bin && apt-get install -yq --no-install-recommends -t trixie-backports hyprland hyprlock", None, "Hyprland", "Hyprland"),
}
if DE != "gnome": DESK[FAMILY] = (f"apt-get install -yq {'linux-generic snapd' if FAMILY == 'ubuntu' else 'firefox-esr sudo'} {AUDIO} {OTHER[DE][0]}" if FAMILY != "fedora"
    else f"dnf -yq install --allowerasing {OTHER[DE][0]} kernel-modules kernel-modules-extra firefox python3-gobject at-spi2-core acl pulseaudio-utils wget dbus-daemon")
def desktop():
    """Installs the distribution's desktop with automatic login as tester, the lab's guest tools, and restarts into it."""
    global q
    pre = "export DEBIAN_FRONTEND=noninteractive; for i in 1 2 3; do apt-get update -q >/dev/null && break; sleep 5; done; " if FAMILY != "fedora" else ""
    extra = LAB.get("packages", "")   # more of the distribution's packages a scenario needs, by this family's names
    pm = 'apt-get install -yq' if FAMILY != 'fedora' else 'dnf -yq install'
    more = f"; {pm} {TOOLS if FAMILY != 'fedora' else 'gdb strace'} </dev/null || echo CRASH-TOOLS-FAILED" + (f"; {pm} {extra} </dev/null || echo EXTRA-PACKAGES-FAILED" if extra else "")
    script = "exec > /root/desk.log 2>&1; export NEEDRESTART_SUSPEND=1\n" + pre + DESK[FAMILY] + " </dev/null; echo $? > /root/desk.rc.tmp" + more + "; mv /root/desk.rc.tmp /root/desk.rc\n"
    sh("cat > /root/desk.sh; rm -f /root/desk.rc; systemd-run -q --unit=lab-desk bash /root/desk.sh", stdin=script); t = time.monotonic(); rc = 1
    while time.monotonic() - t < 2400:
        time.sleep(20); r, out = sh("echo RC=$(cat /root/desk.rc 2>/dev/null); tail -c 160 /root/desk.log | tail -1", timeout=20)
        if r == 0 and (m := re.match(r"RC=(\d+)", out)): rc = int(m[1]); break
        if int(time.monotonic() - t) % 120 < 20: log("installing:", out[-160:])
    if FAMILY == "fedora" and DE == "kde": sh("dnf -yq remove plasma-setup plasma-welcome 2>&1 | tail -2", timeout=200, quiet=False)
    fresh = lambda: subprocess.run([x if not x.startswith("ControlPath") else "ControlPath=none" for x in SSH] + ["tester@127.0.0.1", "true"], capture_output=True, timeout=60).returncode == 0
    time.sleep(10)
    if not (fresh() or fresh()):   # Ubuntu 24.04's desktop packages can take the network down until a restart; an open connection hides it
        subprocess.run(SSH + ["-O", "exit", "root@127.0.0.1"], capture_output=True)
        log("no answer after the install, so it restarts"); q = q or QMP(); time.sleep(20); q.q("system_reset"); time.sleep(10); up()
    if rc: sh("tail -30 /root/desk.log; ps axf | tail -40; snap changes 2>/dev/null; snap tasks --last=install 2>/dev/null", quiet=False); fatal("the desktop didn't install")
    if "-FAILED" in sh("grep -E 'CRASH-TOOLS-FAILED|EXTRA-PACKAGES-FAILED' /root/desk.log")[1]: check("the lab's extra packages", False, sh("tail -12 /root/desk.log")[1])
    log("desktop installed")
    if FAMILY == "ubuntu" and DE != "gnome": sh("snap install firefox 2>&1 | tail -1", timeout=400, quiet=False)
    if DE == "gnome":
        conf = {"ubuntu": "/etc/gdm3/custom.conf", "debian": "/etc/gdm3/daemon.conf", "fedora": "/etc/gdm/custom.conf"}[FAMILY]
        sh(f"printf '[daemon]\\nAutomaticLoginEnable=True\\nAutomaticLogin=tester\\nWaylandEnable={'false' if SESSION == 'x11' else 'true'}\\n' > {conf}")
    elif OTHER[DE][1]:
        dm, session = OTHER[DE][1:3]
        sh(f"""ls /usr/share/xsessions /usr/share/wayland-sessions; mkdir -p /etc/lightdm/lightdm.conf.d /etc/sddm.conf.d; groupadd -rf autologin; usermod -aG autologin tester
printf '[Seat:*]\\nautologin-user=tester\\nautologin-session={session}\\nuser-session={session}\\n' > /etc/lightdm/lightdm.conf.d/50-lab.conf
printf '[Autologin]\\nUser=tester\\nSession={session}\\n' > /etc/sddm.conf.d/50-lab.conf
command -v {dm} > /etc/X11/default-display-manager; systemctl disable gdm3 gdm lightdm sddm plasmalogin 2>/dev/null; systemctl enable --force {dm}""", quiet=False)
        q_ = "kwriteconfig6" if FAMILY == "fedora" or D == "ubuntu2604" else "kwriteconfig5"
        if DE == "kde": sh(f"{q_} --file kscreenlockerrc --group Daemon --key Autolock false; {q_} --file kwalletrc --group Wallet --key Enabled false; mkdir -p ~/.config/environment.d; echo QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 > ~/.config/environment.d/a11y.conf", "tester")
    else:
        exe = OTHER[DE][2]
        up_ = "dbus-update-activation-environment --systemd WAYLAND_DISPLAY DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE SWAYSOCK HYPRLAND_INSTANCE_SIGNATURE"
        conf = (f"exec {up_}\ninclude /etc/sway/config\nbindsym F8 exec voco --toggle\nbindsym Shift+F8 exec voco --toggle\nexec ~/start-voco\n" if DE == "sway"
            else f"exec-once = {up_}\nmonitor = ,1280x800,0x0,1\nmisc {{\n disable_hyprland_logo = true\n}}\nbind = , F8, exec, voco --toggle\nbind = SHIFT, F8, exec, voco --toggle\nexec-once = ~/start-voco\n")
        path = "/home/tester/.config/sway/config" if DE == "sway" else "/home/tester/.config/hypr/hyprland.conf"
        sh(f"""mkdir -p {os.path.dirname(path)} /etc/systemd/system/getty@tty1.service.d; cat > {path}
printf '[Service]\\nExecStart=\\nExecStart=-/sbin/agetty --autologin tester --noclear %%I linux\\n' > /etc/systemd/system/getty@tty1.service.d/a.conf
echo '[ "$(tty)" = /dev/tty1 ] && export XDG_CURRENT_DESKTOP={DE} WLR_RENDERER_ALLOW_SOFTWARE=1 && exec {exe} > ~/session.log 2>&1' > /home/tester/.bash_profile
printf '#!/bin/bash\\ncommand -v voco >/dev/null || exit 0\\nVOCO_PERFORMANCE_LOG=1 RUST_LOG={LOGLEVEL} voco >> ~/voco.log 2>&1\\necho "$(date +%%T.%%N) voco ended with $?" >> ~/voco.log\\n' > /home/tester/start-voco; chmod +x /home/tester/start-voco
chown -R tester: /home/tester; systemctl disable gdm3 lightdm sddm 2>/dev/null; true""".replace("cat >", f"printf {shlex.quote(conf)} >"))
    sh(f"""systemctl set-default {'graphical' if DE == 'gnome' or OTHER[DE][1] else 'multi-user'}.target; touch /etc/cloud/cloud-init.disabled
systemctl disable --now unattended-upgrades apt-daily.timer apt-daily-upgrade.timer packagekit dnf-makecache.timer 2>/dev/null
rm -f /etc/xdg/autostart/{{update-notifier,org.gnome.Software,gnome-initial-setup-first-login,gnome-initial-setup-copy-worker,ubuntu-advantage-notification,org.gnome.DejaDup.Monitor}}*.desktop
mkdir -p /etc/systemd/coredump.conf.d; printf '[Coredump]\\nProcessSizeMax=8G\\nExternalSizeMax=8G\\n' > /etc/systemd/coredump.conf.d/lab.conf
find /usr -xdev -type f -name gnome-initial-setup -exec chmod a-x {{}} + 2>/dev/null   # Ubuntu 26.04 opens its welcome window at each sign-in whatever the files above say, and it takes the keyboard
systemctl disable --now apport 2>/dev/null; true""", timeout=200)
    sh("""mkdir -p ~/.config; echo yes > ~/.config/gnome-initial-setup-done
g() { dbus-run-session gsettings set "$@"; }
g org.gnome.desktop.session idle-delay 0; g org.gnome.shell welcome-dialog-last-shown-version 99.0; g org.cinnamon.desktop.session idle-delay 0; g org.cinnamon.desktop.interface toolkit-accessibility true; g org.mate.screensaver idle-activation-enabled false; g org.mate.interface accessibility true
g com.ubuntu.update-notifier show-apport-crashes false 2>/dev/null; systemctl --user mask update-notifier-crash.path update-notifier-crash.service 2>/dev/null   # its window takes the keyboard after any crash
g org.gnome.desktop.interface toolkit-accessibility true; g org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type nothing""", "tester", quiet=False)
    put(REPO / "lab/guest", ""); put(REPO / "scripts/report-performance.py", "")
    restart()


UP = "gnome-shell" if DE == "gnome" else OTHER[DE][3]
def restart(tries=3):
    """Restarts the computer and waits for the person's desktop session (automatic login), on a screen that shows it."""
    for attempt in range(tries):
        restart_once()
        # Seen once on Ubuntu 24.04 GNOME: the session ran, but the VM's screen stayed on the boot console and
        # no click or typed text reached any window. That is the VM's display, not VOCO, so start again.
        if len(re.findall(r"\d\.\d{6}\]", screen_words())) < 3: return
        q.shot("boot-console"); log("the VM's screen still shows the boot console, not the desktop: restarting it again")
    note("the VM's screen shows the desktop", "it never did: clicks and typed text may go nowhere")
def restart_once():
    global q
    if sh("systemctl reboot")[0] == 124: q = q or QMP(); q.q("system_reset")
    for u in ("root", "tester"): subprocess.run(SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    time.sleep(8); up()
    ok = wait("the desktop", lambda: me(f"pgrep -x {UP}")[0] == 0 and me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0, 150, 2)
    q = q or QMP(); time.sleep(12)   # QEMU answers one connection at a time, and it outlives a restart
    if not ok: q.shot("no-desktop"); sh("journalctl -b -p warning --no-pager | tail -40", quiet=False); fatal("no desktop session")
    DE == "gnome" and q.chord("esc"); time.sleep(1)   # leave GNOME's start-up overview
    me("echo $XDG_SESSION_TYPE $WAYLAND_DISPLAY $DISPLAY; gnome-shell --version 2>/dev/null; cinnamon --version 2>/dev/null; plasmashell --version 2>/dev/null; sway --version 2>/dev/null; pactl info | grep -E 'Server Name|Default Source'; pactl list short sources", quiet=False)


# ── Targets: real apps that show what arrived ───────────────────────────
TERMS = "for t in ptyxis kgx gnome-terminal xfce4-terminal mate-terminal konsole foot; do command -v $t && break; done"
def terminal_command(program):
    """The command that opens this desktop's terminal running program (a shell command line)."""
    t = me(TERMS)[1].split("/")[-1]
    return t, {"ptyxis": f"ptyxis --new-window -- {program}", "kgx": f"kgx -e {program}", "gnome-terminal": f"gnome-terminal --wait -- {program}",
        "xfce4-terminal": f"xfce4-terminal --disable-server -x {program}", "mate-terminal": f"mate-terminal --disable-factory -x {program}",
        "konsole": f"konsole -e {program}", "foot": f"foot {program}"}.get(t)
def open_terminal():
    """Opens the desktop's own terminal on a program that records every byte it is given. Returns the terminal's name."""
    me("rm -f /tmp/lab-term.jsonl"); t, run = terminal_command("python3 /home/tester/guest/term.py")
    if not run: return check("a terminal to test in", False, t)
    app(run, "lab-term"); wait("terminal", lambda: me("pgrep -f guest/term.py")[0] == 0, 30); time.sleep(3); q.click(640, 420); time.sleep(.6)
    focused(terminal_text, t); return t
def focused(read, name):
    """Makes sure the target really has the keyboard: a z from the person's own keyboard must arrive in it."""
    for attempt in range(3):
        before = read(); q.chord("z"); time.sleep(.7)
        if read() != before: return True
        log(f"{name} didn't get a key from the keyboard, so it is clicked again"); q.click(640, 420); time.sleep(1)
    q.shot(f"no-focus-{name}"); note(f"{name} has the keyboard", "a z typed on the keyboard never arrived in it: what follows says little about VOCO"); return False
def close_terminal(): me("pkill -f guest/term.py; systemctl --user stop lab-term 2>/dev/null; true"); time.sleep(1)
def terminal_text(): return "".join(json.loads(l)["b"] for l in me("cat /tmp/lab-term.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{"))
def terminal_events(): return [json.loads(l) for l in me("cat /tmp/lab-term.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{")]
def open_editor(): app("gnome-text-editor --ignore-session --new-window", "lab-edit"); time.sleep(6); q.click(640, 420); time.sleep(.6); return "GNOME Text Editor"
def close_editor(): me("systemctl --user stop lab-edit; pkill -f gnome-text-editor; rm -rf ~/.local/share/org.gnome.TextEditor; true"); time.sleep(1)
def editor_text(): return me("python3 ~/guest/ax.py text gnome-text-editor", 30)[1]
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
    l = [x for x in me("tail -1 /tmp/lab-web.jsonl 2>/dev/null")[1].splitlines() if x.startswith("{")]
    return json.loads(l[-1])["v"] if l else ""
TARGETS = {"terminal": (open_terminal, terminal_text, close_terminal), "editor": (open_editor, editor_text, close_editor), "browser": (open_browser, browser_text, close_browser)}
def close_targets():
    for t in TARGETS.values(): t[2]()


# ── Dictation ───────────────────────────────────────────────────────────
def words(s): return re.sub(r"[^A-Z' ]", " ", s.upper().replace("’", "'").replace("-", " ")).split()
def wer(ref, got):
    """Word error rate of what arrived against the clip's reference: 0 is perfect, .34 the lab's limit."""
    r, h = words(ref), words(got); d = list(range(len(h) + 1))
    for i, a in enumerate(r, 1):
        p, d[0] = d[0], i
        for j, b in enumerate(h, 1): p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (a != b))
    return d[-1] / max(1, len(r))


def settle(read, before, seconds=20, quiet=1.5):
    """Waits until the target's text has stopped changing, and returns it."""
    last, since, t = read(), time.monotonic(), time.monotonic()
    while time.monotonic() - t < seconds:
        now = read()
        if now != last: last, since = now, time.monotonic()
        elif time.monotonic() - since > quiet and (now != before or time.monotonic() - t > 6): break
        time.sleep(.15)
    return last


def streams(): return me("pactl list source-outputs short 2>/dev/null | wc -l")[1].strip()
def recording():
    """True while any program in the computer records from a microphone."""
    return "Source Output" in me("pactl list source-outputs")[1]
# The person's shortcut: Super+X where VOCO takes it itself, F8 where the desktop is told to run voco --toggle.
OWN_KEY = DE == "gnome" or SESSION == "x11"
def toggle(): q.chord("meta_l+x" if OWN_KEY else "f8")
def cli_toggle(): return me("voco --toggle")
def dictate(read, ids, toggle=toggle, lead=.8, tail=.7):
    """One dictation: shortcut, speech, shortcut. Returns (what arrived, the reference, whether the microphone opened)."""
    before = read(); toggle(); time.sleep(lead); live = recording()
    say(ids); time.sleep(tail); toggle(); after = settle(read, before)
    got = after[len(before):] if after.startswith(before) else after
    return got, reference(ids), live
def good(ref, got): return wer(ref, got) <= .34 and "[2~" not in got


def suite(label, targets, toggle=toggle, clips=(SHORT, LONGER, ["1919-142785-0000"])):
    for t in targets:
        opener, read, close = TARGETS[t]; name = opener()
        if not name: note(f"{label}: {t}", "the app didn't open, so nothing was tried"); close(); continue
        for n, ids in enumerate(clips):
            got, ref, live = dictate(read, ids, toggle); e = wer(ref, got)
            check(f"{label}: {name} #{n + 1}", e <= .34 and "[2~" not in got, f"live={live} wer={e:.2f} got={got!r}")
            if e > .34: q.shot(f"{label}-{t}-{n + 1}")
        close()


# ── VOCO ────────────────────────────────────────────────────────────────
def voco_pid(): return me("pgrep -x voco | head -1")[1].strip()
def quit_voco(): me("pkill -x voco"); return wait("VOCO to quit", lambda: not voco_pid(), 15)
def free_unit(name):
    """Stops this unit and returns its name for the next start, or a name of its own while it is still taken: a program VOCO left behind, as its
    clipboard helper, keeps the unit loaded, and systemd then refuses a second start under that name."""
    left = me(f"systemctl --user reset-failed {name} 2>/dev/null; systemctl --user stop {name} 2>/dev/null; systemctl --user show -p LoadState --value {name}; systemd-cgls --user-unit {name}.service --no-pager 2>/dev/null | tail -3")[1].split("\n", 1)
    if left[0].strip() != "loaded": return name
    log(f"{name} is still taken, so VOCO starts in a unit of another name:", left[1:]); return f"{name}-{time.time_ns() // 10**6}"
def launch(entry=None, seconds=30):
    """Opens VOCO as a click on its launcher does."""
    # gio exits at once; without KillMode=process systemd would then end VOCO with it.
    out = me(f"systemd-run --user --collect -q --unit={free_unit('lab-voco')} -p KillMode=process -- gio launch {entry or ENTRY}")[1]
    if not wait("VOCO", voco_pid, seconds): log("launch", out); me("journalctl --user -u 'lab-voco*' --no-pager | tail -20; journalctl --user -b --no-pager | grep -i voco | tail -20", quiet=False)
    return voco_pid()
def worker_ready(): return me("pgrep -f stream_worker.py")[0] == 0
def ready(seconds=60):
    """Waits until VOCO runs and its speech worker has started. Returns VOCO's process id or None."""
    return wait("VOCO", voco_pid, seconds) and wait("the speech worker", worker_ready, seconds) and voco_pid()
def names(): return me("python3 ~/guest/ax.py names voco", 30)[1]
def press(name, seconds=20):
    """Presses a control of VOCO's window by its accessible name, or by its words on the screen."""
    if SNAP: return click_words(name, seconds)
    rc, out = me(f"python3 ~/guest/ax.py press voco {shlex.quote(name)} {seconds}", seconds + 20); log("press", name, "->", out)
    return rc == 0 or click_words(name)
def screen_words():
    """The words on the screen, read by eye (OCR)."""
    q.q("screendump", filename=f"{W}/ocr.png", format="png"); subprocess.run(["convert", f"{W}/ocr.png", "-colorspace", "Gray", "-resize", "200%", f"{W}/ocr3.png"])
    return " ".join(subprocess.run(["tesseract", f"{W}/ocr3.png", "-", "--psm", "11"], capture_output=True, text=True).stdout.split())
def click_words(name, seconds=25, find=False):
    """Finds words on the screen and clicks them, where a program shows AT-SPI nothing, as VOCO's snap does."""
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
                    q.click(x, y); log("clicked", name, "at", x, y, "scale", scale); return True
        time.sleep(1)
    log("not on the screen:", name, "|", said[:600]); return False


def package_file():
    """This branch's package for this distribution, built by the workflow's pkg job, on the runner."""
    found = sorted((REPO / "pkg").glob("*.snap" if SNAP else "*.rpm" if FAMILY == "fedora" else "*.deb"))
    if not found: fatal(f"no package of this branch for {FAMILY} in pkg/: {[p.name for p in (REPO / 'pkg').glob('*')]}")
    return found[0]
def released_url(version=None):
    v = version or VERSION; u = f"https://github.com/sergiopesch/voco/releases/download/voco.{v}/"
    return u + (f"voco-{v}-1.x86_64.rpm" if FAMILY == "fedora" else f"voco_{v}_amd64.deb")
def pm_install(path, reinstall=False):
    """Installs a package file as the system's package manager does. Returns (status, output)."""
    if FAMILY == "fedora": return sh(f"dnf {'reinstall' if reinstall else 'install'} -y {path} 2>&1 | tail -25", timeout=900)
    return sh(f"export DEBIAN_FRONTEND=noninteractive; apt-get install -y {'--reinstall' if reinstall else ''} {path} 2>&1 | tail -25", timeout=900)
def install_package():
    """VOCO from the package this computer tests (LAB.package), as its package manager installs it."""
    if PKG == "none": return
    if PKG == "snap-store":
        rc, out = sh("snap install voco 2>&1; snap list voco; snap connections voco", timeout=900, quiet=False); check("snap install voco", rc == 0, out[-300:]); return
    if PKG == "snap-branch":
        put(package_file(), "/root/voco.snap", "root")
        rc, out = sh("snap install --dangerous /root/voco.snap 2>&1; snap connect voco:audio-record; snap connect voco:login-session-observe; snap list voco; snap connections voco", timeout=900, quiet=False)
        check("this branch's snap installs", rc == 0, out[-600:]); return
    name = "voco.rpm" if FAMILY == "fedora" else "voco.deb"
    if PKG == "released": rc, out = sh(f"wget -q -O /root/{name} {released_url()} && ls -l /root/{name}", timeout=600, quiet=False)
    else: put(package_file(), f"/root/{name}", "root")
    rc, out = pm_install(f"/root/{name}")
    check(f"the {PKG} package installs with {'DNF' if FAMILY == 'fedora' else 'APT'}", rc == 0 and me("voco --version")[0] == 0, out[-1500:])
    sh("sha256sum /usr/bin/voco; (dpkg -s voco 2>/dev/null || rpm -qi voco) | grep -iE '^(version|release)'; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#'", quiet=False)
    me("voco --check-desktop-input; echo check-desktop-input=$?; voco --setup-panel; echo setup-panel=$?", quiet=False)


def bind_f8():
    """What docs/install.md tells people to do on a desktop where VOCO can't take a shortcut itself: F8, and Shift+F8."""
    if DE == "cinnamon-wayland":
        me("""S=org.cinnamon.desktop.keybindings; P=/org/cinnamon/desktop/keybindings/custom-keybindings/custom0/
gsettings set $S.custom-keybinding:$P name voco; gsettings set $S.custom-keybinding:$P command 'voco --toggle'; gsettings set $S.custom-keybinding:$P binding "['F8','<Shift>F8']"; gsettings set $S custom-list "['custom0','__dummy__']" """, quiet=False)
    if DE == "kde":
        me("""mkdir -p ~/.local/share/applications; printf '[Desktop Entry]\\nType=Application\\nName=lab toggle\\nExec=voco --toggle\\nNoDisplay=true\\nX-KDE-GlobalAccel-CommandShortcut=true\\n' > ~/.local/share/applications/net.local.lab.desktop
kwriteconfig6 --file kglobalshortcutsrc --group services --group net.local.lab.desktop --key _launch $'F8\\tShift+F8'; kbuildsycoca6 2>/dev/null; tail -8 ~/.config/kglobalshortcutsrc""", quiet=False)


def seed_config(extra=None):
    """Writes VOCO's settings as if setup had been finished, plus any extra keys of config.json."""
    c = json.dumps({**SEED, **(extra or {})})
    # snapd makes ~/snap/voco/current, a link, at the snap's first run; a folder made here in its place stops every later one.
    if SNAP: me("test -L ~/snap/voco/current || snap run voco --version")
    me(f"mkdir -p {CONFIG_DIR} && chmod 700 {CONFIG_DIR} && cat > {CONFIG_DIR}/config.json && chmod 600 {CONFIG_DIR}/config.json", stdin=c)
def config():
    try: return json.loads(me(f"cat {CONFIG_DIR}/config.json")[1])
    except ValueError: return None


def setup(started=True, required=True):
    """Walks VOCO's first-run setup as a person does: Continue, the voice test, Skip the words, Done."""
    if started: launch()
    time.sleep(6); q.shot("setup-1"); log("setup shows\n" + names())
    asks = SNAP and SESSION == "wayland"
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
        ok = press("Finish test"); time.sleep(3); log("after the voice test\n" + names()); q.shot("setup-2")
        ok = ok and press("Continue", 30) and press("Skip for now", 30); time.sleep(1.5); log("last screen\n" + names()); q.shot("setup-3")
        if asks and ok and press("Allow typing", 5): allow_typing(); q.shot("setup-4")
        ok = ok and (press("Done", 15) or press("Check desktop setup", 5) and press("Done", 10))
    time.sleep(2)
    check("setup, from first launch to Done", ok if required or ok else None, me(f"cat {CONFIG_DIR}/config.json")[1][:600])
    if not ok:
        q.shot("setup-stuck"); log(names()); quit_voco(); time.sleep(2); seed_config(); launch(seconds=40); time.sleep(8)
    return ok


def provision():
    """From a bare desktop to VOCO installed, set up and started at login, the way LAB asks for it."""
    install_package()
    if PKG == "none": return
    me("mkdir -p ~/.config/environment.d; echo VOCO_PERFORMANCE_LOG=1 > ~/.config/environment.d/voco-lab.conf; systemctl --user set-environment VOCO_PERFORMANCE_LOG=1")
    how = LAB.get("setup", "seed")
    if how == "none": return
    if SNAP and SESSION == "wayland": how = "ui"   # only GNOME's own dialog gives the snap its typing permission
    if DE in ("sway", "hyprland"):
        if how == "seed": seed_config()
        restart()
        if how == "ui": ready(60); setup(started=False, required=False)
    else:
        if how == "seed": seed_config(); launch(seconds=40); ready(90); time.sleep(4)
        else: setup(required=False)
        me("ls -la ~/.config/autostart/ 2>/dev/null; cat ~/.config/autostart/*oco* 2>/dev/null", quiet=False)
        if not OWN_KEY: bind_f8()
        restart()
    pid = ready(90); time.sleep(8)
    check("VOCO starts at login with its speech worker", bool(pid), me("ls ~/.config/autostart/ 2>/dev/null; tail -5 ~/voco.log 2>/dev/null")[1])
    me("voco --version; voco --check-desktop-input; echo check-desktop-input=$?; voco --check-panel 2>&1 | tail -3; gnome-extensions list --enabled 2>/dev/null | grep -i voco", quiet=False)
    return pid


def fresh_voco(extra=None, wipe=True):
    """Ends VOCO, forgets its settings and state (unless wipe is False), writes finished-setup settings, and starts it again."""
    quit_voco(); time.sleep(1)
    if wipe: me(f"rm -rf {CONFIG_DIR} {STATE_DIR}")
    seed_config(extra); start_voco(); return ready(90)
def start_voco():
    """Starts VOCO the way this desktop does at login, without opening its window."""
    if DE in ("sway", "hyprland"): return app("/home/tester/start-voco", free_unit("lab-voco-start"), "-p KillMode=process")
    exe = "snap run voco" if SNAP else "voco"
    # KillMode=process: VOCO's clipboard helpers outlive it and block SIGTERM, so the unit would take 90 s to stop.
    rc, out = me(f"systemd-run --user --collect -q --unit={free_unit('lab-voco')} -p KillMode=process -E VOCO_PERFORMANCE_LOG=1 -- {exe}")
    if rc: log("systemd didn't start VOCO:", out[-400:])
    return rc, out


def procs():
    """VOCO's processes: {pid: (name, cpu ticks, MB of memory (PSS), open files, threads)}."""
    rc, out = py("""
import os, json
r = {}
for p in filter(str.isdigit, os.listdir('/proc')):
    try:
        c = open(f'/proc/{p}/cmdline').read().replace(chr(0), ' '); e = open(f'/proc/{p}/comm').read().strip()
        parent = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()[1]
        if e == 'voco' or 'stream_worker' in c or 'voco_ibus_engine' in c or 'voco_gnome_panel' in c or (e.startswith('WebKit') and 'voco' in open(f'/proc/{parent}/comm').read()):
            s = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()
            m = dict(l.split(':') for l in open(f'/proc/{p}/smaps_rollup').read().splitlines()[1:])
            name = 'worker' if 'stream_worker' in c else 'ibus-engine' if 'voco_ibus_engine' in c else 'panel-helper' if 'voco_gnome_panel' in c else e
            r[p] = (name, int(s[11]) + int(s[12]), int(m['Pss'].split()[0]) // 1024, len(os.listdir(f'/proc/{p}/fd')), int(s[17]))
    except (OSError, KeyError, IndexError, ValueError): pass
print(json.dumps(r))
""", timeout=40)
    try: return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): return {}
def usage(seconds=20):
    """CPU use over some seconds and memory of each of VOCO's processes, as one line."""
    a = procs(); time.sleep(seconds); b = procs()
    return "; ".join(f"{n} {(t - a[p][1]) / seconds:.2f}% cpu {m} MB {f} files {th} threads" for p, (n, t, m, f, th) in b.items() if p in a)


def performance(label):
    rc, out = me("python3 ~/report-performance.py --json 2>&1 | head -c 30000", 30); group(f"performance {label}"); print(out[:30000]); end()
def perf_events(pattern=".", n=60):
    """The last lines of VOCO's performance log (VOCO_PERFORMANCE_LOG=1) that match a pattern; no dictated words are in it."""
    return me(f"f=$(find {STATE_DIR} -name performance.jsonl 2>/dev/null | head -1); [ -n \"$f\" ] && tail -c 3000000 \"$f\" | grep -E {shlex.quote(pattern)} | grep -vE 'resource_sample|audio_level' | tail -{n} | cut -c1-600", 40)[1]
def voco_log(n=60):
    """What VOCO itself last wrote: its lines in the session's journal, or ~/voco.log where the compositor starts it."""
    return me(f"if [ -s ~/voco.log ]; then tail -{n} ~/voco.log; else journalctl --user -b --no-pager -o cat _COMM=voco 2>/dev/null | tail -{n}; fi | cut -c1-400", 40)[1]


def session_id(): return me("loginctl list-sessions --no-legend | awk '/seat0/ && /tester/ {print $1; exit}'")[1].strip()
SAVER = {"xfce": "xfce4-screensaver-command", "mate": "mate-screensaver-command", "cinnamon": "cinnamon-screensaver-command", "cinnamon-wayland": "cinnamon-screensaver-command"}.get(DE)
def locked():
    """Whether the screen is locked: by logind's word on GNOME and KDE, by the desktop's own screensaver elsewhere."""
    if DE in ("sway", "hyprland"): return me("pgrep -x swaylock || pgrep -x hyprlock")[0] == 0
    if SAVER: return "is active" in me(f"{SAVER} -q 2>&1")[1] and "inactive" not in me(f"{SAVER} -q 2>&1")[1]
    return "yes" in me("loginctl show-session $(loginctl list-sessions --no-legend | awk '/seat0/ && /tester/ {print $1; exit}') -p LockedHint --value")[1]
def lock():
    """Locks the screen as the person's shortcut does. Returns whether the session reports it is locked."""
    if DE in ("sway", "hyprland"):
        app("swaylock -c 000000" if DE == "sway" else "hyprlock", "lab-lock"); return bool(wait("the locker", lambda: me("pgrep -x swaylock || pgrep -x hyprlock")[0] == 0, 10, .3))
    q.chord("ctrl+alt+l" if SAVER else "meta_l+l"); return bool(wait("the lock", locked, 10, .3))
def unlock():
    """Types the person's password at the lock screen."""
    if DE in ("sway", "hyprland"):
        q.type("tester"); q.chord("ret"); ok = wait("unlock", lambda: me("pgrep -x swaylock || pgrep -x hyprlock")[0] != 0, 12, .5); time.sleep(1); return bool(ok)
    ok = False
    for _ in range(3):
        q.chord("esc"); time.sleep(1); q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret"); ok = wait("unlock", lambda: not locked(), 12, .5)
        if ok: break
    time.sleep(2); return bool(ok)


def crashes(since=None):
    """Every crash the computer recorded (optionally since a `date +%s` time): coredumpctl's lines, without its header."""
    s = f"--since=@{since}" if since else ""
    out = sh(f"coredumpctl list --no-pager --no-legend {s} 2>/dev/null", timeout=60)[1]
    return [l for l in out.splitlines() if l.strip() and "No coredumps found" not in l]
def now(): return sh("date +%s")[1].strip()
def crash_report(n=1):
    """The newest crash in full: what ended, its signal, and each thread's stack as far as symbols go."""
    return sh("coredumpctl info --no-pager 2>/dev/null | head -150; coredumpctl gdb -A '-batch -iex \"set debuginfod enabled off\" -ex \"thread apply all bt 22\"' 2>/dev/null | grep -vE '^\\[New|debuginfo|^warning' | tail -230 | cut -c1-240", timeout=600, keep=40000)[1]


def canary(label, clips=None):
    """A short dictation into a fresh terminal: does VOCO still take the shortcut, hear, and type?"""
    if not open_terminal(): return False
    got, ref, live = dictate(terminal_text, clips or SHORT); e = wer(ref, got); ok = live and good(ref, got)
    check(f"{label}: VOCO still dictates", ok, f"live={live} wer={e:.2f} got={got!r}")
    if not ok: q.shot(f"canary-{label}"); log("VOCO said:\n" + voco_log(40))
    close_terminal(); return ok


def after(name, since):
    """What must hold after any scenario, whatever it did: no crash, VOCO runs, the microphone is closed, dictation works."""
    close_targets(); me("pkill -USR1 -x swaylock; pkill -USR1 -x hyprlock; true")   # USR1 unlocks; a killed locker leaves the session locked
    if DE not in ("sway", "hyprland") and locked(): unlock()
    new = crashes(since)
    if new:
        check(f"{name}: nothing crashed", False, "\n".join(new)[-900:]); group(f"crash after {name}"); print(crash_report()); end()
    else: check(f"{name}: nothing crashed", True)
    pid = voco_pid()
    if not pid:
        check(f"{name}: VOCO still runs", False, voco_log(30)); start_voco(); ready(90); time.sleep(6)
    time.sleep(1.5)
    if recording():
        time.sleep(4)
        if recording():
            check(f"{name}: the microphone is closed at rest", False, me("pactl list source-outputs | grep -E 'application.name|application.process.binary|media.name'")[1]); toggle(); time.sleep(3)
    if not canary(name):
        log("VOCO is started afresh so the next scenario begins clean"); quit_voco(); me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); time.sleep(2); start_voco(); ready(90); time.sleep(6)


def diagnostics():
    """What the computer recorded, at the end of the job."""
    group("diagnostics")
    me("journalctl --user -b --no-pager | grep -iE 'voco' | grep -viE 'systemd\\[|performance' | tail -60 | cut -c1-300", quiet=False, keep=20000)
    sh("tail -60 ~tester/voco.log 2>/dev/null | cut -c1-300; tail -25 ~tester/session.log 2>/dev/null; coredumpctl list --no-pager 2>/dev/null | tail -12; ls /var/crash 2>/dev/null; dmesg | grep -vE 'audit|apparmor=\"ALLOWED\"' | grep -iE 'segfault|oom|killed|voco|trap|general protection' | tail -15; ausearch -m avc -ts boot 2>/dev/null | grep -i voco | tail -8; journalctl -b --no-pager | grep -E 'apparmor=.DENIED.*voco' | tail -8", quiet=False, timeout=120, keep=30000)
    end()


def summary():
    print("\n==== SUMMARY", LAB["name"]); [print({True: "PASS", False: "FAIL", None: "NOTE"}[ok], "|", n, "|", d.replace("\n", " ⏎ ")[-420:]) for n, ok, d in RESULTS]
    print(f"==== {sum(ok is True for _, ok, _ in RESULTS)} passed, {sum(ok is False for _, ok, _ in RESULTS)} failed", flush=True)
