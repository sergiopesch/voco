"""Does the published release have what this branch's VOCO was found to do? It is installed in this branch's place, and
the same questions are put to it, as notes: does the browser route open the microphone behind the lock, does the lock
stop a VOCO started with the desktop and one started over SSH, how long is the microphone held after a crash in the
middle of a dictation, and are its words then on the disk? It runs last: the release stays installed.

Params: version (the newest published one), browser_tries (4), locks (3), crash (true)."""
import json, time
import vmlib as L
from scenarios import security_base as B, security_leaks, security_locked, security_origin


def say(name, ok, detail=""): return L.note(f"released: {name}", f"{'held' if ok else 'DID NOT HOLD'} | {detail}")


def installed(): return L.sh("sha256sum /usr/bin/voco | cut -c1-16")[1]


def run(P):
    if L.SNAP: return L.note("the published release", "not for the snap")
    B.watch(); B.micwatch(); B.mark("released begins"); before = installed()
    name = "/root/voco-published" + (".rpm" if L.FAMILY == "fedora" else ".deb")
    rc, out = L.sh(f"wget -q -O {name} {L.released_url(P.get('version'))} && ls -l {name}", timeout=900, quiet=False)
    L.quit_voco(); time.sleep(1); rc, out = L.pm_install(name, reinstall=True); L.sh(f"rm -f {name}")
    if not L.check("the published release is installed in this branch's place", rc == 0 and installed() != before, f"{before} -> {installed()}; {out[-300:]}"): return
    L.fresh_voco(); time.sleep(6)

    if B.has_browser_host():
        L.lock(); time.sleep(2); opened, given, tries = security_locked.browser_behind(int(P.get("browser_tries", 4))); L.unlock(); time.sleep(2)
        if L.recording(): L.cli_toggle(); time.sleep(2)
        say("a dictation asked for as the browser extension asks, behind the lock, opens no microphone", tries > 0 and not opened and not given, f"of {tries} requests {opened} opened the microphone and {given} were given words")
    for which in ("normal", "ssh"): security_origin.origin(which, int(P.get("locks", 3)), say)
    security_origin.stopped(); L.start_voco(); L.ready(90); time.sleep(5)

    if P.get("crash", True):
        clip, at = security_leaks.CRASHED["voco"]; L.sh("rm -f /var/lib/systemd/coredump/*voco*")
        ok, typed = security_leaks.crash("voco", clip, at, say); security_leaks.dumped()
        found = security_leaks.scan(security_leaks.patterns("crashed", typed), cores=True)
        cores = [f"{c['file'][:40]} ({c.get('MB')} MB, mode {c.get('mode')}, {c.get('acl')}): {sorted(c['found'])}" for c in found.get("cores", []) if c.get("found")]
        say("a crash writes no dictated words to the disk in a core dump", bool(found.get("cores")) and not cores, f"{len(found.get('cores', []))} core dumps; those that hold them: {cores}")
        say("a crash leaves its words only in Review", not [f for f in found.get("files", []) if "crashed" in f["found"] and "crash-recovery" not in f["path"]], json.dumps(found.get("files", []))[:500])
    if not L.voco_pid(): L.start_voco()
    L.fresh_voco(); time.sleep(5); B.micwatch(False); B.mark("released ends")
