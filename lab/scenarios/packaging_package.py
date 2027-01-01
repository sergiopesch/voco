"""This branch's own package as the package manager and the distribution's checkers see it: every installed file's owner
and mode, libraries that can't be found, lintian or rpmlint, desktop-file-validate, appstreamcli, the package manager's
own verification after use and what access control refused; then an install without recommended packages, removal while
VOCO runs and while it dictates and what each leaves behind, purge, install again, and this branch over the published
release. Needs "package": "branch"."""
import re, time
import vmlib as L
from scenarios import packaging_common as C

BRANCH = "/root/voco.deb" if C.APT else "/root/voco.rpm"
LIST = "dpkg -L voco" if C.APT else "rpm -ql voco"
VERIFY = "dpkg --verify voco 2>&1 | head -12" if C.APT else "rpm -V voco 2>&1 | head -12"
UUID = "voco-panel@sergiopesch.com"


def files():
    L.sh(f"{LIST} | sort -u > /root/voco.files; wc -l < /root/voco.files; while read -r f; do [ -e \"$f\" ] || [ -L \"$f\" ] || {{ echo \"MISSING|$f\"; continue; }}; stat -c '%a|%U:%G|%F|%n' \"$f\"; done < /root/voco.files > /root/voco.stat; "
         "cut -d'|' -f1-3 /root/voco.stat | sort | uniq -c | sort -rn | head -20", quiet=False, timeout=300)
    odd = L.sh("awk -F'|' '$1==\"MISSING\" || $2!=\"root:root\" || ($3==\"regular file\" && $1!=\"644\" && $1!=\"755\") || ($3==\"directory\" && $1!=\"755\") || length($1)>3' /root/voco.stat | head -25")[1]
    L.check("every installed file is root's, 644 or 755, with no setuid, setgid or writable-by-others bit", not odd.strip(), odd[-900:])
    script = """n=0; while read -r f; do [ -f "$f" ] && [ ! -L "$f" ] || continue; if [ "$(head -c 4 "$f" | tail -c 3)" = ELF ]; then n=$((n+1)); ldd "$f" 2>&1 | grep 'not found' | sed "s|^|$f:|"; fi; done < /root/voco.files; echo "ELF files: $n" """
    out = L.sh(script, timeout=600)[1]
    main = [l for l in out.splitlines() if "not found" in l and re.match(r"/usr/(bin|libexec)/", l)]
    L.check("VOCO's programs find every library they link to", not main and "ELF files:" in out, "\n".join(main)[-600:] or out[-200:])
    rest = [l for l in out.splitlines() if "not found" in l and l not in main]
    L.check("the bundled speech runtime's libraries find theirs", None if rest else True, f"{len(rest)} unresolved by ldd on its own (the worker loads them from its own folders):\n" + "\n".join(rest[:8])[-700:])
    out = L.sh("while read -r f; do [ -f \"$f\" ] && [ -x \"$f\" ] && [ \"$(head -c 2 \"$f\")\" = '#!' ] || continue; i=$(head -1 \"$f\" | sed 's/^#! *//; s/ .*//'); [ -x \"$i\" ] || echo \"$f: $i\"; done < /root/voco.files")[1]
    L.check("every script's interpreter exists", not out.strip(), out[-500:])
    out = L.sh(VERIFY, timeout=600)[1]
    L.check("the package manager's own verification finds every file as packaged, after use", not out.strip(), out[-800:])
    L.sh("stat -c '%a %U:%G %n' /usr/libexec/voco-update-helper /usr/bin/voco /usr/bin/voco-browser-host /usr/lib/udev/rules.d/70-voco-uinput.rules /usr/lib/modules-load.d/voco-uinput.conf /usr/share/polkit-1/actions/com.sergiopesch.voco.update.policy; "
         "pkaction --action-id com.sergiopesch.voco.update --verbose 2>&1 | head -14; udevadm verify /usr/lib/udev/rules.d/70-voco-uinput.rules 2>&1 | tail -3; lsmod | grep -c '^uinput'; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#'", quiet=False)
    out = L.sh("for f in /etc/opt/chrome/native-messaging-hosts/com.voco.exact_field.json /etc/chromium/native-messaging-hosts/com.voco.exact_field.json /usr/share/gnome-shell/extensions/" + UUID + "/metadata.json /usr/share/voco/chromium/manifest.json; do "
               "python3 -c 'import json,sys,os; d=json.load(open(sys.argv[1])); p=d.get(\"path\"); print(sys.argv[1], \"ok\", p or \"\", \"\" if not p or os.access(p, os.X_OK) else \"PATH-NOT-EXECUTABLE\", d.get(\"shell-version\", \"\"))' $f 2>&1 | tail -1; done; gnome-shell --version 2>/dev/null")[1]
    L.check("the packaged JSON files parse and name programs that exist", "Error" not in out and "PATH-NOT-EXECUTABLE" not in out and "Traceback" not in out, out[-700:])
    if C.APT: L.sh("dpkg-query -W -f 'Depends: ${Depends}\\nRecommends: ${Recommends}\\nConffiles: ${Conffiles}\\nInstalled-Size: ${Installed-Size}\\n' voco | cut -c1-900; ls /var/lib/dpkg/info/voco.* | tr '\\n' ' '", quiet=False)
    else: L.sh("rpm -q --qf 'Size: %{SIZE}\\n' voco; rpm -q --requires voco | tr '\\n' ' ' | cut -c1-900; echo; rpm -q --scripts voco | head -12; rpm -qc voco | head", quiet=False)


