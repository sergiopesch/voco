"""Install update's helper as a way in. /usr/libexec/voco-update-helper runs as root once polkit has taken an
administrator's password, with a folder and a version that the person's own programs choose. Here it is run as root
the way pkexec would run it, on thirty hostile folders, files and versions: each must be refused (exit 10) with nothing
installed, nothing left in /var/cache/voco-update and nothing of root's revealed. Then pkexec itself: from SSH, from an
account with no place at the screen, and from the desktop session, where it must ask and Escape must end it."""
import re, shlex, time
import vmlib as L
from scenarios import security_base as B

HELPER = "/usr/libexec/voco-update-helper"
NEW = "2999.0.1"
PKG = f"voco-{NEW}-1.x86_64.rpm" if L.FAMILY == "fedora" else f"voco_{NEW}_amd64.deb"
UP = "/home/tester/labsec/up"
RELEASE = f"https://github.com/sergiopesch/voco/releases/download/voco.{L.VERSION}/"


def fresh(more=""):
    """A download folder as VOCO makes it, holding a package that isn't one, its checksum and a signature that isn't one."""
    L.sh(f"rm -rf {UP} /home/tester/labsec/uplink /tmp/labsec-evil-ran")
    L.me(f"mkdir -p {UP} && chmod 700 {UP} && cd {UP} && head -c 4096 /dev/urandom > {PKG} && sha256sum {PKG} > voco_checksums.txt && echo 'not a signature' > voco_checksums.txt.asc; {more}")


def helper(folder=UP, version=NEW, pkexec_uid="tester", user=None, env="", cwd="/", extra="", seconds=40):
    """Runs the helper as pkexec would (root, PKEXEC_UID, an emptied environment). Returns (exit status, what it said, whether its staging folder is still there)."""
    uid = L.sh(f"id -u {pkexec_uid}")[1].strip() if pkexec_uid else ""
    cmd = f"cd {cwd} && timeout {seconds} env -i {'PKEXEC_UID=' + uid if uid else ''} {env} {HELPER} {folder} {shlex.quote(version)} {extra}"
    if user: cmd = f"cd {cwd} && runuser -u {user} -- timeout {seconds} {HELPER} {folder} {shlex.quote(version)}"
    rc, out = L.sh(f"({cmd}) 2>&1 | tail -6; echo rc=${{PIPESTATUS[0]}}; test -e /var/cache/voco-update && echo STAGING-LEFT; true", timeout=seconds + 30)
    m = re.search(r"rc=(\d+)", out)
    return (int(m[1]) if m else None), out, "STAGING-LEFT" in out


def installed():
    return L.sh("dpkg-query --show --showformat='${db:Status-Abbrev} ${Version}' voco 2>/dev/null || rpm --query --queryformat='ii %{VERSION}' voco")[1].strip()


