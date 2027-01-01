"""Shared hands for the packaging scenarios, not a scenario itself: a person at a terminal (a pseudo-terminal whose
prompts are answered, where Ctrl+C is pressed or the window closed), network faults, a full disk, held locks, and what
the package manager says is installed."""
import json, re, shlex, time
import vmlib as L

APT = L.FAMILY != "fedora"
RELEASED = "2026.0.82"     # the release the branch's installer installs
EARLIER = "2026.0.81"
BOX = "/dev/shm/pkg"       # the scenarios' own files in the computer: not on the disks they fill
INSTALLER = "/home/tester/voco-install"
PASSWORD = "tester"


# ── A person at a terminal ──────────────────────────────────────────────
DRIVER = r'''
import sys, os, pty, json, time, re, select, signal, fcntl, termios, struct, subprocess
spec = json.load(open(sys.argv[1]))
env = dict(os.environ)
for k in spec.get("unset", []): env.pop(k, None)
env.update(spec.get("env", {}))
t0 = time.monotonic(); limit = spec.get("timeout", 600)
def finish(status, timed, events, leftover):
    json.dump({"status": status, "seconds": round(time.monotonic() - t0, 1), "timed_out": timed, "events": events, "leftover": leftover}, open(spec["result"], "w")); sys.exit(0)
def session_members(sid):
    found = []
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            s = open(f"/proc/{p}/stat").read().rsplit(")", 1); f = s[1].split()
            if int(f[3]) == sid and f[0] != "Z": found.append(f"{p} {s[0].split('(', 1)[1]}")
        except (OSError, IndexError, ValueError): pass
    return found
if spec.get("pipe"):     # no terminal at all: output into a pipe, nothing to read
    p = subprocess.Popen(spec["argv"], env=env, stdin=subprocess.DEVNULL, stdout=open(spec["raw"], "wb"), stderr=subprocess.STDOUT, cwd=spec.get("cwd"), start_new_session=True)
    try: p.wait(timeout=limit); timed = False
    except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGKILL); p.wait(); timed = True
    time.sleep(1); finish(p.returncode, timed, [], session_members(p.pid))
pid, fd = pty.fork()
if pid == 0:
    fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", spec.get("rows", 30), spec.get("cols", 100), 0, 0))
    if spec.get("cwd"): os.chdir(spec["cwd"])
    try: os.execvpe(spec["argv"][0], spec["argv"], env)
    except OSError as e: print("could not start:", e); os._exit(127)
ESC = re.compile(rb"\x1b_[^\x1b]*\x1b\\|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[78=>]")
out = open(spec["raw"], "wb"); plain = ""; answered_at = 0; events = []; closed = False; timed = False; status = None; gone = None
answers = [dict(a, n=0) for a in spec.get("answers", [])]
late = spec.get("replies"); asked = None     # a terminal that answers what it is, and how big, only after so many seconds
acts = [dict(a, armed=None, done=False) for a in spec.get("acts", [])]
while True:
    now = time.monotonic() - t0
    if now > limit: timed = True; break
    if status is None:
        w, st = os.waitpid(pid, os.WNOHANG)
        if w: status = os.waitstatus_to_exitcode(st); gone = now
    if gone is not None and now - gone > 1.0: break
    chunk = b""
    if not closed:
        try:
            if select.select([fd], [], [], .05)[0]: chunk = os.read(fd, 65536)
        except OSError:
            if status is not None: break
            time.sleep(.05)
    else: time.sleep(.05)
    if chunk:
        if late is not None and b"\x1b[c" in chunk and asked is None: asked = now
        out.write(chunk); out.flush(); plain += ESC.sub(b"", chunk).decode("utf-8", "replace")
        if len(plain) > 400000: cut = len(plain) - 200000; plain = plain[cut:]; answered_at = max(0, answered_at - cut)
    if asked is not None and asked >= 0 and now >= asked + late:
        os.write(fd, b"\x1b[6;16;8t\x1b[4;480;720t\x1b[?61;1;21;22;28c"); asked = -1; events.append([round(now, 1), "the terminal answered"])
    for a in answers:
        if a["n"] < a.get("times", 1) and re.search(a["re"], plain[max(answered_at, len(plain) - 600):]):
            time.sleep(a.get("wait", .4)); os.write(fd, a["send"].encode()); a["n"] += 1; answered_at = len(plain); events.append([round(now, 1), "answered " + a["re"][:30]]); break
    for a in acts:
        if a["done"]: continue
        if a["armed"] is None and ((a.get("re") and re.search(a["re"], plain[-6000:])) or (not a.get("re") and now >= a.get("at", 0))): a["armed"] = now
        if a["armed"] is not None and now >= a["armed"] + a.get("delay", 0):
            a["done"] = True; events.append([round(now, 1), a["do"]])
            try:
                if a["do"] == "ctrl_c": os.write(fd, b"\x03")
                elif a["do"] == "send": os.write(fd, a["send"].encode())
                elif a["do"] == "hangup": os.close(fd); closed = True
                elif a["do"] == "term": os.kill(pid, signal.SIGTERM)
                elif a["do"] == "run": subprocess.Popen(a["run"], shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError as e: events.append([round(now, 1), f"{a['do']} failed: {e}"])
if status is None:
    for sig in (signal.SIGKILL,):
        try: os.killpg(pid, sig)
        except OSError: pass
    try: status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    except OSError: status = -999
time.sleep(.5); finish(status, timed, events, session_members(pid))
'''
ANSI = re.compile(r"\x1b_[^\x1b]*\x1b\\|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[78=>]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b\\")
def clean(raw):
    """What a person reads of a terminal's bytes: no colours or cursor moves, redrawn frames once, the drawing left out."""
    lines = []
    for l in re.split(r"[\r\n]+", ANSI.sub("", raw)):
        l = l.rstrip()
        if len(re.findall(r"[A-Za-z]", l)) < 3 or l in lines[-12:]: continue
        lines.append(l)
    return "\n".join(lines)


