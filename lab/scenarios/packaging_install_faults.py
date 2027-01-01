"""The guided installer when things go wrong, on a computer that has no VOCO yet: run by sh, without wget, gpgv or sudo,
GitHub refused, unresolvable, silent, slow or cut off mid-download, a full disk, the package manager locked or broken,
package sources unreachable, a wrong password, no sudo rights, a terminal that answers late or is closed during the
download, and Ctrl+C in the middle of the installation. Each time the exit status must be the documented one, the
message must say what to do, and nothing may be installed or left behind. Removes any VOCO there is first."""
import re, time
import vmlib as L
from scenarios import packaging_common as C

AFTER = False
PLAIN = {"TERM": "dumb", "COLORTERM": None}


def stopped(run, label, says=None, status=1, clean=True):
    """An installer that stopped: its status, its words, and that it installed and left nothing."""
    ok = L.check(f"{label}: exit status {status}", run.status == status and not run.timed_out, f"status={run.status} after {run.seconds}s timed_out={run.timed_out}\n{run.tail(700)}")
    if says: ok = L.check(f"{label}: the message says what to do ({says})", run.has(says), run.tail(900)) and ok
    if clean:
        L.check(f"{label}: VOCO is not installed", C.state() == "", C.state()); C.stray(label); C.health(label)
    return ok
def kept_log(run):
    """The private log an installer kept, when it names one."""
    m = re.search(r"(?:Details|Installation details): (\S+)", run.text)
    return L.sh(f"tail -c 1500 {m[1]}; stat -c 'mode %a owner %U' {m[1]}")[1] if m else "(no log named)"
UNPACKING = r"Package setup · [1-9]|Unpacking voco|Installing +: +voco|\] voco-0:2026|(Installing|Upgrading|Reinstalling) +voco"


def facts():
    L.sh("for p in bash wget sha256sum base64 gpgv stat sudo python3 nft tc curl script; do printf '%s=%s ' $p $(command -v $p || echo MISSING); done; echo; readlink -f /bin/sh; sudo --version 2>&1 | head -1; wget --version 2>&1 | head -1; "
         "findmnt -n -o FSTYPE,SIZE,AVAIL -T /tmp; df -h / | tail -1; cat /proc/sys/kernel/random/boot_id; getenforce 2>/dev/null; (apt-get --version || dnf --version) 2>&1 | head -1", quiet=False)
    if C.APT: L.sh("for p in wget gpgv sudo; do echo \"$p: $(dpkg-query -W -f '${Priority} ${Essential}' $p 2>&1) needed by: $(apt-cache rdepends --installed $p 2>/dev/null | tail -n +3 | head -8 | tr -s ' \\n' ' ')\"; done", quiet=False, timeout=120)
    else: L.sh("for p in wget2-wget gnupg2-verify sudo; do echo \"$p: $(rpm -q $p) needed by: $(rpm -q --whatrequires $p 2>&1 | head -6 | tr '\\n' ' ')\"; done", quiet=False, timeout=120)
    path = C.fetch_release(C.RELEASED)
    if C.APT: L.sh(f"apt-get -s install {path} 2>&1 | grep -E '^Inst |newly installed|^E:' | cut -c1-110 | head -40", quiet=False, timeout=300)
    else: L.sh(f"dnf install --assumeno {path} 2>&1 | tail -45 | cut -c1-120", quiet=False, timeout=600)


def by_sh():
    # Stopped at the download if it gets that far: bash calling itself sh still runs it on Fedora.
    r = C.installer("run by sh", shell="sh", env=PLAIN, timeout=180, acts=[{"re": r"Includes English speech|VOCO v2026", "delay": 1, "do": "ctrl_c"}])
    if r.status == 130: L.check("run by sh: the installer runs, as with bash", True, r.tail(300)); C.stray("run by sh")
    else: stopped(r, "run by sh", r"(?i)\bbash\b")


