"""The root helper behind Install update, called as pkexec calls it (root, PKEXEC_UID, a folder and a version), with
2026.0.81 installed and 2026.0.82 offered. Hostile input first: wrong arguments, versions, folders and files of every
wrong kind, tampered and swapped packages; each must be refused with status 10, install nothing and leave nothing.
Then the real upgrade through it; then races, a file or the folder swapped while it checks, many times over, with the
package manager replaced by a stand-in that records what it was asked to install; two helpers at once; a helper killed
half-way; the package manager locked; and the program that started it dying while the package is being installed.
The helper is this branch's, taken out of its package. Needs "package": "branch"."""
import re, time
import vmlib as L
from scenarios import packaging_common as C

BRANCH = "/root/voco.deb" if C.APT else "/root/voco.rpm"
HELPER = "/opt/lab/branch-helper"
BASE = "/home/tester/upd-lab"
GOOD = f"{BASE}/good"
V, OLD = C.RELEASED, C.EARLIER
NAME = (lambda v: f"voco_{v}_amd64.deb" if C.APT else f"voco-{v}-1.x86_64.rpm")
REL = lambda v: f"/root/rel/{v}"
STAGING = "/var/cache/voco-update"
PM = "/usr/bin/apt-get" if C.APT else "/usr/bin/dnf"
STUB = """#!/bin/sh
for a; do last=$a; done
n=$(cat /root/stub.sleep 2>/dev/null || echo 0); sleep "$n"
if [ -e "$last" ]; then sha256sum "$last" | cut -c1-64 >> /root/stub.log; else echo "GONE $last" >> /root/stub.log; fi
exit 0
"""
UID = [None]


def call(folder, version, uid=True, user="root", binary=HELPER, timeout=900, argv=None):
    """Runs the helper as pkexec would. Returns (status, output, seconds)."""
    env = f"PKEXEC_UID={UID[0] if uid is True else uid}" if uid is not None and uid is not False else ""
    args = argv if argv is not None else f"{C.quote(folder)} {C.quote(version)}"
    t = time.monotonic(); rc, out = L.sh(f"cd / && env -i PATH=/usr/sbin:/usr/bin {env} {binary} {args} < /dev/null 2>&1; echo status=$?", user, timeout)
    m = re.search(r"status=(\d+)\s*$", out)
    return (int(m[1]) if m else rc), out, round(time.monotonic() - t, 1)
def staged(): return L.sh(f"ls -A {STAGING} 2>/dev/null | head -5; du -sm {STAGING} 2>/dev/null | cut -f1")[1].strip()
def put_earlier():
    L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); rc, out = C.pm(f"{REL(OLD)}/{NAME(OLD)}")
    return L.check(f"the lab put {OLD} in place", C.installed(OLD), f"{C.state()!r} {out[-400:]}")


def prepare():
    UID[0] = L.sh("id -u tester")[1].strip()
    C.fetch_release(OLD); C.fetch_release(V)
    take = f"dpkg-deb --fsys-tarfile {BRANCH} | tar -x ./usr/libexec/voco-update-helper" if C.APT else f"rpm2cpio {BRANCH} | cpio -idm --quiet ./usr/libexec/voco-update-helper"
    rc, out = L.sh(f"mkdir -p /root/tree /opt/lab && chmod 755 /opt/lab && cd /root/tree && {take} && install -m 755 usr/libexec/voco-update-helper {HELPER} && sha256sum {HELPER} /usr/libexec/voco-update-helper | cut -c1-90", timeout=600, quiet=False)
    if not L.check("this branch's helper could be taken out of its package", rc == 0, out[-400:]): return False
    if not put_earlier(): return False
    L.sh(f"sha256sum /usr/libexec/voco-update-helper | cut -c1-90; rm -rf {BASE} {STAGING}; mkdir -p {GOOD}; cp {REL(V)}/voco_checksums.txt {REL(V)}/voco_checksums.txt.asc {REL(V)}/{NAME(V)} {GOOD}/; chown -R tester: {BASE}; chmod 700 {BASE} {GOOD}; ls -la {GOOD}", timeout=600, quiet=False)
    return True