def own(raw):
    """What of a terminal's bytes may be the installer's own: without the marks sudo and systemd put around a command
    (OSC 3008), and without DNF's transaction, which is bold and coloured wherever DNF thinks it may."""
    raw = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", raw)
    return raw if APT else re.sub(r"(?s)(Updating and loading repositories|Repositories loaded|Package +Arch).*(Complete!|Nothing to do\.?|cancelled[^\n]*|aborted[^\n]*)", "", raw)
def codes(run):
    """The escape codes that are the installer's own, and where the first of them stands."""
    n = run.own.count("\x1b"); at = run.own.find("\x1b"); return n, f"{n} escape codes of its own, e.g. {run.own[max(0, at - 40):at + 60]!r}" if n else "none"


class Run:
    def __init__(s, label, result, raw):
        s.label, s.raw = label, raw; s.status = result.get("status"); s.seconds = result.get("seconds"); s.timed_out = result.get("timed_out")
        s.events, s.leftover = result.get("events", []), result.get("leftover", []); s.text = clean(raw); s.escapes = raw.count("\x1b"); s.own = own(raw)
    def has(s, pattern): return re.search(pattern, s.text) is not None or re.search(pattern, " ".join(s.text.split())) is not None   # also where the installer broke the line
    def tail(s, n=1400): return s.text[-n:]


COUNT = [0]
# Which installer the scenarios run: this branch's own, or another the lab holds, such as one with fixes that aren't on
# the branch yet ("params": {"packaging_common": {"installer": "lab/guest/..."}} in the run file).
SOURCE = L.LAB.get("params", {}).get("packaging_common", {}).get("installer", "install")
def setup():
    """Puts the terminal driver and the installer under test into the computer. Safe to call again."""
    L.sh(f"mkdir -p {BOX}; chmod 1777 {BOX}; cat > {BOX}/drive.py; chmod 644 {BOX}/drive.py", stdin=DRIVER)
    L.put(L.REPO / SOURCE, INSTALLER); L.sh(f"chmod 644 {INSTALLER}; echo '{SOURCE}'; sha256sum {INSTALLER}", quiet=False)