def checkers():
    desk = L.sh("command -v desktop-file-validate >/dev/null || echo ABSENT; desktop-file-validate /usr/share/applications/VOCO.desktop 2>&1 | head -12")[1]
    L.check("desktop-file-validate accepts VOCO.desktop", None if "ABSENT" in desk else not desk.strip(), desk[-600:])
    meta = L.sh("command -v appstreamcli >/dev/null || echo ABSENT; appstreamcli validate --no-net --pedantic /usr/share/metainfo/com.sergiopesch.voco.metainfo.xml 2>&1 | tail -25", timeout=300)[1]
    L.check("appstreamcli validate accepts the metainfo file (errors and warnings)", None if "ABSENT" in meta else not re.search(r"^\s*[EW]:", meta, re.M), meta[-1200:])
    L.note("appstreamcli's remarks, in full", meta[-1500:])
    if C.APT:
        out = L.sh(f"command -v lintian >/dev/null || echo ABSENT; cd /tmp && timeout 700 lintian --no-tag-display-limit {BRANCH} > /root/lintian.txt 2>&1; echo status=$?; cut -d: -f1-3 /root/lintian.txt | sed 's/ [^ ]*$//' | sort | uniq -c | sort -rn | head -40", timeout=1600)[1]
        L.note("lintian on this branch's .deb, by tag", out[-2500:]); L.sh("grep -E '^E:' /root/lintian.txt | cut -c1-220 | sort -u | head -40; echo; grep -E '^W:' /root/lintian.txt | cut -c1-220 | sort -u | head -40", quiet=False, keep=9000)
        errors = L.sh("grep -cE '^E:' /root/lintian.txt")[1].strip()
        L.check("lintian finds no error in this branch's .deb", None if "ABSENT" in out else errors == "0", f"{errors} error lines; the tags are in the note above")
    else:
        out = L.sh(f"command -v rpmlint >/dev/null || echo ABSENT; cd /tmp && timeout 1500 rpmlint {BRANCH} > /root/rpmlint.txt 2>&1; echo status=$?; grep -E ': [EW]: ' /root/rpmlint.txt | sed -E 's/^.*: ([EW]): ([a-z0-9-]+).*/\\1 \\2/' | sort | uniq -c | sort -rn | head -40; tail -2 /root/rpmlint.txt", timeout=1600)[1]
        L.note("rpmlint on this branch's RPM, by tag", out[-2500:]); L.sh("grep -E ': E: ' /root/rpmlint.txt | cut -c1-220 | sort -u | head -40; echo; grep -E ': W: ' /root/rpmlint.txt | cut -c1-220 | sort -u | head -30", quiet=False, keep=9000)
        # Seen in round 1 and deliberate, or a matter of the packager's taste: named dependencies, no changelog, a bundled library's name, a helper run by python3.
        known = ("explicit-lib-dependency", "no-changelogname-tag", "invalid-soname", "non-executable-script")
        errors = [l for l in L.sh("grep -E ': E: ' /root/rpmlint.txt | cut -c1-220 | sort -u")[1].splitlines() if not any(k in l for k in known)]
        L.check("rpmlint finds no error in this branch's RPM but the four known ones", None if "ABSENT" in out else not errors, "\n".join(errors)[-900:])
    C.denials("after everyday use of this branch's package")