def missing_tools():
    for tool, package in (("wget", "wget"), ("gpgv", "gpgv" if C.APT else "gnupg2"), ("sudo", "sudo")):
        C.hide(tool); r = C.installer(f"without {tool}", env=PLAIN, timeout=90); C.show(tool)
        stopped(r, f"without {tool}", rf"\b{tool}\b")
        L.check(f"without {tool}: the message says how to get it", r.has(rf"(?i)(apt|dnf)(-get)? install|install {package}"), r.tail(300))
    # The same early stop in every kind of terminal: plain lines wherever colour or movement is unwelcome.
    C.hide("wget")
    for name, k in (("a dumb terminal", {"env": PLAIN}), ("a terminal 38 columns wide", {"cols": 38}), ("NO_COLOR", {"env": {"NO_COLOR": "1"}}),
                    ("output into a pipe", {"pipe": True}), ("a 24-bit colour terminal", {}), ("a colour terminal 70 by 14", {"cols": 70, "rows": 14, "env": {"COLORTERM": None}})):
        r = C.installer(f"without wget, {name}", timeout=90, quiet=True, **k)
        plain = name not in ("a 24-bit colour terminal", "a colour terminal 70 by 14")
        L.check(f"{name}: status 1, the reason readable{', no escape codes' if plain else ''}", r.status == 1 and r.has(r"\bwget\b") and not (plain and C.codes(r)[0]), f"status={r.status} {C.codes(r)[1]} {r.tail(260)!r}")
    C.show("wget")


def github_refused():
    C.net(out="tcp dport 443 reject with tcp reset;")
    r = C.installer("GitHub refuses connections, a dumb terminal", env=PLAIN, timeout=300)
    stopped(r, "GitHub refuses connections", r"Check your connection and run the installer again"); L.note("GitHub refuses connections: the kept log", kept_log(r))
    L.check("GitHub refuses connections: no escape codes in a dumb terminal", C.codes(r)[0] == 0, C.codes(r)[1])


def no_dns():
    C.net(out='oifname != "lo" udp dport 53 drop; oifname != "lo" tcp dport 53 drop;'); L.sh("resolvectl flush-caches 2>/dev/null; true")
    r = C.installer("names don't resolve, a terminal 50 columns wide", cols=50, timeout=400)
    stopped(r, "names don't resolve", r"Check your connection and run the installer again"); L.note("names don't resolve: seconds until it gave up, and its log", f"{r.seconds}s\n{kept_log(r)}")


def github_silent():
    C.net(out="tcp dport 443 drop;")
    r = C.installer("GitHub never answers", timeout=400)
    stopped(r, "GitHub never answers", r"Check your connection and run the installer again")
    # Fedora's wget2 makes two connections for each of the three tries: 188 s in round 2.
    L.check(f"GitHub never answers: gives up within {150 if C.APT else 240} s", r.seconds is not None and r.seconds < (150 if C.APT else 240), f"{r.seconds}s"); L.note("GitHub never answers: the kept log", kept_log(r))


def slow_then_ctrl_c():
    C.net(inp="tcp sport 443 limit rate over 400 kbytes/second burst 400 kbytes drop;")
    had = C.logs(); r = C.installer("a slow download, then Ctrl+C", timeout=200, acts=[{"at": 40, "do": "ctrl_c"}])
    L.check("a slow download: progress is shown in bytes received", r.has(r"\d+\.\d (KiB|MiB)"), r.tail(500))
    L.check("Ctrl+C during the download: ends at once, with the shell's status for it (130; the page lists only 0, 1 and 2)", r.status == 130 and r.seconds < 50, f"status={r.status} after {r.seconds}s")
    hide, show = r.raw.rfind("\x1b[?25l"), r.raw.rfind("\x1b[?25h")
    L.check("Ctrl+C during the download: the cursor is given back", hide < 0 or show > hide, f"last hide at {hide}, last show at {show}")
    L.check("Ctrl+C during the download: VOCO is not installed", C.state() == "", C.state()); C.stray("Ctrl+C during the download")
    L.check("Ctrl+C during the download: no log is kept", not C.logs() - had, sorted(C.logs() - had))


def closed_while_downloading():
    """The terminal window closed in the middle of the download: nothing may go on, and none of the 670 MB may stay."""
    C.net(inp="tcp sport 443 limit rate over 20 mbytes/second burst 20 mbytes drop;"); rows = []
    for at, plain in ((8, False), (14, True), (20, False)):
        r = C.installer(f"the terminal is closed {at} s into the download", env=PLAIN if plain else None, timeout=120, quiet=True, acts=[{"at": at, "do": "hangup"}]); time.sleep(4)
        rows.append((at, r.status, C.downloads() or "nothing", r.leftover, L.sh("pgrep -a -x 'wget|wget2'")[1]))
    L.check("the terminal closed during the download, 3 times: nothing of it runs on or stays in /tmp", all(x[2] == "nothing" and not x[4] for x in rows), str(rows)); C.stray("the terminal closed during the download")


