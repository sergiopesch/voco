"""The guided installer the way a person meets it. First in the desktop's own terminal, with sudo asking for the password
and the password typed on the keyboard, from whatever state an earlier Ctrl+C left; then first-run setup, a restart and a
dictation. Then the same release again in every other place the installer can be run while VOCO runs: the session, the
person's SSH login, root's SSH login, under sudo, with no terminal, without colour, dumb, narrow, short, and in German.
Any package will do; runs well after packaging_install_faults, which leaves no VOCO behind."""
import re, time
import vmlib as L
from scenarios import packaging_common as C

AFTER = False
# A recorder of our own: Fedora's desktop has no script(1). The installer gets a terminal of the window's size inside it.
REC = """import os, pty, sys
out = open(sys.argv[1], "wb", 0); size = os.get_terminal_size(0)
def read(fd): data = os.read(fd, 65536); out.write(data); return data
sys.exit(os.waitstatus_to_exitcode(pty.spawn(["bash", "-c", f"stty rows {size.lines} cols {size.columns}; exec bash {sys.argv[2]}"], read)))
"""
WRAP = f"""#!/bin/bash
cd ~
python3 ~/pkg-rec.py {C.BOX}/desk.typescript {C.INSTALLER}; rc=$?
echo $rc > {C.BOX}/desk.rc
echo; echo "the installer ended with status $rc"
exec sleep 3000
"""


def desk_text(): return C.clean(L.sh(f"tail -c 300000 {C.BOX}/desk.typescript 2>/dev/null")[1])


def at_desk():
    before = C.state(); L.note("before the installer is run at the desk, the package manager says", repr(before) + " " + L.sh("dpkg --audit 2>&1 | head -5; ls /var/lib/dpkg/updates 2>/dev/null")[1] if C.APT else repr(before))
    L.quit_voco(); C.sudo_rule("password")
    L.sh("cat > /home/tester/pkg-rec.py; chown tester: /home/tester/pkg-rec.py", stdin=REC)
    L.sh(f"rm -f {C.BOX}/desk.*; cat > /home/tester/pkg-term.sh; chown tester: /home/tester/pkg-term.sh", stdin=WRAP)
    t, cmd = L.terminal_command("bash /home/tester/pkg-term.sh")
    if not cmd: return L.check("a desktop terminal to run the installer in", False, t)
    L.me("systemctl --user reset-failed lab-pkgterm 2>/dev/null; true"); L.app(cmd, "lab-pkgterm", "-p KillMode=process"); t0 = time.monotonic(); time.sleep(5); L.q.click(640, 420)
    asked = None; typed = 0; last = 0; rc = ""; shots = 0; seen_before = ""
    while time.monotonic() - t0 < 900:
        time.sleep(2); rc = L.sh(f"cat {C.BOX}/desk.rc 2>/dev/null")[1].strip(); now = time.monotonic() - t0
        if rc: break
        text = desk_text()
        if re.search(C.SUDO_PROMPT, text[-300:]) and typed < 3 and now - last > 8:
            if asked is None: asked = now; seen_before = text; L.q.shot("desk-password")
            L.q.type(C.PASSWORD + "\n"); typed += 1; last = now
        elif shots < 3 and now > (12, 30, 55)[shots]: shots += 1; L.q.shot(f"desk-progress-{shots}")
    seconds = round(time.monotonic() - t0); time.sleep(2); L.q.shot("desk-done"); text = desk_text()
    L.check(f"at the desk ({t}): the installer ends with status 0", rc == "0", f"status={rc!r} after {seconds}s, password typed {typed} time(s)\n{text[-1200:]}")
    L.check("at the desk: the password is asked for once", typed == 1, f"typed {typed} time(s), first asked after {asked}s")
    if asked is not None:
        L.note("at the desk: when the password is asked for (the page says when APT or DNF needs it)", f"asked after {asked and round(asked)}s; before it the terminal showed:\n{seen_before[-500:]}")
    shown = re.findall(r"\^\[\[[\d;?]*\w?", text); L.check("at the desk: the terminal's own answers to the installer don't show on the screen", not shown, str(shown))
    L.check("at the desk: its last words are the next step", re.search(r"Installed\. Let.s try your voice", text) is not None, text[-500:])
    L.check(f"at the desk: {C.RELEASED} is installed", C.installed(), C.state()); C.health("at the desk"); C.stray("at the desk")
    pid = L.wait("VOCO", L.voco_pid, 25); L.check("at the desk: the installer opened VOCO", bool(pid), L.me("pgrep -a voco; journalctl --user -b --no-pager | grep -i voco | tail -5")[1])
    time.sleep(8); L.q.shot("desk-voco-open"); L.log("VOCO shows\n" + L.names())
    if pid:   # the package it installs is the published one, so this is about the unit alone, not the rule for when memory runs out
        name, rule = C.unit(pid); L.check("at the desk: the VOCO that the installer opened has a systemd unit of its own, not the terminal's", bool(re.fullmatch(r"app-VOCO-\d+\.scope", name)) or name.startswith("session-"), f"{name} OOMPolicy={rule!r}")
    L.me("pkill -f 'sleep 3000'; true"); time.sleep(4)
    L.check("at the desk: VOCO stays open when the terminal is closed", bool(pid) and L.voco_pid() == pid, f"was {pid}, now {L.voco_pid()!r}; terminal still open: {L.me('pgrep -f pkg-term.sh')[1]!r}")
    C.sudo_rule("free")
    L.me("voco --version; voco --check-desktop-input; echo check-desktop-input=$?; voco --check-panel 2>&1 | tail -2; gnome-extensions list --enabled 2>/dev/null | grep -i voco; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#'", quiet=False)