def drive(label, argv, how="session", env=None, unset=(), cols=100, rows=30, timeout=900, answers=(), acts=(), pipe=False, quiet=False, replies=.02):
    """Runs argv on a terminal and returns a Run. how: 'session' is a terminal in the person's desktop session, 'ssh' the
    person's own SSH login (nothing of the desktop in its environment), 'root' root's SSH login. replies: after how many seconds
    the terminal answers what it is and how big (real ones take a few milliseconds)."""
    COUNT[0] += 1; base = f"{BOX}/run-{COUNT[0]}"
    if L.sh(f"test -s {BOX}/drive.py && test -s {INSTALLER}")[0] != 0: setup()   # a restart empties the memory disk
    env = {"TERM": "xterm-256color", "COLORTERM": "truecolor", **(env or {})}
    env = {k: v for k, v in env.items() if v is not None}
    if how == "session": unset = (*unset, "SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")
    spec = {"argv": argv, "env": env, "unset": list(unset), "cols": cols, "rows": rows, "timeout": timeout, "answers": list(answers), "acts": list(acts),
            "pipe": pipe, "replies": replies, "raw": base + ".raw", "result": base + ".result", "cwd": "/root" if how == "root" else "/home/tester"}
    L.sh(f"cat > {base}.spec; chmod 644 {base}.spec; rm -f {base}.raw {base}.result", stdin=json.dumps(spec))
    command = f"python3 {BOX}/drive.py {base}.spec"
    if how == "session": rc, out = L.me(f"systemd-run --user --collect -q --wait -p KillMode=process --unit=pkgdrive-{COUNT[0]} -- {command}", timeout + 90)
    else: rc, out = L.sh(command, "root" if how == "root" else "tester", timeout + 90)
    try: result = json.loads(L.sh(f"cat {base}.result")[1])
    except ValueError: result = {"status": None, "seconds": None, "timed_out": True, "events": [f"the driver gave no result: rc={rc} {out[-300:]}"]}
    run = Run(label, result, L.sh(f"head -c 4000000 {base}.raw", timeout=120)[1])
    if not quiet:
        L.log(f"RUN {label}: status={run.status} seconds={run.seconds} timed_out={run.timed_out} events={run.events} leftover={run.leftover} escapes={run.escapes} raw={base}.raw\n" + run.tail(2200))
    return run


SUDO_PROMPT = r"(?i)(\[sudo[^\]\n]*\][^\n]*|password[^\n]*):\s*$"
def password(text=PASSWORD, times=1): return {"re": SUDO_PROMPT, "send": text + "\n", "times": times}
def installer(label, shell="bash", **k):
    """The branch's installer, as `bash voco-install` at a terminal."""
    k.setdefault("answers", [password()])
    return drive(label, [shell, INSTALLER], **k)


# ── What is installed ───────────────────────────────────────────────────
def state():
    """The package manager's word on VOCO: '' when it isn't installed, else e.g. 'ii 2026.0.82' (dpkg's status letters first)."""
    if APT:   # the second letter is the present state: 'un' and 'in' aren't installed, the latter only asked for
        now = L.sh("dpkg-query -W -f '${db:Status-Abbrev}${Version}\\n' voco 2>/dev/null")[1].strip(); return "" if now[1:2] == "n" else now
    return " ".join(L.sh("rpm -q --qf 'ii %{VERSION}-%{RELEASE}\\n' voco 2>/dev/null | grep '^ii'")[1].split("\n")).strip()
def installed(version=RELEASED): return state() in (f"ii {version}", f"ii {version}-1")
def health(label):
    """Whether the package manager itself is still in order, whatever happened to VOCO."""
    if APT: rc, out = L.sh("dpkg --audit 2>&1 | head -20; ls /var/lib/dpkg/updates 2>/dev/null | head; apt-get check 2>&1 | grep -E '^[EW]:' | head -5", timeout=180)
    else: rc, out = L.sh("rpm -q voco 2>&1 | grep -c . | grep -vx 1; dnf check 2>&1 | grep -iE 'duplicate|missing require|broken' | head -5", timeout=300)
    return L.check(f"{label}: the package manager is left in order", not out.strip(), out[-700:])
def stray(label, also=""):
    """Nothing of an ended installer still runs, and its downloads are gone."""
    rc, out = L.sh(f"pgrep -a -x 'wget|wget2|apt-get|dpkg|dnf|dnf5|gpgv'; du -sm /tmp/tmp.*/voco* 2>/dev/null | head -3; ls -d /tmp/tmp.*/voco* /tmp/tmp.*/ui-timer /tmp/tmp.*/apt-output 2>/dev/null | head -5 {also}")
    return L.check(f"{label}: nothing is left running or downloaded", not out.strip(), out[-600:])
def idle(seconds=240):
    """Waits until no package manager runs any more."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if L.sh("pgrep -x 'apt-get|dpkg|dnf|dnf5|rpm'")[0] != 0: return True
        time.sleep(3)
    L.log("still at work:", L.sh("pgrep -a -x 'apt-get|dpkg|dnf|dnf5|rpm'")[1]); return False
def logs():
    """The private logs installers have kept so far."""
    return set(L.sh("ls /tmp/voco-install.*.log 2>/dev/null")[1].split())
def downloads():
    """Megabytes that ended installers' download folders still take in /tmp, by folder."""
    return L.sh("for d in /tmp/tmp.*/; do ls \"$d\" 2>/dev/null | grep -qE '^(voco|ui-|apt-)' && du -sm \"$d\"; done; true")[1].strip()