def stalled_then_back():
    # 6 MB a second, silent from second 20 to second 60, then free: wget's read times out and it must resume, not start over.
    C.net(inp="tcp sport 443 limit rate over 6 mbytes/second burst 6 mbytes drop;")
    L.sh("systemctl reset-failed lab-cut 2>/dev/null; systemd-run -q --unit=lab-cut bash -c 'sleep 20; nft insert rule inet labcut i tcp sport 443 drop; sleep 40; nft flush chain inet labcut i'")
    r = C.installer("the download stalls for 40 s and comes back", env=PLAIN, timeout=600, acts=[
        {"re": r"checksum verified", "do": "run", "run": f"cat /tmp/voco-install.*.log > {C.BOX}/wget-stall.log"}, {"re": r"checksum verified", "delay": .4, "do": "ctrl_c"}])
    L.sh("systemctl stop lab-cut 2>/dev/null; true")
    ok = L.check("a stalled download resumes and verifies", r.has("Publisher signature verified") and r.has("Package checksum verified"), f"status={r.status} after {r.seconds}s\n{r.tail(600)}")
    L.note("a stalled download: wget's own account", L.sh(f"cat {C.BOX}/wget-stall.log 2>/dev/null | tail -12")[1] if ok else kept_log(r))
    L.me("pkill -x voco; true")
    if C.state(): L.note("Ctrl+C just as the installation began left", C.state()); C.remove()
    C.stray("after a stalled download"); C.health("Ctrl+C just as the installation began")


def cut_with_resets():
    # Mid-download every connection is reset for 12 s, as when a router restarts: three tries one and two seconds apart can't outlast it.
    C.net(inp="tcp sport 443 limit rate over 6 mbytes/second burst 6 mbytes drop;")
    L.sh("systemctl reset-failed lab-cut 2>/dev/null; systemd-run -q --unit=lab-cut bash -c 'sleep 20; nft insert rule inet labcut o tcp dport 443 reject with tcp reset; sleep 12; nft flush chain inet labcut o; nft flush chain inet labcut i'")
    r = C.installer("the connection is reset for 12 s mid-download", env=PLAIN, timeout=600, acts=[{"re": r"checksum verified", "delay": .2, "do": "ctrl_c"}])
    L.sh("systemctl stop lab-cut 2>/dev/null; true")
    if r.has("checksum verified"): L.note("a 12 s cut with resets: the download survived it", f"{r.seconds}s"); L.me("pkill -x voco; true"); C.state() and C.remove()
    else: stopped(r, "a 12 s cut with resets", r"Check your connection and run the installer again"); L.note("a 12 s cut with resets: the kept log", kept_log(r))


def disk_full_download():
    where = "/tmp"; left = C.fill(where, 220)
    r = C.installer(f"{where} has {left} MB free", env=PLAIN, timeout=400)
    C.unfill(where)
    stopped(r, "no room for the download"); L.check("no room for the download: the message names the folder and how much it needs, not the connection", r.has(r"(?i)couldn.t be saved in /tmp.*MB free") and not r.has("Check your connection"), r.tail(500))
    L.note("no room for the download: the kept log", kept_log(r))


LOCKS = "/var/lib/dpkg/lock-frontend" if C.APT else "/usr/lib/sysimage/rpm/.rpm.lock"
def locked_for_a_while():
    """An automatic update installs something else meanwhile, and ends. The installer must say that it waits, then finish by itself."""
    C.hold_locks(LOCKS); L.sh("systemctl reset-failed lab-free 2>/dev/null; systemd-run -q --unit=lab-free bash -c 'sleep 75; systemctl stop lab-hold'")
    who = f"ps -eo pid,user,etimes,stat,wchan:22,args --forest | grep -vE 'drive.py|hold.py' | grep -E -A9 '[v]oco-install' | cut -c1-170 > {C.BOX}/busy.txt; cat /proc/locks >> {C.BOX}/busy.txt"
    r = C.installer("another program installs software for 75 s", timeout=500, acts=[{"at": 50, "do": "run", "run": who}]); C.release_locks()
    L.note("the package manager busy for 75 s: what waited, 50 s in", L.sh(f"cat {C.BOX}/busy.txt 2>/dev/null")[1][:1500])
    L.check("the package manager busy for 75 s: the installer waits and finishes by itself", r.status in (0, 2) and C.installed() and r.seconds > 60, f"status={r.status} after {r.seconds}s VOCO: {C.state()!r}\n{r.tail(900)}")
    L.check("the package manager busy for 75 s: it says what it waits for", r.has(r"(?i)waiting for another program|waiting for .*lock"), r.tail(900))
    C.health("after the wait for another program"); C.stray("after the wait for another program"); start_over()