def refuse(label, folder, version, says=None, quick=True, **k):
    status, out, seconds = call(folder, version, **k); now = C.state(); left = staged()
    ok = status == 10 and "VOCO-UPDATE installing" not in out and now == f"ii {OLD}" + ("" if C.APT else "-1") and not left and (not quick or seconds < 20) and "root:" not in out
    L.check(f"refused: {label}", ok, f"status={status} in {seconds}s, VOCO {now!r}, staging {left!r}: {out[-300:]!r}")
    if ok and says and not re.search(says, out): L.note(f"refused: {label}: the reason it gives", out[-300:])
    return ok


def arguments():
    for label, argv in (("no arguments", ""), ("only a folder", C.quote(GOOD)), ("three arguments", f"{GOOD} {V} extra"), ("an option in place of the folder", f"--help {V}")):
        refuse(label, None, None, argv=argv)
    refuse("run by the person, not root", GOOD, V, user="tester")
    refuse("root without PKEXEC_UID (sudo, not pkexec)", GOOD, V, uid=None)
    for uid in ("abc", "-1", "'1000 0'", "99999999999999999999", "1000x"): refuse(f"PKEXEC_UID={uid}", GOOD, V, uid=uid)
    refuse("PKEXEC_UID of another user than the folder's owner", GOOD, V, uid="65534")
    for bad in ("", "2026.0", "2026.0.82.1", "v2026.0.82", "2026.0.82-1", " 2026.0.82", "2026.0.82 ", "../../../etc/passwd", "2026.0.82/../../x", "2026.0.82\n", "--version", "2026.0.082", "2026.0.-82", "９９９９.0.0", "2026.0.82;id", "$(id)", "%s%n"):
        refuse(f"version {bad!r}", GOOD, bad)
    refuse(f"the installed release itself ({OLD}): not newer", GOOD, OLD, r"not older")
    refuse("an older release (2026.0.80)", GOOD, "2026.0.80", r"not older")
    refuse("a release whose files aren't in the folder (9999.0.0)", GOOD, "9999.0.0")


CASES = (
    # the folder
    ("a relative folder", "", "home/tester/upd-lab/good"),
    ("a folder that doesn't exist", "rm -rf $d", None),
    ("a file in place of the folder", "rm -rf $d; echo x > $d; chown tester: $d; chmod 600 $d", None),
    ("a symlink to the good folder", "rm -rf $d; ln -s $good $d; chown -h tester: $d", None),
    ("a folder everyone can read (0755)", "chmod 755 $d", None),
    ("a folder its group can enter (0710)", "chmod 710 $d", None),
    ("a folder others can enter (0701)", "chmod 701 $d", None),
    ("a folder that is root's", "chown root:root $d", None),
    ("a folder that is another user's", "chown nobody $d", None),
    # the signed checksum list
    ("no checksum list", "rm $d/voco_checksums.txt", None),
    ("the checksum list is a symlink to /etc/shadow", "ln -sf /etc/shadow $d/voco_checksums.txt; chown -h tester: $d/voco_checksums.txt", None),
    ("the checksum list is root's file", "chown root: $d/voco_checksums.txt", None),
    ("the checksum list has a second name (a hard link)", "ln $d/voco_checksums.txt $d/second-name", None),
    ("the checksum list is 100 KiB long", "head -c 102400 /dev/zero | tr '\\0' '#' >> $d/voco_checksums.txt", None),
    ("the checksum list is a named pipe nobody writes to", "rm $d/voco_checksums.txt; mkfifo $d/voco_checksums.txt; chown tester: $d/voco_checksums.txt", None),
    ("the checksum list is a folder", "rm $d/voco_checksums.txt; mkdir $d/voco_checksums.txt; chown tester: $d/voco_checksums.txt", None),
    ("the checksum list has a line that wasn't signed", "echo \"$(sha256sum /etc/hostname | cut -c1-64)  evil.deb\" >> $d/voco_checksums.txt", None),
    ("the checksum list lists another digest for the package", "sed -i \"s/^[0-9a-f]\\{64\\}\\(  $p\\)$/$(printf 0%.0s $(seq 64))\\1/\" $d/voco_checksums.txt", None),
    ("no signature", "rm $d/voco_checksums.txt.asc", None),
    ("an empty signature", ": > $d/voco_checksums.txt.asc", None),
    ("the signature of another list (2026.0.81's)", "cp $rel81/voco_checksums.txt.asc $d/; chown tester: $d/*", None),
    ("a good signature by another key", "export GNUPGHOME=$(mktemp -d); gpg --batch --quiet --pinentry-mode loopback --passphrase '' --quick-generate-key lab@example.invalid ed25519 sign never 2>&1 | tail -1; rm $d/voco_checksums.txt.asc; "
     "gpg --batch --quiet --pinentry-mode loopback --passphrase '' --armor --detach-sign -o $d/voco_checksums.txt.asc $d/voco_checksums.txt && chown tester: $d/*; rm -rf $GNUPGHOME", None),
    ("the signed list and signature of 2026.0.81, the package of 2026.0.82", "cp $rel81/voco_checksums.txt $rel81/voco_checksums.txt.asc $good/$p $d/; chown tester: $d/*", None),
    # the package
    ("no package", "", None),
    ("the package is a symlink to the good package", "ln -s $good/$p $d/$p; chown -h tester: $d/$p", None),
    ("the package is a symlink to /dev/zero", "ln -s /dev/zero $d/$p; chown -h tester: $d/$p", None),
    ("the package has a second name (a hard link)", "echo x > $d/$p; ln $d/$p $d/second-name; chown tester: $d/*", None),
    ("the package is root's file", "echo x > $d/$p", None),
    ("the package is a named pipe nobody writes to", "mkfifo $d/$p; chown tester: $d/$p", None),
    ("the package is a folder", "mkdir $d/$p; chown tester: $d/$p", None),
    ("the package is 3 GiB of nothing", "truncate -s 3G $d/$p; chown tester: $d/$p", None),
    ("the package is an empty file", ": > $d/$p; chown tester: $d/$p", None),
    ("the package is the signed 2026.0.81 under the new name", "cp $rel81/$p81 $d/$p; chown tester: $d/$p", None),
    ("the package is the good one with one byte more", "cp $good/$p $d/$p; printf x >> $d/$p; chown tester: $d/$p", None),
    ("the package is the good one with its last byte missing", "cp $good/$p $d/$p; truncate -s -1 $d/$p; chown tester: $d/$p", None),
)