def clean_person():
    """Forgets the person's VOCO: a computer that never had it, once it is removed and the person signs in again."""
    L.me("pkill -x voco; sleep 1; pkill -9 -x voco; pkill -9 -f '[s]tream_worker.py'; rm -rf ~/.config/voco ~/.local/state/voco ~/.cache/voco ~/.local/share/voco ~/.config/autostart/voco-login.desktop; gsettings reset org.gnome.shell enabled-extensions; true")
def notices_start():
    """Begins to record what any program tells the person with a desktop notification."""
    L.me("systemctl --user stop lab-pkgnotes 2>/dev/null; rm -f /tmp/pkg-notes.log; systemd-run --user --collect -q --unit=lab-pkgnotes -- sh -c \"exec stdbuf -oL dbus-monitor --session \\\"interface='org.freedesktop.Notifications',member='Notify'\\\" > /tmp/pkg-notes.log 2>&1\"; sleep .7")
def notices():
    """The notifications since notices_start(), each one once: their titles and texts."""
    lines = L.me("grep -E '^   string \"' /tmp/pkg-notes.log 2>/dev/null | cut -c12-700")[1].splitlines(); seen = []
    for l in (l.strip().rstrip('"') for l in lines):
        if len(l) > 12 and not l.startswith(("dialog-", "/", "file:")) and l not in seen: seen.append(l)
    return seen
UUID = "voco-panel@sergiopesch.com"
def companion():
    """The GNOME panel's version as GNOME Shell loaded it, the one on the disk, and VOCO's own word on it."""
    loaded = re.search(r"'version-name': <'(\d+)'>", L.me(f"gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell --method org.gnome.Shell.Extensions.GetExtensionInfo {UUID} 2>&1")[1])
    disk = re.search(r'"version-name": "(\d+)"', L.sh(f"cat /usr/share/gnome-shell/extensions/{UUID}/metadata.json 2>/dev/null")[1])
    return (loaded and loaded[1], disk and disk[1], L.me("voco --check-panel 2>&1 | tail -2")[1].strip())
def remove(purge=False, quit=True):
    """Takes VOCO off again with the package manager, after ending any VOCO that runs (unless quit is False)."""
    if quit: L.me("pkill -x voco; true")
    if APT: return L.sh(f"export DEBIAN_FRONTEND=noninteractive; apt-get {'purge' if purge else 'remove'} -y voco 2>&1 | tail -6", timeout=600)
    return L.sh("dnf remove -y voco 2>&1 | tail -8", timeout=600)
def fetch_release(version, folder="/root/rel"):
    """Brings a published release's package and signed checksums into the computer once. Returns the package's path there."""
    name = f"voco-{version}-1.x86_64.rpm" if not APT else f"voco_{version}_amd64.deb"; base = f"https://github.com/sergiopesch/voco/releases/download/voco.{version}"
    rc, out = L.sh(f"mkdir -p {folder}/{version} && cd {folder}/{version} && for f in {name} voco_checksums.txt voco_checksums.txt.asc; do [ -s $f ] || wget -q --tries=3 -O $f {base}/$f || echo FAILED $f; done; ls -l", timeout=900)
    L.check(f"the published {version} could be fetched for the test", "FAILED" not in out, out[-400:])
    return f"{folder}/{version}/{name}"
def pm(path, extra=""):
    """Puts a package file's own contents in place with APT or DNF as root: a new install, an upgrade, the same version
    again or an earlier one. Returns (status, the end of the output)."""
    if APT: return L.sh(f"export DEBIAN_FRONTEND=noninteractive; apt-get install -y --allow-downgrades --reinstall {extra} {path} 2>&1 | tail -30; exit ${{PIPESTATUS[0]}}", timeout=900)
    return L.sh(f"""cur=$(rpm -q --qf '%{{VERSION}}-%{{RELEASE}}' voco 2>/dev/null) || cur=; new=$(rpm -qp --qf '%{{VERSION}}-%{{RELEASE}}' {path} 2>/dev/null); verb=install
if [ -n "$cur" ]; then if [ "$cur" = "$new" ]; then verb=reinstall; elif [ "$(printf '%s\n%s\n' "$cur" "$new" | sort -V | tail -1)" = "$cur" ]; then verb=downgrade; fi; fi
echo "dnf $verb ($cur -> $new)"; dnf $verb -y {extra} {path} 2>&1 | tail -30; exit ${{PIPESTATUS[0]}}""", timeout=900)
def denials(label, since="boot"):
    """What the system's access control refused: SELinux on Fedora, AppArmor on Ubuntu and Debian."""
    if APT: out = L.sh("journalctl -k -b --no-pager 2>/dev/null | grep -E 'apparmor=\"DENIED\"' | grep -iE 'voco|stream_worker' | cut -c1-300 | tail -8")[1]
    else: out = L.sh(f"getenforce; ausearch -m avc,user_avc,selinux_err -ts {since} 2>/dev/null | grep -E 'denied' | grep -vE 'comm=\"(sshd|sshd-session|systemd-run|qemu-ga)' | cut -c1-330 | sort | uniq -c | sort -rn | head -12", timeout=120)[1]
    lines = [l for l in out.splitlines() if "denied" in l.lower()]
    return L.check(f"{label}: the system's access control refused nothing", not lines, out[-1500:])