def locked():
    """The other program never ends. APT is given two minutes; DNF waits for as long as it takes, which was seen in round 2."""
    if not C.APT: return
    C.hold_locks(LOCKS); r = C.installer("the package manager is locked by another program for good", timeout=500, acts=[{"at": 300, "do": "ctrl_c"}]); C.release_locks()
    stopped(r, "a package manager locked for good", r"(?i)lock"); L.check("a package manager locked for good: it waited about two minutes", 100 < (r.seconds or 0) < 260, f"{r.seconds}s")


def start_over():
    """Takes an installed VOCO off again, so that the next part meets a computer without one."""
    L.me("pkill -x voco; sleep 1; pkill -9 -x voco; pkill -9 -f '[s]tream_worker.py'; true")
    if C.state(): C.remove(purge=True)


def interrupted_dpkg():
    if not C.APT: return
    L.sh(": > /var/lib/dpkg/updates/0001")
    r = C.installer("dpkg was interrupted earlier", env=PLAIN, timeout=400)
    L.sh("rm -f /var/lib/dpkg/updates/0001")
    stopped(r, "dpkg was interrupted earlier", r"dpkg --configure -a", clean=False); L.check("dpkg was interrupted earlier: VOCO is not installed", C.state() == "", C.state())


def sources_unreachable():
    path = C.fetch_release(C.RELEASED)
    need = L.sh(f"apt-get -s install {path} 2>&1 | grep -c '^Inst ' " if C.APT else f"dnf install --assumeno {path} 2>&1 | grep -ciE '^ +[a-z0-9_.+-]+ +(x86_64|noarch)'", timeout=600)[1].strip()
    if need in ("0", "1", ""):   # only VOCO itself: take a dependency away, and APT's own copy of its package, so the sources are needed
        L.sh("apt-get remove -y xclip 2>&1 | tail -1; apt-get clean" if C.APT else "dnf remove -y xclip 2>&1 | tail -1; dnf clean packages 2>&1 | tail -1", timeout=300, quiet=False)
    ips = C.only_github(); L.log("GitHub stays reachable at", ips)
    if not C.APT: L.sh("dnf clean expire-cache 2>&1 | tail -1")
    r = C.installer("the distribution's package sources are unreachable", timeout=700, acts=[{"at": 420, "do": "ctrl_c"}])
    C.net_clear()
    L.check("unreachable package sources: the download from GitHub still verified", r.has("checksum verified|Your download checks out"), r.tail(400))
    stopped(r, "unreachable package sources", r"Installation failed"); L.note("unreachable package sources: seconds, and the kept log", f"{r.seconds}s\n{kept_log(r)}")
    L.check("unreachable package sources: the package manager's own reason is on the screen", r.has(r"(?i)fetch|connect|download|mirror|resolve"), r.tail(900))


def half_configured():
    if not C.APT: return
    L.sh("rm -rf /root/labbroken; mkdir -p /root/labbroken/DEBIAN; cd /root/labbroken; printf 'Package: labbroken\\nVersion: 1\\nArchitecture: all\\nMaintainer: lab <lab@example.invalid>\\nDescription: a package whose setup fails\\n' > DEBIAN/control; "
         "printf '#!/bin/sh\\nexit 1\\n' > DEBIAN/postinst; chmod 755 DEBIAN/postinst; dpkg-deb -b /root/labbroken /root/labbroken.deb >/dev/null; dpkg -i /root/labbroken.deb 2>&1 | tail -3; dpkg-query -W -f '${db:Status-Abbrev}\\n' labbroken", quiet=False)
    r = C.installer("another package is half-configured", timeout=600)
    now = C.state(); L.sh("dpkg --purge --force-all labbroken 2>&1 | tail -1")
    L.note("another package is half-configured: the installer's status, and VOCO's state", f"status={r.status} VOCO: {now!r}\n{r.tail(900)}")
    L.check("another package is half-configured: the installer's verdict matches what was installed", (r.status == 1 and now == "") or (now == f"ii {C.RELEASED}" and not r.has("Installation failed|could not install") and r.has(r"VOCO( [\d.]+)? is installed|Installed\.")), f"status={r.status}, dpkg says {now!r}, the last words: {r.tail(500)!r}")
    L.check("another package is half-configured: the message says how to repair it", r.has(r"dpkg --configure -a|--fix-broken|labbroken"), r.tail(700))
    start_over()
    C.health("after the half-configured package was purged")