def first_use():
    if not L.voco_pid(): L.launch()
    L.setup(started=False, required=True)
    L.me("ls -la ~/.config/autostart/ 2>/dev/null; cat ~/.config/autostart/voco-login.desktop 2>/dev/null", quiet=False)
    L.restart(); pid = L.ready(90); time.sleep(8)
    L.check("after the guided install and a restart VOCO starts at login", bool(pid), L.me("ls ~/.config/autostart/ 2>/dev/null")[1])
    L.canary("after the guided install")


def again(label, statuses=(0,), plain=False, opens=None, **k):
    """The installer once more over the same release, VOCO running. Returns the Run."""
    if not L.voco_pid(): L.start_voco(); L.ready(60); time.sleep(3)
    pid = L.voco_pid(); r = C.installer(label, timeout=700, quiet=True, **k); now = L.voco_pid()
    L.check(f"again, {label}: exit status {' or '.join(map(str, statuses))}", r.status in statuses and not r.timed_out, f"status={r.status} after {r.seconds}s\n{r.tail(900)}")
    L.check(f"again, {label}: {C.RELEASED} is installed and the package manager in order", C.installed() and C.health(label), C.state()); C.stray(label)
    if plain: L.check(f"again, {label}: plain lines, no escape codes of the installer's", C.codes(r)[0] == 0, C.codes(r)[1])
    L.note(f"again, {label}: the running VOCO", f"was {pid}, is {now or 'gone'}; {r.seconds}s; last words: {r.tail(330)!r}")
    if opens is False: L.check(f"again, {label}: says to open VOCO from the desktop instead of opening it", r.has(r"(?i)open VOCO"), r.tail(400))
    return r


def everywhere():
    r = again("in the session, VOCO running")
    L.check("again in the session: the VOCO that ran before still runs or a new one does", bool(L.voco_pid()), "")
    again("the person's SSH login", how="ssh", opens=False)
    again("root's SSH login", how="root", opens=False)
    r = C.drive("under sudo in the session", ["sudo", "bash", C.INSTALLER], timeout=700, answers=[C.password()])
    L.check("again, under sudo: exit status 0", r.status == 0, f"status={r.status}\n{r.tail(900)}"); L.check("again, under sudo: says to open VOCO as the regular user", r.has("(?i)open VOCO"), r.tail(400))
    L.check("again, under sudo: nothing of VOCO runs as root, nothing root-owned in the person's folders", not L.sh("pgrep -u root -a voco; find /home/tester -xdev -user root 2>/dev/null | head -5")[1].strip(), L.sh("pgrep -u root -a voco; find /home/tester -xdev -user root | head -5")[1])
    again("no terminal (output into a pipe)", plain=True, pipe=True)
    again("NO_COLOR", plain=True, env={"NO_COLOR": "1"})
    again("a dumb terminal", plain=True, env={"TERM": "dumb", "COLORTERM": None})
    again("VOCO_INSTALL_PLAIN=1", plain=True, env={"VOCO_INSTALL_PLAIN": "1"})
    r = again("a terminal 40 columns wide", cols=40)
    L.check("a terminal 40 columns wide: plain lines, nothing drawn for a wider screen", C.codes(r)[0] == 0, C.codes(r)[1])
    r = again("a colour terminal 64 by 12", cols=64, rows=12, env={"COLORTERM": None})
    r = again("a 24-bit colour terminal 64 by 23", cols=64, rows=23)
    r = again("a 24-bit colour terminal 200 by 60, no animation", cols=200, rows=60, env={"VOCO_INSTALL_NO_MOTION": "1"})
    # No terminal and a password needed: nothing can be typed, and the installer must say so rather than wait.
    C.sudo_rule("password")
    r = C.installer("no terminal, and sudo wants a password", pipe=True, timeout=400)
    L.check("no terminal and a password needed: status 1 with the reason, no wait", r.status == 1 and not r.timed_out and r.has(r"(?i)terminal|password|sudo"), f"status={r.status} after {r.seconds}s\n{r.tail(600)}")
    L.check("no terminal and a password needed: VOCO is still installed and in order", C.installed() and C.health("no terminal and a password needed"), C.state())
    # German: sudo and the package manager speak it, the installer reads their output.
    have = L.sh("locale -a | grep -i '^de_DE.utf'")[1].strip() or L.sh(("(locale-gen de_DE.UTF-8 || (sed -i 's/^# *de_DE.UTF-8/de_DE.UTF-8/' /etc/locale.gen && locale-gen)) >/dev/null 2>&1" if C.APT else "dnf -yq install glibc-langpack-de >/dev/null 2>&1") + "; locale -a | grep -i '^de_DE.utf'", timeout=300)[1].strip()
    if have:
        r = again("in German, sudo asking for the password", env={"LANG": "de_DE.UTF-8", "LC_ALL": "de_DE.UTF-8", "LANGUAGE": "de"})
        L.note("in German: what sudo asked", repr(re.findall(r"[^\n]*(?:sudo|asswor)[^\n]*", r.text)[:3]))
    else: L.note("in German: this system has no German locale to test with", "")
    C.sudo_rule("free")
    L.canary("after the installer ran a dozen more times")


def run(P):
    C.setup(); C.mend()
    for name, f in (("at the desk", at_desk), ("first use", first_use), ("everywhere", everywhere)):
        if P.get("only") and name not in P["only"]: continue
        if name in P.get("skip", []): continue
        C.step(name, f)