# ── Faults ──────────────────────────────────────────────────────────────
def net(out="", inp=""):
    """Puts nftables rules in the way of the computer's traffic: out on what it sends, inp on what it receives."""
    rules = f"table inet labcut\ndelete table inet labcut\ntable inet labcut {{\n chain o {{ type filter hook output priority -10; policy accept; {out} }}\n chain i {{ type filter hook input priority -10; policy accept; {inp} }}\n}}\n"
    rc, o = L.sh("nft -f -", stdin=rules)
    if rc: L.check("the lab can set a network fault (nftables)", False, o[-400:])
    return rc == 0
def net_clear(): L.sh("nft delete table inet labcut 2>/dev/null; sed -i '/# labpin$/d' /etc/hosts; resolvectl flush-caches 2>/dev/null; true")
GITHUB = ("github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com", "raw.githubusercontent.com")
def pin_github():
    """Fixes GitHub's names to the addresses they have now, and returns those addresses, so a rule can let only them through."""
    ips = []
    for name in GITHUB:
        got = L.sh(f"getent ahostsv4 {name} | awk '{{print $1}}' | sort -u")[1].split()
        if got: ips += got; L.sh(f"echo '{got[0]} {name} # labpin' >> /etc/hosts")
    return sorted(set(ips))
def only_github():
    """Every web address but GitHub's refuses connections: the distribution's package sources are unreachable."""
    ips = pin_github()
    return net(out=f"ip daddr != {{ {', '.join(ips)} }} tcp dport {{ 80, 443 }} reject with tcp reset; meta nfproto ipv6 tcp dport {{ 80, 443 }} reject with tcp reset;") and ips


def free_mb(folder): return int(L.sh(f"stat -f -c '%f %S' {folder} | awk '{{print int($1*$2/1048576)}}'")[1].strip() or 0)
def fstype(folder): return L.sh(f"findmnt -n -o FSTYPE -T {folder}")[1].strip()
SHRUNK = {}
def fill(folder, leave_mb):
    """Leaves only leave_mb megabytes free under folder (for root too): a memory disk is made smaller, another is filled."""
    if fstype(folder) == "tmpfs":
        where = L.sh(f"findmnt -n -o TARGET -T {folder}")[1].strip(); size, used = (int(x) for x in L.sh(f"df -B1M --output=size,used {where} | tail -1")[1].split())
        SHRUNK.setdefault(where, size); L.sh(f"mount -o remount,size={used + leave_mb}M {where}")
    else:
        n = free_mb(folder) - leave_mb
        # In pieces, without copy on write or compression: one piece of 24 GB was refused on Fedora's btrfs, and zeros shrink to nothing there.
        if n > 0: L.sh(f"mkdir -p {folder}/lab-fill.d; chattr +C {folder}/lab-fill.d 2>/dev/null; cd {folder}/lab-fill.d; left={n}; i=0; while [ $left -gt 0 ]; do i=$((i+1)); m=$((left < 1024 ? left : 1024)); fallocate -l ${{m}}M $i || break; left=$((left-m)); done; sync", timeout=900)
    L.sh(f"df -h {folder} | tail -1", quiet=False); return free_mb(folder)
def unfill(folder):
    L.sh(f"rm -rf {folder}/lab-fill.d {folder}/lab-fill.bin")
    for where, size in list(SHRUNK.items()): L.sh(f"mount -o remount,size={size}M {where}"); del SHRUNK[where]
def tmp_is_tmpfs(): return fstype("/tmp") == "tmpfs"