def disk_full_unpack():
    tmpfs = C.tmp_is_tmpfs(); left = C.fill("/", 380 if tmpfs else 1050)
    if left > 2000: C.unfill("/"); return L.note("a disk that fills during the installation", f"not tried: the lab couldn't fill this disk, {left} MB stayed free")
    r = C.installer(f"/ has {left} MB free, {'/tmp is memory' if tmpfs else '/tmp is on it'}", timeout=600)
    now = C.state(); C.unfill("/")
    L.note("a disk that fills during the installation: status, VOCO's state", f"status={r.status} VOCO: {now!r}\n{r.tail(900)}\n{kept_log(r)}")
    L.check("a disk that fills during the installation: status 1 and the reason on the screen", r.status == 1 and r.has(r"(?i)no space|not enough|disk space|more space|free space|needs? .*MB"), f"status={r.status}\n{r.tail(600)}")
    L.check("a disk that fills during the installation: VOCO is not left half-installed", now == "", now)
    if now: L.sh("dpkg --remove --force-remove-reinstreq voco 2>&1 | tail -2" if C.APT else "dnf remove -y voco 2>&1 | tail -2", timeout=300, quiet=False)
    C.health("after the disk had room again")


def wrong_password():
    C.sudo_rule("password")
    r = C.installer("a wrong password three times, a terminal 60 columns wide", cols=60, timeout=500, answers=[C.password("not-the-password", 5)])
    stopped(r, "a wrong password", r"(?i)incorrect|sorry|try again|authentication"); L.note("a wrong password: what the installer adds", r.tail(500))


def no_sudo_rights():
    C.sudo_rule("none")
    r = C.installer("an account without sudo rights", env=PLAIN, timeout=500)
    stopped(r, "an account without sudo rights", r"Your account isn.t allowed to use sudo, and VOCO needs it to install")
    L.check("without sudo rights: the message says how to get them", r.has(r"usermod -aG|administrator"), r.tail(500))
    L.check("without sudo rights: the installer says so before the 670 MB download", not r.has("received"), r.tail(500))


def late_answers():
    """A terminal busy with drawing answers the installer's question, what it is and how big, later than the installer waits.
    Its answers must not show on the screen, nor end up as typed text at the person's next prompt, nor in the password."""
    shell = ["bash", "--norc", "--noprofile", "-i"]; env = {"PS1": "READY> "}; done = r"\nREADY> "; rows = []
    stray = lambda r: re.findall(r"\^\[\[[\d;?]*\w?|\d+;\d+t\S*|\b28c\b[^\n]*", r.text)
    start = {"at": 1, "do": "send", "send": f"bash {C.INSTALLER}\n"}; end = [{"re": done, "delay": 3, "do": "send", "send": "\n"}, {"re": done, "delay": 4.5, "do": "send", "send": "exit\n"}]
    C.hide("wget")
    for late in (.05, .3, .6, .9, 2):
        r = C.drive(f"the terminal answers after {late} s, the installer stops at once", shell, env=env, timeout=60, replies=late, acts=[start, *end], quiet=True)
        rows.append((late, stray(r), r.has("command not found"), [e for e in r.events if "answered" in e[1]]))
        if rows[-1][1]: L.log(f"the terminal answers after {late} s:\n{r.tail(700)}")
    C.show("wget")
    bad = [x for x in rows if (x[1] or x[2])]
    L.check("a terminal that answers within a second: nothing of its answers shows, or is typed at the person's prompt", not [x for x in bad if x[0] < 1], str(bad or rows)[:900])
    L.note("a terminal that answers after 2 s", str(rows[-1]))
    C.sudo_rule("password")
    r = C.drive("the terminal answers after 0.3 s, and sudo asks for the password", shell, env=env, timeout=600, replies=.3, answers=[C.password()], acts=[start, *end]); now = C.state()
    L.check("a terminal that answers after 0.3 s, an installation with a password: one password is enough and none of the answers shows", now == f"ii {C.RELEASED}" + ("" if C.APT else "-1") and not stray(r) and not r.has("(?i)sorry, try again|incorrect"), f"VOCO {now!r} shown: {stray(r)} events={r.events}\n{r.tail(600)}")
    start_over()


