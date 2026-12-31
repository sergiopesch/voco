"""Boots one distribution's own cloud image under KVM, installs its GNOME desktop, and uses VOCO as a person would:
real key presses from QEMU's keyboard, speech through an emulated sound card, text read back from real apps."""
import base64, json, os, re, shlex, socket, subprocess, sys, time, urllib.request
from pathlib import Path

LAB = json.loads(os.environ["LAB"]); D, SESSION, DE = LAB["distro"], LAB["session"], LAB.get("desktop", "gnome")
REPO = Path(__file__).resolve().parent.parent; W = Path("/tmp/labvm"); W.mkdir(exist_ok=True)
RESULTS, T0, q = [], time.monotonic(), None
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
    qemu = subprocess.Popen(["qemu-system-x86_64", "-machine", "q35", "-accel", "kvm", "-cpu", "host", "-smp", "4", "-m", "9G",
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
    boot(); up(); sh("cloud-init status --wait", timeout=300, quiet=False); log("booted"); sh("cat /etc/os-release | head -4; uname -r", quiet=False)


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
    "sway": ("systemd-coredump gnupg sway foot swaylock xwayland wl-clipboard dbus-user-session", None, "sway", "sway"),
    "hyprland": ("systemd-coredump gnupg foot xwayland wl-clipboard dbus-user-session libwebkit2gtk-4.1-0 gir1.2-gtk-3.0 gir1.2-atk-1.0 libglib2.0-bin && apt-get install -yq --no-install-recommends -t trixie-backports hyprland hyprlock", None, "Hyprland", "Hyprland"),
}
if DE != "gnome": DESK[FAMILY] = (f"apt-get install -yq {'linux-generic snapd' if FAMILY == 'ubuntu' else 'firefox-esr sudo'} {AUDIO} {OTHER[DE][0]}" if FAMILY != "fedora"
    else f"dnf -yq install --allowerasing {OTHER[DE][0]} kernel-modules kernel-modules-extra firefox python3-gobject at-spi2-core acl pulseaudio-utils wget dbus-daemon")
def desktop():
    global q
    pre = "export DEBIAN_FRONTEND=noninteractive; for i in 1 2 3; do apt-get update -q >/dev/null && break; sleep 5; done; " if FAMILY != "fedora" else ""
    script = "exec > /root/desk.log 2>&1; export NEEDRESTART_SUSPEND=1\n" + pre + DESK[FAMILY] + " </dev/null; echo $? > /root/desk.rc\n"
    sh("cat > /root/desk.sh; rm -f /root/desk.rc; systemd-run -q --unit=lab-desk bash /root/desk.sh", stdin=script); t = time.monotonic(); rc = 1
    while time.monotonic() - t < 1800:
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
        conf = (f"exec {up_}\ninclude /etc/sway/config\nbindsym F8 exec voco --toggle\nbindsym Shift+F8 exec voco --toggle\nexec {'VOCO_PERFORMANCE_LOG=1 voco' if LAB.get('direct') else '~/start-voco'}\n" if DE == "sway"
            else f"exec-once = {up_}\nmonitor = ,1280x800,0x0,1\nmisc {{\n disable_hyprland_logo = true\n}}\nbind = , F8, exec, voco --toggle\nbind = SHIFT, F8, exec, voco --toggle\nexec-once = ~/start-voco\n")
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
def restart():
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
def open_terminal():
    me("rm -f /tmp/lab-term.jsonl"); t = me(TERMS)[1].split("/")[-1]
    run = {"ptyxis": "ptyxis --new-window -- python3 /home/tester/guest/term.py", "kgx": "kgx -e python3 /home/tester/guest/term.py", "gnome-terminal": "gnome-terminal --wait -- python3 /home/tester/guest/term.py",
        "xfce4-terminal": "xfce4-terminal --disable-server -x python3 /home/tester/guest/term.py", "mate-terminal": "mate-terminal --disable-factory -x python3 /home/tester/guest/term.py",
        "konsole": "konsole -e python3 /home/tester/guest/term.py", "foot": "foot python3 /home/tester/guest/term.py"}.get(t)
    if not run: return check("a terminal to test in", False, t)
    app(run, "lab-term"); wait("terminal", lambda: me("pgrep -f guest/term.py")[0] == 0, 30); time.sleep(3); q.click(640, 420); time.sleep(.6); return t
def close_terminal(): me("pkill -f guest/term.py; systemctl --user stop lab-term 2>/dev/null; true"); time.sleep(1)
def terminal_text(): return "".join(json.loads(l)["b"] for l in me("cat /tmp/lab-term.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{"))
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


def recording(): return "Source Output" in me("pactl list source-outputs")[1]
def toggle_key(): q.chord("meta_l+x")
def dictate(read, ids, toggle=toggle_key, lead=.8, tail=.7):
    """One dictation. Returns what arrived and the reference."""
    before = read(); toggle(); time.sleep(lead); live = recording()
    for i in ids: play(REPO / "tests/fixtures/speech" / CLIPS[i]["file"]).wait(); time.sleep(.25)
    time.sleep(tail); toggle(); after = settle(read, before)
    got = after[len(before):] if after.startswith(before) else after
    return got, " ".join(CLIPS[i]["reference"] for i in ids), live


SHORT, LONGER = ["84-121123-0000"], ["1462-170138-0000"]
def suite(label, targets, toggle=toggle_key, clips=(SHORT, LONGER, ["1919-142785-0000"])):
    for t in targets:
        opener, read, close = TARGETS[t]; name = opener()
        if not name: check(f"{label}: {t}", None, "the app didn't open, so nothing was tried"); close(); continue
        for n, ids in enumerate(clips):
            got, ref, live = dictate(read, ids, toggle); e = wer(ref, got)
            check(f"{label}: {name} #{n + 1}", e <= .34 and "[2~" not in got, f"live={live} wer={e:.2f} got={got!r}")
            if e > .34: q.shot(f"{label}-{t}-{n + 1}".replace(" ", "-").replace(":", ""))
        close()


# ── The person's journey ────────────────────────────────────────────────
def voco_pid(): return me("pgrep -x voco | head -1 | grep . || pgrep -o -f '^/usr/bin/valgrind.* voco$'")[1]
def quit_voco(): me("pkill -x voco"); wait("VOCO to quit", lambda: not voco_pid(), 15)
def launch(entry="/usr/share/applications/VOCO.desktop", seconds=20):
    # gio exits at once; without KillMode=process systemd would then end VOCO with it.
    out = me(f"systemd-run --user --collect -q --unit=lab-voco -p KillMode=process -- gio launch {entry}")[1]
    if not wait("VOCO", voco_pid, seconds): log("launch", out); me("journalctl --user -u lab-voco --no-pager | tail -20; journalctl --user -b --no-pager | grep -i voco | tail -20", quiet=False)
def worker_ready(): return me("pgrep -f stream_worker.py")[0] == 0
def names(): return me("python3 ~/guest/ax.py names voco", 30)[1]
def press(name, seconds=20):
    if LAB.get("package") == "snap": return click_words(name, seconds)
    rc, out = me(f"python3 ~/guest/ax.py press voco {shlex.quote(name)} {seconds}", seconds + 20); log("press", name, "->", out)
    return rc == 0 or click_words(name)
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
                    q.click(x, y); log("clicked", name, "at", x, y, "scale", scale); return True
        time.sleep(1)
    log("not on the screen:", name, "|", said[:600]); return False


def install():
    if FAMILY == "fedora": sh("dnf --version; rpm -q dnf5; dnf install -y -- /nonexistent.rpm", quiet=False)
    subprocess.run(["scp", "-q", *[x if x != "-p" else "-P" for x in SSH[1:]], f"{REPO}/install", "tester@127.0.0.1:voco-install"], check=True)
    rc, out = me("cd ~ && VOCO_INSTALL_PLAIN=1 bash voco-install", 900)
    check("this branch's guided installer", rc == 0, f"exit {rc}: {out[-1500:]}")
    time.sleep(5); q.shot("after-install")
    sh("getfacl -p /dev/uinput; ls -l /dev/uinput; id tester", quiet=False)
    me("voco --check-desktop-input; echo $?; voco --check-panel; echo $?", quiet=False)
    quit_voco()
    ext = "voco-panel@sergiopesch.com"; res = REPO / "apps/desktop/src-tauri/resources"
    subprocess.run(["tar", "--owner=0", "--group=0", "-cf", REPO / "out/overlay.tar", "--transform", f"s,^{ext},usr/share/gnome-shell/extensions/{ext},;s,^voco_ibus,usr/lib/voco/ibus/voco_ibus,",
        "-C", REPO / "integrations/gnome", ext, "-C", res, "voco_ibus_engine.py", "voco_ibus_protocol.py"], check=True)
    subprocess.run(["scp", "-q", *[x if x != "-p" else "-P" for x in SSH[1:]], *map(str, (REPO / "out").iterdir()), "root@127.0.0.1:/root/"], check=True)
    rc, out = sh("cd /root && install -m755 voco /usr/bin/voco && install -m755 voco-browser-host voco-update-helper /usr/libexec/ && tar -C / -xf overlay.tar && sha256sum /usr/bin/voco; ldd /usr/bin/voco | grep 'not found'; command -v restorecon && restorecon /usr/bin/voco")
    check("this branch's program is in place", "not found" not in out, out)
    me("rm -rf ~/.config/voco; mkdir -p ~/.config/environment.d; echo VOCO_PERFORMANCE_LOG=1 > ~/.config/environment.d/voco-lab.conf; systemctl --user set-environment VOCO_PERFORMANCE_LOG=1")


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
        ok = press("Finish test"); time.sleep(3); log("after the voice test\n" + names()); q.shot("setup-2")
        ok = ok and press("Continue", 30) and press("Skip for now", 30); time.sleep(1.5); log("last screen\n" + names()); q.shot("setup-3")
        if asks and ok and press("Allow typing", 5): allow_typing(); q.shot("setup-4")
        ok = ok and (press("Done", 15) or press("Check desktop setup", 5) and press("Done", 10))
    time.sleep(2)
    folder = "~/snap/voco/current/.config/voco" if LAB.get("package") == "snap" else "~/.config/voco"
    check("setup, from first launch to Done", ok, me(f"cat {folder}/config.json")[1][:600])
    if not ok:
        q.shot("setup-stuck"); log(names()); me(f"""mkdir -p {folder}; pkill -x voco; sleep 2; echo '{{"onboardingCompleted":true,"englishSpelling":"british"}}' > {folder}/config.json""", quiet=False)
        launch("/var/lib/snapd/desktop/applications/voco_voco.desktop" if LAB.get("package") == "snap" else "/usr/share/applications/VOCO.desktop", 40); time.sleep(8)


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
    play_p = None; before = terminal_text(); toggle_key(); time.sleep(.8); play_p = play(REPO / "tests/fixtures/speech" / CLIPS[LONGER[0]]["file"]); time.sleep(5)
    q.chord("meta_l+l"); ok = wait("the lock", locked, 10, .3); time.sleep(1.5); live = recording(); at_lock = terminal_text(); play_p.wait()
    check("locking stops the dictation and its microphone", bool(ok) and not live, f"locked={ok} still recording={live}")
    toggle_key(); time.sleep(1.5); check("the shortcut does nothing while locked", not recording(), ""); q.chord("esc"); time.sleep(1)
    for _ in range(3):
        q.chord("ret"); time.sleep(3); q.type("tester"); q.chord("ret"); ok = wait("unlock", lambda: not locked(), 12, .5)
        if ok: break
    time.sleep(2)
    if not ok: q.shot("still-locked")
    check("unlock", bool(ok)); check("nothing typed after the lock", terminal_text() == at_lock, repr(terminal_text()[len(at_lock):]))
    q.click(640, 420); got, ref, live = dictate(terminal_text, SHORT); check("dictation works after unlocking", wer(ref, got) <= .34, repr(got)); close_terminal()


def held_key():
    if not open_terminal(): return
    before = terminal_text(); q.chord("meta_l+x", hold=1.6); time.sleep(.6); live = recording()
    play(REPO / "tests/fixtures/speech" / CLIPS[SHORT[0]]["file"]).wait(); time.sleep(.6)
    # Stop with Super let go late, as many people do.
    q.key("meta_l", True); time.sleep(.03); q.key("x", True); time.sleep(.06); q.key("x", False); time.sleep(.7); q.key("meta_l", False)
    got = settle(terminal_text, before)[len(before):]
    check("a held shortcut starts one dictation, Super let go late loses no words", live and wer(CLIPS[SHORT[0]]["reference"], got) <= .34 and "[2~" not in got, f"live={live} got={got!r}"); close_terminal()


def busy_stops(toggle=toggle_key, n=14):
    """Stops at every moment of the second in which the last words go out, when VOCO holds its own Shift."""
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
    check("a stop is never lost while words go out", not bad, f"{n - len(bad)} of {n}; (moment, started, still recording, text): {bad}"); close_terminal()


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


def journey_other():
    install()
    sh("dpkg -l hyprland sway 2>/dev/null | grep ^ii; rpm -q plasma-workspace kwin 2>/dev/null", quiet=False)
    wait("a calm computer", lambda: float(sh("cut -d' ' -f1 /proc/loadavg")[1].split()[0]) < .7, 240, 5); log("load", sh("cat /proc/loadavg; ps -eo pcpu,comm --sort=-pcpu | head -5")[1])
    if OTHER[DE][1]: setup()
    else:
        restart(); wait("VOCO", voco_pid, 40); setup(started=False)
    if SESSION == "wayland": bind_f8()
    restart(); check("VOCO starts at login", bool(wait("VOCO at login", voco_pid, 40)), me("cat ~/.config/autostart/*oco*")[1]); wait("worker", worker_ready, 40); time.sleep(8); q.shot("signed-in")
    me("voco --check-desktop-input; echo $?", quiet=False); key = toggle_key
    if SESSION == "wayland": key = lambda: q.chord("f8")
    suite(DE, ("terminal", "browser"), key); suite("long dictation", ("terminal",), key, clips=([i for i in CLIPS][1:6],) * (3 if DE in ("sway", "hyprland") else 1))
    if not voco_pid(): check("VOCO still runs", False, me("tail -30 ~/voco.log")[1])
    if SESSION == "x11": held_key()
    busy_stops(key)
    performance(DE); check("idle use", None, usage())
    me("journalctl --user -b --no-pager | grep -iE 'voco' | grep -viE 'systemd|performance' | tail -40", quiet=False)
    sh("tail -40 ~tester/voco.log ~tester/session.log 2>/dev/null; coredumpctl list --no-pager 2>/dev/null | tail -5; coredumpctl info --no-pager 2>/dev/null | head -80; ls /var/crash 2>/dev/null; dmesg | tail -5", quiet=False)


def probe():
    """Hyprland: which windows get VOCO's pastes, and what a person's own keys do there."""
    install(); me("""mkdir -p ~/.config/voco; echo '{"onboardingCompleted":true,"englishSpelling":"british"}' > ~/.config/voco/config.json""")
    restart(); wait("VOCO", voco_pid, 40); wait("worker", worker_ready, 40); time.sleep(8); toggle = lambda: q.chord("f8")
    def one(label):
        me("rm -f /tmp/lab-term.jsonl"); app("env WAYLAND_DEBUG=1 sh -c 'exec foot python3 /home/tester/guest/term.py 2>/tmp/foot.log'", "lab-term")
        wait("terminal", lambda: me("pgrep -f guest/term.py")[0] == 0, 30); time.sleep(3); q.click(640, 420); time.sleep(.6)
        me("hyprctl activewindow | head -14; echo; hyprctl clients | grep -E 'Window|focusHistory|mapped|hidden'", quiet=False)
        got, ref, live = dictate(terminal_text, SHORT, toggle); check(f"{label}: dictation", wer(ref, got) <= .34, f"live={live} got={got!r}")
        me("grep -vE 'frame|wl_buffer|wl_surface|motion|presentation|wl_shm|callback|delete_id' /tmp/foot.log | tail -45 | cut -c1-200", quiet=False)
        b = terminal_text(); q.chord("a"); time.sleep(.4); q.chord("shift+insert"); time.sleep(.6); g = terminal_text()[len(b):]; check(f"{label}: a person's own a, then Shift+Insert", g.startswith("a") and len(g) > 1, repr(g))
        b = terminal_text(); log("asked by hand:", me("hyprctl dispatch sendshortcut 'SHIFT,code:118, '; sleep .5; hyprctl dispatch sendshortcut 'SHIFT,code:118,activewindow'")[1], repr(terminal_text()[len(b):]))
        b = terminal_text(); q.q("input-send-event", events=[{"type": "abs", "data": {"axis": "x", "value": 9000}}, {"type": "abs", "data": {"axis": "y", "value": 9000}}]); time.sleep(.3); q.click(300, 300); time.sleep(.4)
        got, ref, live = dictate(terminal_text, SHORT, toggle); check(f"{label}: after moving the pointer and a click", wer(ref, got) <= .34, repr(got)); close_terminal()
    me("hyprctl version | head -4", quiet=False)
    one("first terminal"); one("second terminal")
    open_browser(); got, ref, live = dictate(browser_text, SHORT, toggle); check("Firefox", wer(ref, got) <= .34, repr(got)); close_browser(); me("hyprctl clients", quiet=False); one("terminal after Firefox"); one("one more")


def stress():
    """Long dictations one after another until VOCO ends or the time is up, then how it ended."""
    install(); me("""mkdir -p ~/.config/voco; echo '{"onboardingCompleted":true,"englishSpelling":"british"}' > ~/.config/voco/config.json""")
    sh("printf 'kernel.core_pattern=|/usr/lib/systemd/systemd-coredump %P %u %g %s %t %c %h %d %F\\n' > /dev/null; mkdir -p /etc/systemd/coredump.conf.d; printf '[Coredump]\\nProcessSizeMax=8G\\nExternalSizeMax=8G\\n' > /etc/systemd/coredump.conf.d/a.conf; apt-get install -yq gdb strace >/dev/null 2>&1")
    copy = lambda a, b: subprocess.run(["scp", "-q", *[x if x != "-p" else "-P" for x in SSH[1:]], str(a), f"{b}"], check=True)
    if LAB.get("asan"):
        copy(f"{REPO}/out/voco-asan", "root@127.0.0.1:/root/voco-asan"); sh("install -m755 /root/voco-asan /usr/bin/voco; rm /root/voco-asan; apt-get install -yq --no-install-recommends llvm >/dev/null 2>&1", timeout=400)
    if LAB.get("valgrind"):
        subprocess.run(["gcc", "-shared", "-fPIC", "-O1", f"{REPO}/lab/guest/noseccomp.c", "-o", str(W / "noseccomp.so"), "-ldl"], check=True)
        copy(W / "noseccomp.so", "root@127.0.0.1:/usr/local/lib/noseccomp.so"); sh("apt-get install -yq --no-install-recommends valgrind libc6-dbg >/dev/null 2>&1; valgrind --version", timeout=400, quiet=False)
    env = "LD_PRELOAD=/usr/local/lib/noseccomp.so" if LAB.get("valgrind") else "ASAN_OPTIONS=detect_leaks=0:detect_odr_violation=0:quarantine_size_mb=512:abort_on_error=1:symbolize=1" if LAB.get("asan") else "MALLOC_PERTURB_=165 GLIBC_TUNABLES=glibc.malloc.check=3 LD_PRELOAD=libc_malloc_debug.so.0" if LAB.get("check") else "A=1"
    tool = "valgrind --log-file=/home/tester/valgrind.%p --num-callers=30 --max-stackframe=4000000 --fair-sched=yes --error-limit=no" if LAB.get("valgrind") else ""
    # The tray library's fallback for a desktop without a tray host reads past an array, so the bar comes first.
    (W / "start-voco").write_text(f"#!/bin/bash\nsleep 6\n{env} VOCO_PERFORMANCE_LOG=1 RUST_LOG={LAB.get('log', 'info')} {tool} voco >> ~/voco.log 2>&1\necho \"voco ended with $?\" >> ~/voco.log\n"); (W / "start-voco").chmod(0o755)
    copy(W / "start-voco", "tester@127.0.0.1:start-voco"); sh("sync; cat ~/start-voco", "tester", quiet=False)
    restart(); wait("VOCO", voco_pid, 90); wait("worker", worker_ready, 90); time.sleep(8); first = voco_pid()
    log("voco runs with", sh(f"tr '\\0' '\\n' < /proc/{first}/environ | grep -E '^(ASAN|MALLOC|LD_|GLIBC)'")[1])
    if LAB.get("trace"): sh(f"systemd-run -q --unit=lab-trace strace -f -tt -e trace=exit_group,kill,tgkill,rt_sigqueueinfo -e signal=all -o /root/trace -p {first}")
    ids, n, bad = [i for i in CLIPS][1:6], 0, 0; end = time.monotonic() + 60 * LAB.get("minutes", 25); toggle = lambda: q.chord("f8")
    open_terminal(); fds = lambda: me(f"ls /proc/{first}/fd | wc -l; for p in $(pgrep -x sway) $(pgrep -x foot); do ls /proc/$p/fd | wc -l; done; grep VmRSS /proc/{first}/status")[1].replace("\n", " ")
    log("open files of voco, sway, foot; memory:", fds())
    while time.monotonic() < end and voco_pid() == first:
        if LAB["stress"] == 2:   # the sequence VOCO once ended in: Firefox opens, takes words, closes, then a terminal
            close_terminal(); open_browser(); [dictate(browser_text, c, toggle) for c in (SHORT, LONGER)]; close_browser(); open_terminal()
        got, ref, live = dictate(terminal_text, ids, toggle); n += 1; e = wer(ref, got); bad += e > .34
        log(n, f"live={live} wer={e:.2f}", fds())
        if bad and LAB.get("stop_at_bad"):
            if voco_pid() != first: break
            q.shot("frozen"); web = me("pgrep -n WebKitWebProces")[1]; log("frozen: voco", first, "web process", web, repr(got[-200:]))
            sh("date -u; apt-get install -yq gdb strace >/dev/null 2>&1; ps -eLo pid,tid,comm,stat,pcpu,time,wchan:28 | grep -iE 'voco|webk|gmain|gdbus|tokio' | head -90; ss -xp | grep -iE 'voco|webk' | head -30; ls -l /proc/%s/fd | cut -c40-200" % first, quiet=False, timeout=300, keep=30000)
            for p in (first, web): sh(f"timeout 4 strace -f -tt -s 60 -p {p} 2>&1 | grep -v resumed | tail -70 | cut -c1-200", quiet=False, timeout=60, keep=20000)
            sh(f"gdb -batch -p {first} -iex 'set debuginfod enabled off' -ex 'thread apply all bt 16' 2>/dev/null | grep -vE '^\\[New|debuginfo' | cut -c1-200 | tail -330", quiet=False, timeout=300, keep=60000)
            sh(f"gdb -batch -p {web} -iex 'set debuginfod enabled off' -ex 'thread apply all bt 30' -ex 'info sharedlibrary' 2>/dev/null | grep -vE '^\\[New|debuginfo' | cut -c1-200 | tail -330", quiet=False, timeout=300, keep=60000)
            sh(f"DEBUGINFOD_URLS=https://debuginfod.debian.net timeout 1100 gdb -batch -p {web} -iex 'set debuginfod enabled on' -ex 'bt 45' 2>/dev/null | cut -c1-260 | tail -60", quiet=False, timeout=1200, keep=30000)
            break
    alive = voco_pid() == first
    check(f"VOCO outlives {n} long dictations", alive and not bad, f"alive={alive} bad={bad}")
    if not alive: q.shot("ended")
    sh("tail -n +7 $(ls -S ~tester/valgrind.* | head -1) | grep -v Warning | head -400 | cut -c1-200", quiet=False, timeout=60, keep=60000) if LAB.get("valgrind") else None
    sh(r"""f=$(find ~tester/.local/state/voco -name performance.jsonl); tail -c 3000000 $f | grep -vE 'resource_sample|audio_level' | cut -c1-420 | sed -E 's/"(run_id|schema|stream_session_hash|writer_observed_us|dropped_events|clock_domain|destination_content_observation|sample_observation_scope)":[^,}]*,?//g' | tail -160""", quiet=False, timeout=60, keep=60000)
    for c in ("tail -170 ~tester/voco.log | cut -c1-240", "tail -60 ~tester/session.log", "tail -40 /root/trace", "coredumpctl list --no-pager | tail", "coredumpctl info --no-pager | head -150", "dmesg | grep -v audit | tail", "journalctl -b --no-pager | grep -iE 'voco|sway|oom|killed' | tail -40"):
        sh(c, quiet=False, timeout=200, keep=30000)
    if not alive: sh("""coredumpctl dump -o /root/core voco >/dev/null 2>&1; export DEBUGINFOD_URLS=https://debuginfod.debian.net; gdb -batch -iex "set debuginfod enabled on" -x /home/tester/guest/heap.py /usr/bin/voco /root/core 2>&1 | grep -vE "^\\[New LWP|Downloading" | tail -400 | cut -c1-200""", quiet=False, timeout=900, keep=60000)
    if not alive: sh("DEBUGINFOD_URLS=https://debuginfod.debian.net coredumpctl gdb -A '-batch -iex \"set debuginfod enabled on\" -ex \"thread apply all bt 25\"' 2>/dev/null | tail -330 | cut -c1-260", quiet=False, timeout=900, keep=60000)


def journey_snap():
    """The Snap Store's VOCO, then the same snap with this branch's program mounted over its own."""
    rc, out = sh("snap install voco 2>&1; snap list voco; snap connections voco", timeout=600, quiet=False); check("snap install voco", rc == 0, out[-300:])
    for label in ("store", "branch")[LAB.get("only_branch", 0):]:
        if label == "branch":
            subprocess.run(["scp", "-q", *[x if x != "-p" else "-P" for x in SSH[1:]], f"{REPO}/out/voco", "root@127.0.0.1:/root/"], check=True)
            quit_voco(); me("rm -rf ~/snap/voco"); rc, out = sh("install -m755 /root/voco /var/lib/lab-voco; mount --bind /var/lib/lab-voco $(readlink -f /snap/voco/current)/usr/bin/voco; /usr/lib/snapd/snap-discard-ns voco; snap run --shell voco -c 'sha256sum $SNAP/usr/bin/voco'; sha256sum /root/voco", quiet=False)
            check("this branch's program runs in the snap", len(set(re.findall(r"[0-9a-f]{64}", out))) == 1, out)
        launch("/var/lib/snapd/desktop/applications/voco_voco.desktop", 40); setup(started=False)
        if SESSION == "wayland": time.sleep(2); me("dconf dump /org/gnome/settings-daemon/plugins/media-keys/", quiet=False)
        suite("snap " + label, ("terminal", "editor", "browser")); suite(f"snap {label} long", ("terminal",), clips=([i for i in CLIPS][1:6],)); held_key(); busy_stops(n=LAB.get("stops", 14)); rc, out = me("sleep 2; dconf dump /org/gnome/settings-daemon/plugins/media-keys/"); check("no shortcut with Shift is left", "voco-shift" not in out, out); lock_test(); check("idle use", None, usage())
    restart(); check("the snap starts at login", bool(wait("VOCO at login", voco_pid, 60))); time.sleep(8); suite("snap after a restart", ("terminal",))
    sh("journalctl -b --no-pager | grep -E 'apparmor=.DENIED.*voco' | tail -8; coredumpctl list --no-pager 2>/dev/null | tail -5", quiet=False)


def journey():
    install(); setup(); restart()
    check("VOCO starts at login", bool(wait("VOCO at login", voco_pid, 40)), me("cat ~/.config/autostart/*oco*")[1]); wait("worker", worker_ready, 40); time.sleep(8); q.shot("signed-in")
    me("voco --check-desktop-input; echo $?; voco --check-panel; echo $?", quiet=False)
    check("no microphone open while idle", not recording())
    check("idle use", None, usage())
    suite("shortcut", ("terminal", "editor", "browser"))
    long_ids = [i for i in CLIPS][1:6]; suite("long dictation", ("terminal",), clips=(long_ids,))
    held_key(); busy_stops(); lock_test(); performance("panel"); check("use after dictating", None, usage(10))
    me("journalctl --user -b --no-pager | grep -iE 'voco' | grep -viE 'systemd|performance' | tail -40", quiet=False)
    if SESSION == "wayland":
        # Without the panel: VOCO's own keyboard types, and GNOME's keyboard shortcut runs voco --toggle.
        me("""gnome-extensions disable voco-panel@sergiopesch.com; S=org.gnome.settings-daemon.plugins.media-keys; P=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/lab
gsettings set $S custom-keybindings "['${P}1/','${P}2/']"; for i in 1 2; do gsettings set $S.custom-keybinding:${P}$i/ name lab$i; gsettings set $S.custom-keybinding:${P}$i/ command 'voco --toggle'; done
gsettings set $S.custom-keybinding:${P}1/ binding '<Super>x'; gsettings set $S.custom-keybinding:${P}2/ binding '<Shift><Super>x'"""); time.sleep(4)
        suite("without the panel", ("terminal", "editor", "browser"), clips=(SHORT, LONGER)); busy_stops(); performance("own keyboard")
    sh("ausearch -m avc -ts boot 2>/dev/null | grep -i voco | tail; coredumpctl list --no-pager 2>/dev/null | tail -5; ls /var/crash 2>/dev/null", quiet=False)
    quit_voco(); rc, out = sh("(command -v apt-get >/dev/null && apt-get remove -yq voco || dnf -yq remove voco) 2>&1 | tail -3; for p in /usr/lib/voco /usr/share/voco /usr/bin/voco /usr/lib/udev/rules.d/70-voco-uinput.rules /usr/share/applications/VOCO.desktop; do test -e $p && echo LEFT $p; done; true", timeout=200)
    check("removal leaves nothing behind", "LEFT" not in out, out)
    update()


def update():
    """Install update's root half, on real releases: 2026.0.81 installed, 2026.0.82 downloaded, this branch's helper."""
    old, new = ("voco-2026.0.81-1.x86_64.rpm", "voco-2026.0.82-1.x86_64.rpm") if FAMILY == "fedora" else ("voco_2026.0.81_amd64.deb", "voco_2026.0.82_amd64.deb")
    u = "https://github.com/sergiopesch/voco/releases/download/voco.2026.0."
    rc, out = me(f"mkdir -m700 ~/update && cd ~/update && wget -q {u}82/{new} {u}82/voco_checksums.txt {u}82/voco_checksums.txt.asc && chmod 600 * && cd /tmp && wget -q {u}81/{old} && ls -l ~/update", 400); log(out)
    rc, out = sh(f"export DEBIAN_FRONTEND=noninteractive; $(command -v apt-get || command -v dnf) install -y /tmp/{old} 2>&1 | tail -2; ls -l /usr/libexec/voco-update-helper; [ {FAMILY} = fedora ] && PKEXEC_UID=$(id -u tester) /usr/libexec/voco-update-helper /home/tester/update 2026.0.82; echo released helper $?; install -m755 /root/voco-update-helper /usr/libexec/; PKEXEC_UID=$(id -u tester) /usr/libexec/voco-update-helper /home/tester/update 2026.0.82; echo helper exit $?", timeout=600)
    check("Install update from 2026.0.81", "helper exit 0" in out, out[-1800:])


def soak():
    """The shipped way of starting VOCO, then long dictations one after another."""
    install(); setup(); restart(); wait("VOCO at login", voco_pid, 60); wait("worker", worker_ready, 60); time.sleep(8); first = voco_pid()
    ids, n, bad = [i for i in CLIPS][1:6], 0, 0; end = time.monotonic() + 60 * LAB.get("minutes", 30); open_terminal()
    while time.monotonic() < end and voco_pid() == first:
        got, ref, live = dictate(terminal_text, ids); n += 1; e = wer(ref, got); bad += e > .34
        log(n, f"live={live} wer={e:.2f}", me(f"ls /proc/{first}/fd | wc -l; ls /proc/{first}/task | wc -l; grep VmRSS /proc/{first}/status")[1].replace("\n", " "))
    alive = voco_pid() == first; check(f"VOCO outlives {n} long dictations", alive and not bad, f"alive={alive} bad={bad}")
    check("idle use after them", None, usage())
    sh("coredumpctl list --no-pager 2>/dev/null | tail -5; ls /var/crash 2>/dev/null", quiet=False)


host_audio()
try:
    prepare(); desktop(); (probe if LAB.get('probe') else soak if LAB.get('soak') else stress if LAB.get('stress') else journey_snap if LAB.get('package') == 'snap' else journey if DE == 'gnome' else journey_other)()
except SystemExit: raise
except Exception as e:
    import traceback; traceback.print_exc(); check("lab", False, repr(e))
    try: q.shot("exception")
    except Exception: pass
summary(); qemu.kill()
sys.exit(any(ok is False for _, ok, _ in RESULTS))