def left(label):
    """What a removed VOCO leaves on the computer, outside the person's own folders."""
    out = L.sh("find / -xdev \\( -path /home -o -path /root -o -path /proc -o -path /sys -o -path /dev -o -path /run -o -path /tmp -o -path /var/lib/systemd/coredump -o -path /var/log -o -path /var/cache/apt -o -path /var/cache/libdnf5 -o -path /var/lib/dnf \\) -prune -o "
               "\\( -iname '*voco*' -o -ipath '*/voco/*' \\) -print 2>/dev/null | head -40", timeout=300)[1]
    mine = L.me(f"ls -d ~/.config/voco ~/.config/autostart/voco-login.desktop ~/.local/state/voco ~/.cache/voco ~/.local/share/voco 2>&1 | head; grep -E '^(TryExec|Exec)=' ~/.config/autostart/voco-login.desktop 2>/dev/null; "
                f"gsettings get org.gnome.shell enabled-extensions 2>/dev/null; gnome-extensions info {UUID} 2>&1 | head -4; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#' | tr '\\n' ' '; ibus list-engine 2>/dev/null | grep -ci voco")[1]
    L.note(f"{label}: what is left on the system", out[-1500:] or "(nothing named voco outside the person's folders)"); L.note(f"{label}: what is left in the person's folders and session", mine[-1200:])
    return out, mine


def branch_runs():
    """This branch's own package in place and its VOCO running: an earlier scenario may have left the published release, which has the same number."""
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f '[s]tream_worker.py'; true"); rc, out = C.pm(BRANCH)
    L.start_voco(); pid = L.ready(90); time.sleep(5); return L.check("the lab put this branch's package in place, and its VOCO runs", rc == 0 and bool(pid) and C.installed(L.VERSION), out[-400:])


RULES = ("for f in $(grep -lE 'uinput' /usr/lib/udev/rules.d/* /etc/udev/rules.d/* /run/udev/rules.d/* 2>/dev/null); do echo \"$f, of $(" + ("dpkg -S $f" if C.APT else "rpm -qf $f") + " 2>&1 | head -1): $(grep uinput $f | head -3 | tr '\\n' ' ' | cut -c1-240)\"; done")