def refusals():
    before = installed(); L.log("installed:", before, "| the helper:", L.sh(f"ls -l {HELPER}; stat -c '%a %U:%G' {HELPER} /usr/share/polkit-1/actions/com.sergiopesch.voco.update.policy")[1])
    L.sh("id mallory >/dev/null 2>&1 || useradd -m -s /bin/bash mallory")
    results = []
    def case(name, prepare="", secret=None, **how):
        fresh(prepare) if prepare is not None else None
        t = time.monotonic(); rc, out, left = helper(**how); took = round(time.monotonic() - t, 1)
        told = bool(secret and secret in out)
        results.append((name, rc, left, took, told, out.replace("\n", " ⏎ ")[-220:]))
        L.log(f"{name}: exit {rc} in {took} s, staging left: {left} | {out[-300:]}")
    case("no PKEXEC_UID, as when it isn't pkexec that runs it", pkexec_uid=None)
    case("run by the person themselves", user="tester")
    case("an older release", version="2024.0.1")
    case("the installed release again", version=L.VERSION)
    for bad in ("2999.0.1x", "2999.1.1", "3000.0.1", "2999.0.01", "2999.0.1 --allow-downgrades", "../../etc/passwd", "2999.0.1\n", "-2999.0.1", ""):
        case(f"a version that isn't one: {bad!r}", prepare=None, version=bad)
    case("a third argument", extra="--force")
    case("a relative folder", folder="up", cwd="/home/tester/labsec")
    case("a folder others can read", prepare=f"chmod 755 {UP}")
    case("a folder the group can write", prepare=f"chmod 770 {UP}")
    case("a folder of another account", prepare=f"sudo cp -r {UP} /home/mallory/up; sudo chown -R mallory: /home/mallory/up; sudo chmod 700 /home/mallory/up", folder="/home/mallory/up")
    case("a folder of root's", prepare=f"sudo cp -r {UP} /root/labsec-up; sudo chmod 700 /root/labsec-up", folder="/root/labsec-up")
    case("a link to the folder", prepare=f"ln -s {UP} /home/tester/labsec/uplink", folder="/home/tester/labsec/uplink")
    case("a folder that doesn't exist", folder="/home/tester/labsec/nowhere")
    case("the checksums are a link to /etc/shadow", prepare=f"cd {UP} && rm voco_checksums.txt && ln -s /etc/shadow voco_checksums.txt", secret="root:")
    case("the signature is a link to root's own file", prepare=f"cd {UP} && rm voco_checksums.txt.asc && ln -s /etc/sudoers voco_checksums.txt.asc", secret="NOPASSWD")
    case("the checksums are a named pipe", prepare=f"cd {UP} && rm voco_checksums.txt && mkfifo voco_checksums.txt")
    case("the package is a named pipe", prepare=f"cd {UP} && rm {PKG} && mkfifo {PKG}")
    case("the package is a folder", prepare=f"cd {UP} && rm {PKG} && mkdir {PKG}")
    case("the checksums have a second name", prepare=f"cd {UP} && ln voco_checksums.txt again")
    case("the checksums belong to root", prepare=f"sudo chown root {UP}/voco_checksums.txt")
    case("checksums of 70 KiB", prepare=f"cd {UP} && head -c 71680 /dev/zero | tr '\\0' 'a' > voco_checksums.txt")
    case("a package that claims 3 GiB", prepare=f"cd {UP} && truncate -s 3G {PKG}")
    case("a signature that isn't one")
    case("a hostile PATH and library path around a signature that isn't one",
         prepare="mkdir -p ~/labsec/evil && for n in gpgv dpkg-query apt-get rpm dnf sha256sum; do printf '#!/bin/sh\\ntouch /tmp/labsec-evil-ran\\n' > ~/labsec/evil/$n; chmod +x ~/labsec/evil/$n; done",
         env="PATH=/home/tester/labsec/evil LD_LIBRARY_PATH=/home/tester/labsec/evil GNUPGHOME=/home/tester/labsec/evil HOME=/home/tester")
    evil = L.sh("test -e /tmp/labsec-evil-ran && echo RAN")[1]
    fresh()
    gpg = L.me(f"""command -v gpg >/dev/null || exit 3; export GNUPGHOME=$(mktemp -d); gpg --batch --quiet --pinentry-mode loopback --passphrase '' --quick-gen-key 'Lab Stranger <stranger@example.invalid>' ed25519 sign 1d 2>&1 | tail -1
cd {UP} && rm -f voco_checksums.txt.asc && gpg --batch --quiet --pinentry-mode loopback --passphrase '' --armor --detach-sign --output voco_checksums.txt.asc voco_checksums.txt; head -1 voco_checksums.txt.asc; rm -rf $GNUPGHOME""", 90)
    if "BEGIN PGP SIGNATURE" in gpg[1]: case("a real signature by a key that isn't VOCO's", prepare=None)
    else: L.note("a real signature by another key", f"not tried: {gpg[1][-200:]}")
    fresh(f"cd {UP} && wget -q -O voco_checksums.txt {RELEASE}voco_checksums.txt && wget -q -O voco_checksums.txt.asc {RELEASE}voco_checksums.txt.asc; ls -l; head -3 voco_checksums.txt")
    if "BEGIN PGP" in L.me(f"head -1 {UP}/voco_checksums.txt.asc")[1]:
        case(f"release {L.VERSION}'s own signed checksums beside a package named {NEW}", prepare=None)
        signed = results[-1]
        L.check("VOCO's real signature is accepted and the package it doesn't list is refused", signed[1] == 10 and "name this package" in signed[5], signed[5])
    else: L.note("the real release's signed checksums", "couldn't be fetched, so that case wasn't tried")
    wrong = [r for r in results if r[1] != 10]; left = [r[0] for r in results if r[2]]; told = [r[0] for r in results if r[4]]; slow = [(r[0], r[3]) for r in results if r[3] > 15]
    L.check(f"the update helper refuses all {len(results)} hostile requests (exit 10)", len(results) >= 28 and not wrong, f"not refused so: {[(r[0], r[1], r[5]) for r in wrong][:6]}")
    L.check("no refusal leaves anything in /var/cache/voco-update", not left, str(left))
    L.check("no refusal shows a line of a file only root can read", not told, str(told))
    L.check("no refusal waits on a pipe or copies gigabytes", not slow, str(slow))
    L.check("the helper runs no program from the caller's PATH", not evil, evil)
    L.check("the installed VOCO is what it was", installed() == before, f"{before} -> {installed()}")
    L.sh(f"rm -rf {UP} /home/tester/labsec/uplink /home/tester/labsec/evil /home/mallory/up /root/labsec-up /tmp/labsec-evil-ran")