HOLD = "import fcntl, sys, time\nfs = [open(p, 'a') for p in sys.argv[1:]]\n[fcntl.lockf(f, fcntl.LOCK_EX) for f in fs]\ntime.sleep(900)\n"
def hold_locks(*paths):
    """Another program holds the package manager's locks, as an automatic update does."""
    L.sh(f"cat > {BOX}/hold.py; systemctl stop lab-hold 2>/dev/null; systemctl reset-failed lab-hold 2>/dev/null; systemd-run -q --unit=lab-hold python3 {BOX}/hold.py {' '.join(paths)}; sleep 1; systemctl is-active lab-hold", stdin=HOLD, quiet=False)
def release_locks(): L.sh("systemctl stop lab-hold 2>/dev/null; true")


def unit(pid=None):
    """The systemd unit VOCO runs in, and that unit's rule for when memory runs out ('' outside the person's own systemd)."""
    pid = pid or L.voco_pid()
    out = L.me(f"g=$(cut -d: -f3 /proc/{pid}/cgroup); u=$(basename \"$g\"); case $g in */user@*) echo \"$u|$(systemctl --user show \"$u\" -p OOMPolicy --value)\";; *) echo \"$u|\";; esac")[1].strip() if pid else "|"
    return tuple(next((l for l in out.splitlines() if "|" in l), "|").rsplit("|", 1))


def sudo_rule(kind):
    """How sudo treats the person: 'free' (no password, as the lab makes it), 'password' (the usual desktop), 'none' (not in sudoers)."""
    L.sh("mkdir -p /root/sudoers.off; mv /etc/sudoers.d/90-cloud-init-users /root/sudoers.off/ 2>/dev/null; rm -f /etc/sudoers.d/lab-tester; gpasswd -d tester sudo 2>/dev/null; gpasswd -d tester wheel 2>/dev/null; true")
    if kind == "free": L.sh("echo 'tester ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/lab-tester; chmod 440 /etc/sudoers.d/lab-tester")
    if kind == "password": L.sh("echo 'tester ALL=(ALL) ALL' > /etc/sudoers.d/lab-tester; chmod 440 /etc/sudoers.d/lab-tester")
    L.sh("rm -rf /run/sudo/ts/* /var/run/sudo-rs/ts/* /var/db/sudo/lectured/* 2>/dev/null; true")
def admin(on=True):
    """Makes the person an administrator for polkit (the sudo or wheel group), as a desktop's first user is."""
    group = "sudo" if APT else "wheel"
    L.sh(f"{'gpasswd -a' if on else 'gpasswd -d'} tester {group}; id tester", quiet=False)


def hide(*programs):
    """Takes programs out of the way, as on a system that doesn't have them. show() brings them back."""
    for p in programs: L.sh(f"for d in /usr/bin /bin /usr/sbin /usr/local/bin; do [ -e $d/{p} ] && [ ! -e $d/{p}.lab-hidden ] && mv $d/{p} $d/{p}.lab-hidden; done; hash -r; command -v {p}", quiet=False)
def show(*programs):
    for p in programs: L.sh(f"for d in /usr/bin /bin /usr/sbin /usr/local/bin; do [ -e $d/{p}.lab-hidden ] && mv $d/{p}.lab-hidden $d/{p}; done; true")


def mend():
    """Undoes every fault this file can set, so one scenario's failure doesn't become the next one's."""
    net_clear(); release_locks(); show("wget", "gpgv", "sudo"); sudo_rule("free")
    for d in ("/", "/tmp", "/var/tmp"): unfill(d)
    L.sh("systemctl stop lab-free lab-cut 2>/dev/null; true")
    L.sh("tc qdisc del dev $(ip -o route get 1.1.1.1 | sed 's/.* dev \\([^ ]*\\).*/\\1/') ingress 2>/dev/null; rm -f /var/lib/dpkg/updates/0001; true")


def step(name, f, *a):
    """One part of a scenario: a failure in it is recorded and the rest still runs."""
    L.log("──", name)
    try: return f(*a)
    except SystemExit: raise
    except Exception as e:
        import traceback; traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)); L.q.shot("exception-" + re.sub(r"[^a-z0-9]+", "-", name.lower())[:40])
    finally:
        try: mend()
        except Exception as e: L.log("mend failed", e)


def quote(s): return shlex.quote(s)
def sleep(s): time.sleep(s)


def run(P):
    L.note("packaging_common", "holds the packaging scenarios' shared helpers; it tests nothing itself")