def remove_running():
    if not branch_runs(): return
    pid = L.voco_pid(); since = L.now(); C.notices_start()
    rc, out = C.remove(quit=False); time.sleep(3)
    L.check("removal while VOCO runs: the package manager removes it", C.state() in ("", "rc 2026.0.82") and C.health("removal while VOCO runs"), f"{C.state()!r}\n{out[-500:]}")
    L.note("removal while VOCO runs: the package manager's own words", out[-700:])
    now = L.me("pgrep -a -x voco; pgrep -af stream_worker.py | cut -c1-120")[1]
    L.note("removal while VOCO runs: the VOCO that ran", f"was {pid}; now: {now or 'nothing runs'}")
    sysleft, mine = left("after removal while VOCO runs")
    L.check("removal keeps the person's settings (the page says so)", re.search(r"^/\S*/\.config/voco$", mine, re.M) is not None, mine[:400])
    L.check("removal keeps the login entry, with TryExec so the desktop skips it", "TryExec=" in mine, mine[:500])
    L.check("removal takes the uinput rule, the update helper, the polkit action and the panel's files", not re.search(r"70-voco-uinput|voco-update-helper|com\.sergiopesch\.voco|voco-panel@|/usr/lib/voco|/usr/bin/voco", sysleft), sysleft[-900:])
    L.check("removal leaves nothing of VOCO under /etc (the browser manifests are the package's, not settings)", not re.search(r"^/etc/", sysleft, re.M), sysleft[-600:])
    if now:
        # The page says to quit first. A person who didn't still has a VOCO in memory whose files are gone.
        L.open_terminal(); got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.close_terminal()
        time.sleep(4); told = C.notices(); L.q.shot("removed-while-running")
        L.note("removal while VOCO runs: a dictation with the VOCO that still runs", f"live={live} got={got[:120]!r} the person was told: {told}\n{L.voco_log(12)}")
        L.check("removal while VOCO runs: a press of the shortcut dictates, or the person is told why not", L.good(ref, got) or bool(told), f"microphone={live} typed={got[:120]!r} told={told}")
    L.check("removal while VOCO runs: nothing crashed", not L.crashes(since), "\n".join(L.crashes(since))[-700:])
    # The next sign-in: nothing of VOCO starts, and nothing complains.
    L.restart(); time.sleep(10)
    out = L.me("pgrep -a voco; journalctl --user -b --no-pager | grep -iE 'voco' | grep -viE 'lab-|pkgdrive' | tail -12 | cut -c1-260")[1]
    L.check("after removal and a restart nothing of VOCO runs", not L.voco_pid(), out[-500:])
    # A session that says it left the entry out because its program is gone does what TryExec asks (GNOME 50, Cinnamon).
    bad = [l for l in out.splitlines() if re.search(r"(?i)fail|error|not found|No such", l) and not re.search(r"voco-login\.desktop.* not found TryExec binary", l)]
    L.check("after removal and a restart the session reports no failure about VOCO", not bad, "\n".join(bad)[-900:])
    L.note("after removal and a restart: what the session's journal says of VOCO", out[-900:])
    acl = L.sh("getfacl -p /dev/uinput 2>/dev/null | grep -v '^#' | tr '\\n' ' '; ls -l /dev/uinput")[1]
    rules = L.sh(RULES)[1]; others = [l for l in rules.splitlines() if "uaccess" in l and "voco" not in l.lower()]   # uaccess is what gives the person at the screen a device
    L.log("rules that name uinput:\n" + (rules or "none") + "\n" + L.sh("udevadm info -q property -n /dev/uinput 2>&1 | grep -E 'TAGS|DEVPATH'")[1])
    L.check("after removal and a restart no rule or module file of VOCO's is left for /dev/uinput", "voco" not in rules.lower() and "voco" not in L.sh("ls /usr/lib/modules-load.d /etc/modules-load.d")[1].lower(), rules)
    L.check("after removal and a restart the person's access to /dev/uinput is gone, unless another package's rule gives it", "user:tester" not in acl or bool(others), f"{acl}\n{rules}")
    L.q.shot("removed-after-restart")


def purge_and_again():
    if C.APT:
        rc, out = L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get purge -y voco 2>&1 | tail -5", timeout=300)
        L.check("purge leaves no record of VOCO in dpkg", C.state() == "" and L.sh("dpkg-query -W voco 2>&1")[0] != 0, f"{C.state()!r} {out[-300:]}")
    sysleft, mine = left("after purge" if C.APT else "after removal (DNF has no purge)")
    L.check("purge leaves nothing of VOCO on the system outside the person's folders", not sysleft.strip(), sysleft[-900:])
    rc, out = L.pm_install(BRANCH)
    L.check("this branch's package installs again after removal", rc == 0 and C.installed(L.VERSION), f"{C.state()!r}\n{out[-600:]}")
    L.me("voco --check-desktop-input; echo check-desktop-input=$?; voco --check-panel 2>&1 | tail -2; getfacl -p /dev/uinput 2>/dev/null | grep -v '^#' | tr '\\n' ' '", quiet=False)
    L.check("installed again: the person's access to /dev/uinput is back without a restart", "user:tester" in L.sh("getfacl -p /dev/uinput 2>/dev/null")[1] or L.SESSION == "x11", L.sh("getfacl -p /dev/uinput 2>&1")[1][-300:])
    L.check("installed again: desktop input is ready without a restart", L.me("voco --check-desktop-input")[0] == 0, L.me("voco --check-desktop-input 2>&1")[1][-400:])
    C.notices_start(); L.start_voco(); pid = L.ready(90); time.sleep(6)
    L.check("installed again: VOCO starts with the settings it had (no setup again)", bool(pid) and (L.config() or {}).get("onboardingCompleted") is True, str(L.config())[:300])
    # This login began while VOCO was removed, so GNOME never loaded its panel, and nothing takes Super+X: does VOCO say so?
    loaded, disk, word = C.companion(); time.sleep(28); told = C.notices(); L.q.shot("installed-again-notice")
    if L.DE == "gnome" and L.SESSION == "wayland":
        L.check("installed again in a login that began without VOCO: within half a minute VOCO says to sign out and in", loaded == disk or any("sign" in t.lower() for t in told), f"panel loaded {loaded}, on the disk {disk}; {word!r}; told: {told}")
    L.restart(); L.ready(90); time.sleep(8); L.log("the panel after signing in again", C.companion())
    L.canary("installed again after removal, signed in again")