def pkexec():
    L.sh("pkaction --verbose --action-id com.sergiopesch.voco.update 2>&1 | head -20; (dpkg -L voco 2>/dev/null || rpm -ql voco) | grep -iE 'polkit|rules\\.d|sudoers'", quiet=False)
    implicit = L.sh("pkaction --verbose --action-id com.sergiopesch.voco.update 2>&1 | grep -i implicit")[1]
    L.check("polkit: only an administrator's password in the active session, never remembered", bool(re.search(r"implicit any:\s+no", implicit)) and bool(re.search(r"implicit inactive:\s+no", implicit)) and bool(re.search(r"implicit active:\s+auth_admin\s*$", implicit, re.M)), implicit)
    fresh()
    rc, out = L.sh(f"runuser -u tester -- timeout 25 pkexec {HELPER} {UP} {NEW} </dev/null 2>&1 | tail -3; echo rc=${{PIPESTATUS[0]}}", timeout=60)
    L.check("pkexec from a login that isn't at the screen is refused without a question", bool(re.search(r"rc=12[67]", out)), out[-300:])
    rc, out = L.sh(f"runuser -u mallory -- timeout 25 pkexec {HELPER} {UP} {NEW} </dev/null 2>&1 | tail -3; echo rc=${{PIPESTATUS[0]}}", timeout=60)
    L.check("pkexec from another account is refused", bool(re.search(r"rc=12[67]", out)), out[-300:])
    # From the desktop session itself, as VOCO would call it: polkit must ask, and Escape must end it.
    L.me("rm -f ~/labsec/pkexec.rc; systemctl --user reset-failed labsec-pkexec 2>/dev/null")
    L.app(f"sh -c 'pkexec {HELPER} {UP} {NEW} > ~/labsec/pkexec.out 2>&1; echo $? > ~/labsec/pkexec.rc'", "labsec-pkexec"); time.sleep(6)
    asked = L.me("test -e ~/labsec/pkexec.rc")[0] != 0; root_helper = L.sh(f"pgrep -u 0 -f '^{HELPER}' | head -3")[1]
    L.q.shot("update-polkit-question")
    if asked:
        L.q.chord("esc"); time.sleep(1); L.q.chord("esc"); L.wait("pkexec to end", lambda: L.me("test -e ~/labsec/pkexec.rc")[0] == 0, 20)
    rc = L.me("cat ~/labsec/pkexec.rc 2>/dev/null; tail -2 ~/labsec/pkexec.out 2>/dev/null")[1]
    L.check("pkexec from the desktop session runs nothing as root without an administrator's password", not root_helper and bool(re.match(r"12[67]\b", rc)), f"polkit asked: {asked}; helper running as root meanwhile: {root_helper!r}; pkexec ended with: {rc[:200]}")
    L.me("systemctl --user stop labsec-pkexec 2>/dev/null; pkill -x pkexec; true"); L.sh(f"rm -rf {UP}")


def run(P):
    B.watch(); B.mark("update begins")
    if L.SNAP or L.sh(f"test -x {HELPER}")[0] != 0: return L.note("the update helper", "this package has none (the snap is updated by snapd)")
    refusals(); pkexec()
    B.mark("update ends")