def hostile():
    pre = f"d={BASE}/case; good={GOOD}; p={NAME(V)}; p81={NAME(OLD)}; rel81={REL(OLD)}; "
    for label, prep, folder in CASES:
        rc, out = L.sh(pre + f"rm -rf $d; mkdir -p $d; cp $good/voco_checksums.txt $good/voco_checksums.txt.asc $d/; chown -R tester: $d; chmod 700 $d; {prep}", timeout=300)
        if "gpg" in prep and L.sh(pre + "test -s $d/voco_checksums.txt.asc")[0] != 0: L.note(f"refused: {label}", "not tested: this system has no gpg to sign with " + out[-200:]); continue
        refuse(label, folder or f"{BASE}/case", V, quick=not any(w in label for w in ("2026.0.81", "one byte", "last byte")))
    L.sh(f"rm -rf {BASE}/case")
    # One byte of the good package changed in place, at its start, middle and end, and put back.
    size = int(L.sh(f"stat -c %s {GOOD}/{NAME(V)}")[1].strip())
    for where, at in (("first", 0), ("middle", size // 2), ("last", size - 1)):
        L.sh(f"f={GOOD}/{NAME(V)}; dd if=$f of=/root/byte bs=1 skip={at} count=1 status=none; printf '\\x5a' | cmp -s - /root/byte && printf '\\x5b' > /root/flip || printf '\\x5a' > /root/flip; dd if=/root/flip of=$f bs=1 seek={at} conv=notrunc status=none")
        refuse(f"the package with its {where} byte changed", GOOD, V, quick=False)
        L.sh(f"dd if=/root/byte of={GOOD}/{NAME(V)} bs=1 seek={at} conv=notrunc status=none")
    same = L.sh(f"cd {GOOD} && grep -F '  {NAME(V)}' voco_checksums.txt | sha256sum -c - 2>&1 | tail -1")[1]
    L.check("the lab put the good package back as it was", "OK" in same, same)


def real_path():
    extra = f"cd {GOOD} && echo junk > notes.txt && echo x > .hidden && cp voco_checksums.txt voco_latest_checksums.txt && mkdir sub && printf '#!/bin/sh\\ntouch /root/pwned\\n' > postinst && chmod 755 postinst && chown -R tester: ."
    L.sh(extra)
    if not C.APT:
        status, out, seconds = call(GOOD, V, binary="/usr/libexec/voco-update-helper")
        L.note(f"Fedora: {OLD}'s own installed helper (the DNF '--' fault already fixed on this branch)", f"status={status} in {seconds}s: {out[-400:]!r}; VOCO {C.state()!r}, staging {staged()!r}")
        if C.installed(V): put_earlier()
    status, out, seconds = call(GOOD, V); now = C.state()
    stages = re.findall(r"VOCO-UPDATE [^\n]+", out)
    L.check(f"the real upgrade {OLD} to {V} through the helper: status 0 and the three stages", status == 0 and stages == ["VOCO-UPDATE verifying", "VOCO-UPDATE installing", f"VOCO-UPDATE installed {V}"], f"status={status} in {seconds}s stages={stages}\n{out[-700:]}")
    L.check(f"the real upgrade: {V} is installed and the package manager in order", C.installed(V) and C.health("the real upgrade"), now)
    L.check("the real upgrade: the staging folder is gone, other files in the folder were not run", not staged() and L.sh("test -e /root/pwned")[0] != 0, f"staging {staged()!r}")
    L.note("the real upgrade: seconds, and the package manager's own words", f"{seconds}s\n{out[-900:]}")
    status, out, seconds = call(GOOD, V)
    L.check("the same release again is refused as not newer", status == 10 and "not older" in out, f"status={status}: {out[-300:]!r}")
    L.sh(f"cd {GOOD} && rm -rf notes.txt .hidden voco_latest_checksums.txt sub postinst")
    L.me("voco --version; voco --check-desktop-input; echo check-desktop-input=$?", quiet=False)
    C.denials("after the real upgrade through the helper")


def stub(on):
    if on: L.sh(f"[ -e {PM}.lab-real ] || mv {PM} {PM}.lab-real; cat > {PM}; chmod 755 {PM}; : > /root/stub.log; echo 0 > /root/stub.sleep", stdin=STUB)
    else: L.sh(f"[ -e {PM}.lab-real ] && rm -f {PM} && mv {PM}.lab-real {PM}; ls -l {PM} | cut -c1-120", quiet=False)


SWAP = r'''
import os, sys, time, random, signal
mode, folder, pkg, evil, other = sys.argv[1:6]
p = os.path.join(folder, pkg); end = time.time() + float(sys.argv[6]); n = 0; stop = []
signal.signal(signal.SIGTERM, lambda *a: stop.append(1))   # asked to stop: finish the swap in hand, so everything is back in place
def going(): return not stop and time.time() < end
if mode == "rename":       # the good package and a signed package of another release change places under one name
    side = p + ".side"
    if not os.path.exists(side): os.replace(evil, side)
    def swap(): os.rename(p, p + ".tmp"); os.rename(side, p); os.rename(p + ".tmp", side)
    while going(): swap(); n += 1; time.sleep(random.uniform(0, .4))
    if n % 2: swap()
elif mode == "scribble":   # bytes of the good package are overwritten in place and put back, its size unchanged
    size = os.path.getsize(p); f = open(p, "r+b")
    while going():
        at = random.randrange(size - 8); f.seek(at); old = f.read(8); f.seek(at); f.write(b"\xff" * 8); f.flush(); time.sleep(random.uniform(0, .25)); f.seek(at); f.write(old); f.flush(); n += 1; time.sleep(random.uniform(0, .25))
elif mode == "folder":     # the folder itself is moved away and a look-alike put in its place, back and forth
    while going():
        os.rename(folder, folder + ".away"); os.rename(other, folder); time.sleep(random.uniform(0, .4)); os.rename(folder, other); os.rename(folder + ".away", folder); n += 1; time.sleep(random.uniform(0, .4))
elif mode == "lists":      # the signed list and signature of another release change places with the right ones
    names = ("voco_checksums.txt", "voco_checksums.txt.asc")
    while going():
        for a in names: os.rename(os.path.join(folder, a), os.path.join(folder, a + ".good")); os.rename(os.path.join(other, a), os.path.join(folder, a))
        time.sleep(random.uniform(0, .3))
        for a in names: os.rename(os.path.join(folder, a), os.path.join(other, a)); os.rename(os.path.join(folder, a + ".good"), os.path.join(folder, a))
        n += 1; time.sleep(random.uniform(0, .3))
print("swaps", n)
'''


def races(times):
    if not C.installed(OLD) and not put_earlier(): return
    good = L.sh(f"sha256sum {GOOD}/{NAME(V)} | cut -c1-64")[1].strip()
    # A look-alike folder with the earlier release's signed files under the new package's name, and a spare copy of them.
    L.sh(f"rm -rf {BASE}/alike {BASE}/evil.pkg; mkdir -p {BASE}/alike; cp {REL(OLD)}/voco_checksums.txt {REL(OLD)}/voco_checksums.txt.asc {BASE}/alike/; cp {REL(OLD)}/{NAME(OLD)} {BASE}/alike/{NAME(V)}; cp {REL(OLD)}/{NAME(OLD)} {BASE}/evil.pkg; "
         f"cat > {BASE}/swap.py; chown -R tester: {BASE}; chmod 700 {BASE}/alike", stdin=SWAP, timeout=600)
    stub(True)
    try:
        for mode in ("rename", "scribble", "folder", "lists"):
            L.sh(": > /root/stub.log"); counts = {}; t = time.monotonic()
            L.sh(f"systemctl reset-failed lab-swap 2>/dev/null; systemd-run -q --unit=lab-swap --uid=tester python3 {BASE}/swap.py {mode} {GOOD} {NAME(V)} {BASE}/evil.pkg {BASE}/alike {times * 8 + 60}")
            for i in range(times):
                status, out, seconds = call(GOOD, V, timeout=300); counts[status] = counts.get(status, 0) + 1
                if status not in (10, 12): L.log(f"race {mode} {i}: status={status} {out[-300:]!r}")
            L.sh("systemctl stop lab-swap 2>/dev/null; journalctl -u lab-swap --no-pager -n 3 2>/dev/null | cut -c1-200; true", quiet=False, timeout=200); time.sleep(1)   # it finishes the swap in hand before it ends
            L.sh(f"ls -la {GOOD} {BASE} | cut -c1-110", quiet=False)
            asked = L.sh("sort /root/stub.log | uniq -c")[1]; wrong = [l for l in asked.splitlines() if good not in l]
            L.check(f"race, {mode}, {times} runs: the package manager was only ever asked to install the verified package", not wrong and VERSION_STILL(), f"statuses {counts} in {round(time.monotonic() - t)}s; asked to install: {asked[-400:] or 'nothing'}")
            L.check(f"race, {mode}: every run ended as refused (10) or handed over the verified package (12 with the stand-in), and left nothing staged", set(counts) <= {10, 12} and not staged(), f"{counts}, staging {staged()!r}")
            if L.sh(f"sha256sum {GOOD}/{NAME(V)} | cut -c1-64")[1].strip() != good or L.sh(f"cmp {GOOD}/voco_checksums.txt {REL(V)}/voco_checksums.txt")[0] != 0:
                L.check(f"race, {mode}: the lab's swapper left the folder as it found it", False, L.sh(f"ls -la {GOOD} {BASE}")[1][-600:])
                L.sh(f"rm -rf {GOOD} {BASE}/good.away {BASE}/alike; mkdir -p {GOOD} {BASE}/alike; cp {REL(V)}/voco_checksums.txt {REL(V)}/voco_checksums.txt.asc {REL(V)}/{NAME(V)} {GOOD}/; cp {REL(OLD)}/voco_checksums.txt {REL(OLD)}/voco_checksums.txt.asc {BASE}/alike/; cp {REL(OLD)}/{NAME(OLD)} {BASE}/alike/{NAME(V)}; chown -R tester: {BASE}; chmod 700 {GOOD} {BASE}/alike", timeout=600)
    finally:
        stub(False)
    L.check("the lab put the real package manager back", L.sh(f"{PM} --version >/dev/null 2>&1 && test ! -e {PM}.lab-real")[0] == 0 and C.health("after the races"), L.sh(f"ls -l {PM}*")[1])


def together(times=4):
    """Two helpers at once, as when Install update is chosen in two sessions; then a helper killed half-way."""
    if not C.installed(OLD) and not put_earlier(): return
    stub(True)
    try:
        # Two helpers at once: the second clears the staging folder the first one's package manager is reading from.
        gone = refused = 0; both = ""
        for i in range(times):
            L.sh("echo 6 > /root/stub.sleep; : > /root/stub.log; rm -f /root/h?.out")
            L.sh(f"(cd / && env -i PATH=/usr/sbin:/usr/bin PKEXEC_UID={UID[0]} {HELPER} {GOOD} {V} > /root/h1.out 2>&1; echo status=$? >> /root/h1.out) & for i in $(seq 120); do grep -q installing /root/h1.out && break; sleep .25; done; sleep 1; (cd / && env -i PATH=/usr/sbin:/usr/bin PKEXEC_UID={UID[0]} {HELPER} {GOOD} {V} > /root/h2.out 2>&1; echo status=$? >> /root/h2.out) & wait", timeout=300)
            both = L.sh("cat /root/stub.log; echo --; tail -3 /root/h1.out; echo --; tail -3 /root/h2.out")[1]; gone += "GONE" in both; refused += "another VOCO update is still running" in both.split("--")[-1] and "status=10" in both.split("--")[-1]; L.log(f"two helpers at once, {i + 1} of {times}:", both[-400:])
        L.check(f"two helpers at once, {times} times: neither takes the other's staged package away", not gone, f"taken away {gone} of {times} times; the last: {both[-600:]}")
        L.check(f"two helpers at once, {times} times: the second is refused, and says that another update is still running", refused == times, f"{refused} of {times}; the last: {both[-500:]}")
        # A helper killed while the package manager works leaves its copy of the package behind.
        L.sh("echo 20 > /root/stub.sleep; rm -f /root/h3.out")
        L.sh(f"(cd / && env -i PATH=/usr/sbin:/usr/bin PKEXEC_UID={UID[0]} {HELPER} {GOOD} {V} > /root/h3.out 2>&1 &) ; for i in $(seq 60); do grep -q installing /root/h3.out && break; sleep .5; done; sleep 1; pkill -KILL -f '^{HELPER} '; pkill -f '[s]leep 20'; sleep 1", timeout=120)
        left = staged(); L.note("a helper killed while the package manager works: what stays in the staging folder (megabytes last)", left or "nothing")
        L.sh("echo 0 > /root/stub.sleep"); status, out, seconds = call(GOOD, V, timeout=300)
        L.check("the next run of the helper clears what a killed one left", not staged(), f"status={status}, staging {staged()!r}")
    finally:
        stub(False)
    L.check("the lab put the real package manager back", L.sh(f"{PM} --version >/dev/null 2>&1 && test ! -e {PM}.lab-real")[0] == 0 and C.health("after the races"), L.sh(f"ls -l {PM}*")[1])
def VERSION_STILL(): return C.installed(OLD)


PARENT = r'''
import os, subprocess, sys, time
helper, folder, version, uid, delay = sys.argv[1:6]
p = subprocess.Popen([helper, folder, version], env={"PATH": "/usr/sbin:/usr/bin", "PKEXEC_UID": uid}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/")
os.set_blocking(p.stderr.fileno(), False)
while True:
    line = p.stdout.readline()
    if not line or b"installing" in line: break
t = time.monotonic()
while time.monotonic() - t < float(delay):
    try: os.read(p.stderr.fileno(), 65536)
    except (BlockingIOError, OSError): pass
    time.sleep(.02)
print("parent leaves; helper", p.pid, flush=True); os._exit(0)
'''


HOOK = "/etc/apt/apt.conf.d/98lab-hook"


def parent_dies(delays):
    """The guide: "If you quit VOCO after giving the password, the installation still finishes." APT's hooks count too, such as
    apt-listchanges of Debian's standard system: APT gives them back the signal that ends a program whose output nobody reads."""
    L.sh("cat > /root/parent.py", stdin=PARENT)
    if C.APT: L.note("the APT hooks of this computer", L.sh("apt-config dump | grep -iE 'Pre-Install-Pkgs|(Pre|Post)-Invoke' | head -20")[1])
    try:
        for delay in delays: one_parent(delay, "")
        if C.APT:
            L.sh(f"printf '#!/bin/sh\\nfor i in 1 2 3 4 5; do echo Reading changelogs; sleep .2; done\\n' > /root/hook.sh; chmod 755 /root/hook.sh; cat > {HOOK}", stdin='DPkg::Pre-Install-Pkgs { "/root/hook.sh || test $? -lt 10"; };\n')
            for delay in (.3, 1): one_parent(delay, ", with an APT hook that prints")
    finally: L.sh(f"rm -f {HOOK}")


def one_parent(delay, how):
    if not C.installed(OLD) and not put_earlier(): return
    rc, out = L.sh(f"python3 /root/parent.py {HELPER} {GOOD} {V} {UID[0]} {delay}", timeout=300)
    for i in range(90):
        if L.sh(f"pgrep -x 'apt-get|dpkg|dnf|dnf5|rpm' >/dev/null || pgrep -f '^{HELPER} ' >/dev/null")[0] != 0: break
        time.sleep(2)
    now = C.state(); audit = L.sh("dpkg --audit 2>&1 | head -6; ls /var/lib/dpkg/updates 2>/dev/null | head -3" if C.APT else "rpm -q voco 2>&1; dnf check 2>&1 | tail -4", timeout=300)[1]
    fine = C.installed(V) or C.installed(OLD)
    L.check(f"the program that asked for the update dies {delay}s into the installation{how}: VOCO is left installed, old or new, and the package manager in order", fine and C.health(f"parent gone after {delay}s"),
            f"VOCO: {now!r}; staging {staged()!r}; still running: {L.sh('pgrep -a -x apt-get; pgrep -a -x dpkg; pgrep -a -x dnf5')[1]!r}\n{audit[-500:]}")
    L.check(f"the program that asked for the update dies {delay}s into the installation{how}: the update finishes all the same", C.installed(V), f"VOCO: {now!r}\n" + (L.sh("tail -8 /var/log/apt/history.log")[1] if C.APT else ""))
    L.note(f"parent gone after {delay}s{how}: what a person finds", f"VOCO {now!r}; voco --version: {L.me('voco --version 2>&1')[1][-80:]!r}; staging {staged()!r}")
    if not fine or not C.health("mend"):
        L.sh("dpkg --configure -a 2>&1 | tail -3; apt-get install -f -y 2>&1 | tail -3" if C.APT else "dnf remove -y --duplicates 2>&1 | tail -3; dnf reinstall -y voco 2>&1 | tail -3", quiet=False, timeout=900)
    L.sh(f"rm -rf {STAGING}")


def locked():
    if not C.installed(OLD) and not put_earlier(): return
    C.hold_locks("/var/lib/dpkg/lock-frontend") if C.APT else C.hold_locks("/usr/lib/sysimage/rpm/.rpm.lock")
    status, out, seconds = call(GOOD, V, timeout=300); C.release_locks(); C.idle(); time.sleep(3)
    L.note("the helper while another program holds the package manager's lock", f"status={status} after {seconds}s, VOCO {C.state()!r}: {out[-500:]!r}")
    L.check("a locked package manager: the helper gives up with status 11 (or installs once the lock is free), within its two minutes or so", (status == 11 and seconds < 200 and C.installed(OLD)) or (status == 0 and C.installed(V)), f"status={status} after {seconds}s")
    L.check("a locked package manager: nothing stays staged, the package manager in order", not staged() and C.health("after the lock"), staged())


def polkit():
    out = L.sh("pkaction --action-id com.sergiopesch.voco.update --verbose 2>&1 | grep -E 'implicit|exec|description|message'")[1]
    L.check("the polkit action asks an active local session for an administrator's password, and allows no other", bool(re.search(r"implicit active:\s+auth_admin\b", out)) and bool(re.search(r"implicit any:\s+no", out)) and bool(re.search(r"implicit inactive:\s+no", out)), out)
    rc, out = L.sh(f"pkexec /usr/libexec/voco-update-helper {GOOD} {V} < /dev/null 2>&1; echo status=$?", "tester", timeout=60)
    L.check("pkexec from an SSH login (not the local session) is not authorized and asks nothing", "status=127" in out or "status=126" in out, out[-300:])


def run(P):
    C.setup(); C.mend(); since = L.now()
    if not prepare(): return
    for name, f, a in (("arguments", arguments, ()), ("hostile files", hostile, ()), ("polkit", polkit, ()), ("real path", real_path, ()), ("races", races, (int(P.get("races", 30)),)), ("together", together, (int(P.get("together", 4)),)),
                       ("parent dies", parent_dies, (P.get("delays", [0.3, 2, 5, 9]),)), ("locked", locked, ())):
        if P.get("only") and name not in P["only"]: continue
        if name in P.get("skip", []): continue
        C.step(name, f, *a)
    stub(False); L.sh(f"rm -rf {BASE} {STAGING} /root/pwned")
    if not C.installed(V): L.quit_voco(); C.pm(BRANCH)
    L.check("nothing crashed while the helper was abused", not L.crashes(since), "\n".join(L.crashes(since))[-600:])
    if not L.voco_pid(): L.start_voco(); L.ready(90); time.sleep(5)