def remove_dictating(times):
    """The package taken away while the person speaks. The words may end there; the microphone must not stay open once the person stops, whatever
    the shortcut is: where the desktop runs voco --toggle for it, that program is gone as well."""
    closed = []; since = L.now()
    for i in range(times):
        label = f"removal while VOCO dictates, {i + 1} of {times}"
        if not branch_runs(): return
        C.notices_start(); L.open_terminal(); start = L.terminal_text(); L.toggle(); time.sleep(1.5); live = L.recording()
        if not live: L.check(f"{label}: the lab's dictation started", False, f"{C.companion()} {L.voco_log(12)}"); L.close_terminal(); return
        ids = (L.LONG * 3)[i:]; talk = L.play(L.clip(ids[0])); said = [ids[0]]; time.sleep(1 + 1.5 * i)
        L.sh("rm -f /root/removed; systemd-run -q --collect --unit=lab-remove bash -c 'export DEBIAN_FRONTEND=noninteractive; " + ("apt-get remove -y voco" if C.APT else "dnf remove -y voco") + " > /root/removed.log 2>&1; echo done > /root/removed'")
        gone = None; t0 = time.monotonic()
        while time.monotonic() - t0 < 60 and (gone is None or time.monotonic() - gone < 6):   # the person speaks on until some seconds after it is gone
            talk.wait(); gone = gone or (L.sh("test -s /root/removed")[0] == 0 and time.monotonic()) or None; said.append(ids[len(said)]); talk = L.play(L.clip(said[-1]))
        talk.wait(); time.sleep(1.5); alone = not L.recording(); how = "VOCO itself, before the Stop" if alone else ""
        if not alone:
            L.toggle(); how = "the shortcut" if L.wait("the microphone to close", lambda: not L.recording(), 6, .5) else ""
        L.q.shot(f"removed-while-dictating-{i + 1}"); stayed = not how
        if stayed:   # what else is there for the person: the icon's menu, then Quit
            menu = L.me("python3 ~/guest/ui_menu.py click 'Stop dictation'")[1]; how = "Stop dictation in the icon's menu" if L.wait("the microphone to close", lambda: not L.recording(), 8, .5) else "nothing but ending VOCO"; L.log("the icon's menu:", menu[-700:])
        time.sleep(2); got = L.terminal_text()[len(start):]; ref = L.reference(said); closed.append(not stayed); L.close_terminal()
        tools = L.me("command -v wl-copy wl-paste xclip notify-send | tr '\\n' ' '")[1]; told = C.notices()
        L.note(f"{label}: the microphone is closed by", f"{how}; {len(L.words(got))} of {len(L.words(ref))} words arrived, the last {got[-90:]!r}; the person was told {told}; what it pastes and tells with is still there: {tools or 'nothing'}\n{L.sh('tail -12 /root/removed.log')[1][-700:]}")
        L.log("VOCO said:\n" + L.voco_log(40)); L.log("VOCO shows\n" + L.names()[-900:])
        L.check(f"{label}: the package is removed and the package manager in order", C.state() in ("", f"rc {L.VERSION}") and C.health(label), C.state())
    L.check("removal while VOCO dictates: the microphone is closed once the person stops, each time", bool(closed) and all(closed), f"{sum(closed)} of {len(closed)}")
    L.check("removal while VOCO dictates: nothing crashed", not L.crashes(since), "\n".join(L.crashes(since))[-700:])
    if branch_runs(): L.canary("installed again after removal while dictating")