def password_times_out():
    """The password is asked for after the download. Nobody is there to type it: what does sudo's own time-out cost?"""
    C.sudo_rule("password"); L.sh("echo 'Defaults passwd_timeout=0.2' > /etc/sudoers.d/lab-timeout; chmod 440 /etc/sudoers.d/lab-timeout; sudo --version 2>&1 | head -1", quiet=False)
    r = C.installer("nobody answers sudo's question", timeout=500, answers=[]); L.sh("rm -f /etc/sudoers.d/lab-timeout")
    L.note("nobody answers sudo's question (its time-out set to 12 s): status, last words, what is left", f"status={r.status} after {r.seconds}s timed_out={r.timed_out} downloads left: {C.downloads()!r}\n{r.tail(600)}")
    if not r.timed_out: stopped(r, "nobody answers sudo's question", r"(?i)password|run the installer again")


def ctrl_c_while_unpacking():
    r = C.installer("Ctrl+C while the package unpacks", timeout=600, acts=[{"re": UNPACKING, "delay": 2.5, "do": "ctrl_c"}])
    now = C.state()
    L.check("Ctrl+C while the package unpacks: the press landed in the installation", any(e[1] == "ctrl_c" for e in r.events), f"events={r.events}\n{r.tail(500)}")
    L.note("Ctrl+C while the package unpacks: status, VOCO's state, what still runs", f"status={r.status} after {r.seconds}s VOCO: {now!r} leftover={r.leftover}\n{r.tail(700)}")
    L.sh("sleep 3; pgrep -a -x 'apt-get|dpkg|dnf|dnf5|rpm|sudo' | head; ls /var/lib/dpkg/updates 2>/dev/null; dpkg --audit 2>&1 | head -5", quiet=False)
    L.check("Ctrl+C while the package unpacks: ends with 130 as the page says (or 0 with VOCO installed, where the package manager went on)", r.status == 130 or (r.status == 0 and C.installed()), f"status={r.status} VOCO: {now!r}")
    L.check("Ctrl+C while the package unpacks: it doesn't say that VOCO couldn't be installed when it was", not (C.installed() and r.has("Installation failed|could not install")), f"VOCO: {now!r}\n{r.tail(600)}")
    L.check("Ctrl+C while the package unpacks: the terminal's cursor is given back", r.raw.rfind("\x1b[?25l") < 0 or r.raw.rfind("\x1b[?25h") > r.raw.rfind("\x1b[?25l"), "")
    # Left as it is: packaging_install_journey runs the installer again from here, as the person would.


def run(P):
    C.setup(); C.mend(); facts()
    if C.state() or L.PKG != "none":
        L.note("VOCO was already installed, so it and the person's settings were removed first, and the computer restarted", C.state()); C.remove(purge=True); C.clean_person(); L.restart()
    for name, f in (("run by sh", by_sh), ("missing tools and kinds of terminal", missing_tools), ("GitHub refuses", github_refused), ("no DNS", no_dns), ("GitHub silent", github_silent),
                    ("slow, Ctrl+C", slow_then_ctrl_c), ("closed while downloading", closed_while_downloading), ("stall and resume", stalled_then_back), ("cut with resets", cut_with_resets), ("no room for the download", disk_full_download),
                    ("busy for a while", locked_for_a_while), ("locked", locked), ("dpkg interrupted", interrupted_dpkg), ("sources unreachable", sources_unreachable), ("half-configured", half_configured),
                    ("disk fills while unpacking", disk_full_unpack), ("wrong password", wrong_password), ("no sudo rights", no_sudo_rights), ("late answers", late_answers), ("password unanswered", password_times_out), ("Ctrl+C while unpacking", ctrl_c_while_unpacking)):
        if P.get("only") and name not in P["only"]: continue
        if name in P.get("skip", []): continue
        C.step(name, f)