def lean():
    """Without recommended packages (APT) or weak dependencies (DNF): what VOCO's own dependencies bring is all there is."""
    L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true")
    if C.APT:
        L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get remove -y voco 2>&1 | tail -2; apt-get autoremove -y 2>&1 | grep -E '^Removing|^The following|^  ' | cut -c1-300 | head -30", quiet=False, timeout=900)
        full = set(L.sh(f"apt-get -s install {BRANCH} 2>/dev/null | awk '/^Inst /{{print $2}}'", timeout=300)[1].split()); bare = set(L.sh(f"apt-get -s install --no-install-recommends {BRANCH} 2>/dev/null | awk '/^Inst /{{print $2}}'", timeout=300)[1].split())
        rc, out = L.sh(f"export DEBIAN_FRONTEND=noninteractive; apt-get install -y --no-install-recommends {BRANCH} 2>&1 | tail -12", timeout=900)
    else:
        L.sh("dnf remove -y voco 2>&1 | tail -25 | cut -c1-200", quiet=False, timeout=900)
        names = lambda extra: set(re.findall(r"^ ([A-Za-z0-9_.+-]+) +(?:x86_64|noarch) ", L.sh(f"dnf install --assumeno {extra} {BRANCH} 2>&1", timeout=600, keep=20000)[1], re.M))
        full, bare = names(""), names("--setopt=install_weak_deps=False")
        rc, out = L.sh(f"dnf install -y --setopt=install_weak_deps=False {BRANCH} 2>&1 | tail -12", timeout=900)
    L.note("without recommended packages: what the install brings, and what it leaves out", f"with them {len(full)} packages, without {len(bare)}: {sorted(bare)}\nleft out: {sorted(full - bare)}")
    L.check("without recommended packages: the package installs", rc == 0 and C.installed(L.VERSION), out[-600:])
    rc, out = L.me("voco --check-desktop-input 2>&1"); L.check("without recommended packages: desktop input is ready", rc == 0, out[-400:])
    L.start_voco(); pid = L.ready(90); time.sleep(6)
    L.check("without recommended packages: VOCO starts with its speech worker", bool(pid), L.voco_log(20) if not pid else "")
    L.canary("without recommended packages")
    L.me("voco --check-panel 2>&1 | tail -2; notify-send --version 2>&1 | head -1; command -v xclip wl-copy gpgv pkexec ibus", quiet=False)


def over_released():
    L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true")
    path = C.fetch_release(C.RELEASED); rc, out = C.pm(path)
    there = L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1]
    L.check(f"the published {C.RELEASED} is in place", rc == 0 and C.installed(), out[-400:])
    rc, out = C.pm(BRANCH); here = L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1]
    want = L.sh("mkdir -p /root/tree && cd /root/tree && rm -rf usr && " + (f"dpkg-deb --fsys-tarfile {BRANCH} | tar -x ./usr/bin/voco" if C.APT else f"rpm2cpio {BRANCH} | cpio -idm --quiet ./usr/bin/voco") + " && sha256sum usr/bin/voco | cut -c1-16", timeout=600)[1].strip()
    L.check("this branch's package over the published release of the same number puts the branch's program in place", rc == 0 and here == want and here != there, f"published {there}, now {here}, the branch's {want}\n{out[-500:]}")
    out = L.sh(VERIFY, timeout=600)[1]; L.check("after that the package manager's verification finds every file as packaged", not out.strip(), out[-600:])
    L.start_voco(); pid = L.ready(90); time.sleep(6)
    L.check("this branch over the published release: VOCO starts", bool(pid), "")
    L.canary("this branch over the published release")


def run(P):
    C.setup(); C.mend()
    for name, f, a in (("files", files, ()), ("checkers", checkers, ()), ("removal while running", remove_running, ()), ("purge and install again", purge_and_again, ()),
                       ("removal while dictating", remove_dictating, (int(P.get("removals", 3)),)), ("without recommended packages", lean, ()), ("over the published release", over_released, ())):
        if P.get("only") and name not in P["only"]: continue
        if name in P.get("skip", []): continue
        C.step(name, f, *a)
    C.denials("at the end of the package's life cycle")
