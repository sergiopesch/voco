"""No room and no speed on the disk. Parts:
full      VOCO's settings and state folders on small filesystems filled to the last block, while it dictates, saves
          a setting, restarts and starts with no settings at all: settings never truncated or changed, a clear
          message, and saving works again once there is room, without a restart.
slow      the whole disk as slow as an old drive while the 600 MB speech model loads at start-up, and a shortcut
          pressed in VOCO's first seconds: what VOCO shows, what the first dictations do, whether it recovers.
writes    the disk nearly unable to write while dictating: how long until the microphone opens and VOCO is idle.
copying   a large file being copied to a disk that writes 20 or 50 MB/s while the person dictates: how long from the
          shortcut until the microphone is open, since VOCO syncs its crash journal to the disk first.
root      the whole disk full, as the person fills it, while VOCO dictates, saves a setting and starts again.
runtime   $XDG_RUNTIME_DIR full (the trigger socket and tray icons live there).
tmp       /tmp full, where it is its own filesystem.
Params: parts, speeds (MB/s for slow), write_ops, copy_speeds (MB/s), copies (presses at each)."""
import json, re, time, traceback
import vmlib as L
from scenarios import starve_kit as K

CONF, STATE, RUN = "/home/tester/.config/voco", "/home/tester/.local/state/voco", "/run/user/1000"


# A terminal whose record of what arrived is in memory, so neither a full /tmp nor a full disk can lose it.
def open_terminal():
    L.me("sed 's#/tmp/lab-term.jsonl#/dev/shm/lab-term.jsonl#' ~/guest/term.py > ~/term-home.py; rm -f /dev/shm/lab-term.jsonl")
    t, run = L.terminal_command("python3 /home/tester/term-home.py")
    if not run: return L.check("a terminal to test in", False, t)
    L.app(run, "lab-term"); L.wait("terminal", lambda: L.me("pgrep -f term-home.py")[0] == 0, 30); time.sleep(3); L.q.click(640, 420); time.sleep(.6)
    L.focused(text, t); return t
def text(): return "".join(json.loads(l)["b"] for l in L.me("cat /dev/shm/lab-term.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{"))
def close_terminal(): L.me("pkill -f term-home.py; systemctl --user stop lab-term 2>/dev/null; true"); time.sleep(1)
def trial(label, ids=None, **k): return K.trial(label, ids or L.LONGER, read=text, **k)


def small(path, mb, tag, keep=True):
    """Puts a small ext4 filesystem over a folder, with what was in it copied in."""
    img = f"/root/lab-{tag}.img"
    rc, out = L.sh(f"umount {path} 2>/dev/null; rm -rf /root/keep-{tag}; mkdir -p {path} /root/keep-{tag} && cp -a {path}/. /root/keep-{tag}/ && truncate -s {mb}M {img} && mkfs.ext4 -q -F -m 0 {img} && "
                   f"mount -o loop {img} {path} && rmdir {path}/lost+found && {('cp -a /root/keep-' + tag + '/. ' + path + '/ &&') if keep else ''} chown tester:tester {path} && chmod 700 {path} && "
                   f"(restorecon -R {path} 2>/dev/null; true) && df -k {path} | tail -1", quiet=False)
    return rc == 0
FILL = r'''
import os, sys, time
# Every last block: one large file, then files of one block each until none can be written (a filesystem keeps some
# back for its own records while a large file grows, so one large file alone leaves room for VOCO's settings).
path, keep = sys.argv[1], int(sys.argv[2])
def put(name, size):
    f, n = -1, 0
    try:
        f = os.open(name, os.O_WRONLY | os.O_CREAT, 0o600)
        while n < size: n += os.write(f, b"x" * min(1 << 20, size - n))
        os.fsync(f); return True
    except OSError: return False
    finally:
        if f >= 0: os.close(f)
def gone(name):
    try: os.unlink(name); return True
    except OSError: return False
def room(): s = os.statvfs(path); return s.f_bavail * s.f_frsize
big = room() - (1 << 20)
if big > (64 << 20):   # reserved, not written: the runner's own disk is small
    f = os.open(path + "/lab-fill", os.O_WRONLY | os.O_CREAT, 0o600); os.posix_fallocate(f, 0, big); os.close(f)
put(path + "/lab-fill1", 1 << 40)
i = bad = 0
while bad < 3 and i < 1500:
    i += 1
    if not put(f"{path}/lab-fill-{i}", 4096): bad += 1; gone(f"{path}/lab-fill-{i}"); os.sync(); time.sleep(.3)
freed = sum(gone(f"{path}/lab-fill-{k + 1}") for k in range(keep))
if freed < keep: os.truncate(path + "/lab-fill1", max(0, os.path.getsize(path + "/lab-fill1") - 4096 * (keep - freed)))
os.sync(); print("bytes left for the person:", room(), "small files:", i, "inodes left:", os.statvfs(path).f_favail)
'''
def fill(path, blocks=0):
    """Fills a filesystem as the person can, to the last block, or leaves room for some files of one block."""
    out = L.py(FILL, args=f"{path} {blocks}", timeout=400)[1]; L.log("filled", path, out); return out
def free(path): L.me(f"rm -f {path}/lab-fill*; sync; df -k {path} | tail -1", quiet=False)
def back(path, tag):
    """Takes the small filesystem away again and keeps what VOCO wrote there."""
    L.sh(f"rm -rf /root/new-{tag}; mkdir /root/new-{tag}; cp -a {path}/. /root/new-{tag}/; umount {path} || umount -l {path}; cp -a /root/new-{tag}/. {path}/; rm -f {path}/lab-fill*; chown -R tester:tester {path}; ls -la {path}", quiet=False)


def settings():
    """What the settings file holds, whether it still parses, and anything left beside it."""
    c = L.config(); ls = L.me(f"ls -la {CONF}; sha256sum {CONF}/config.json")[1]
    return c, ls
def popover():
    """A click on VOCO's launcher while it runs: the popover opens."""
    L.me(f"systemctl --user reset-failed lab-launch 2>/dev/null; systemd-run --user --collect -q --unit=lab-launch -p KillMode=process -- gio launch {L.ENTRY}"); time.sleep(4)
def open_settings():
    popover(); ok = L.press("Settings", 15); time.sleep(3); return ok
def choose(spelling):
    """Chooses a spelling on the Settings page and returns what the window then says."""
    ok = L.press(spelling, 12); time.sleep(3)
    return ok, L.names(), L.screen_words()
def hide(): L.press("Hide to tray", 6); time.sleep(1.5); L.q.click(640, 420); time.sleep(.5)
SPEAKS = r"(?i).{0,60}(no space|disk is full|out of space|could ?n[o']t save|could not save|not saved|storage|os error).{0,80}"
def speaks(names, words):
    """What the window or the screen says about a save that failed."""
    return [m[0].strip() for m in re.finditer(SPEAKS, names + "\n" + words)][:4]


def full(P):
    L.quit_voco(); time.sleep(1)
    if not (small(CONF, 8, "conf") and small(STATE, 16, "state", keep=False)): return L.check("small filesystems for the settings and state", False, "")
    pid = K.start(); time.sleep(8); c0, ls0 = settings()
    L.check("VOCO starts with its settings on a small filesystem", bool(pid) and bool(c0), f"{ls0}\n{K.status()!r}")
    trial("settings and state on small filesystems with room", L.SHORT, must="whole")
    c0, ls0 = settings(); L.log("settings before:\n" + ls0); n0 = len(K.notes())

    # Not one block left, in both folders.
    fill(CONF); fill(STATE)
    trial("dictating with the settings and state folders full", L.LONGER, must="whole")
    trial("dictating again with them full", L.SHORT, must="whole")
    L.note("what VOCO said with the folders full", K.said(n0))
    ok = open_settings(); L.q.shot("full-settings")
    ok2, names, words = choose("American English"); L.q.shot("full-save-refused")
    c1, ls1 = settings()
    L.check("a full disk never changes or truncates the settings", c1 == c0, f"opened Settings={ok} chose={ok2}\n{ls1}\nbefore={json.dumps(c0)[:300]}\nafter={json.dumps(c1)[:300]}")
    L.check("no half-written file is left beside the settings", ".tmp-" not in ls1, ls1)
    told = speaks(names, words)
    L.check("a setting that can't be saved says why", ok and ok2 and bool(told), f"what speaks of it: {told}\nthe window: {names[-900:]}\nthe screen: {words[-600:]}")
    L.note("what VOCO's log says of the failed save", K.voco_said(8, "(?i)save|space|config|settings"))

    # Room for one block only: the settings fit, their copy beside them doesn't.
    free(CONF); fill(CONF, 1)
    was = (L.config() or {}).get("englishSpelling"); ok3, names, words = choose("British English" if was == "american" else "American English"); L.q.shot("one-block-left"); c2, ls2 = settings()
    last = L.me(f"python3 -c 'import json; json.load(open(\"{CONF}/config.json.last\")); print(\"parses\")' 2>&1 | tail -1")[1]
    same = bool(c2) and {k: v for k, v in c2.items() if k != "englishSpelling"} == {k: v for k, v in c0.items() if k != "englishSpelling"}
    L.check("with one block of room the settings and their copy stay whole", same and ".tmp-" not in ls2 and "parses" in last,
            f"chose={ok3} spelling was {was!r} and is now {c2 and c2.get('englishSpelling')!r}; the copy: {last}\n{ls2}\nthe screen: {words[-400:]}")

    # Room again, the same VOCO: the save must now work, and dictation with it.
    free(CONF); free(STATE)
    was = (L.config() or {}).get("englishSpelling"); want, label = ("british", "British English") if was == "american" else ("american", "American English")
    ok4, names, words = choose(label); c3, ls3 = settings()
    L.check("once there is room the same VOCO saves the setting", bool(c3) and c3.get("englishSpelling") == want, f"was {was!r}, chose {label}={ok4}\n{ls3}\nthe screen: {words[-400:]}")
    choose("British English"); hide()
    trial("dictating after room came back, no restart", L.SHORT, must="whole")

    # Full again, and VOCO started anew: with its settings, then with none.
    fill(CONF); fill(STATE); n1 = len(K.notes()); c4, _ = settings()
    L.quit_voco(); time.sleep(1); pid = K.start(); time.sleep(8)
    c5, ls5 = settings()
    L.check("VOCO starts with both folders full and keeps its settings", bool(pid) and c5 == c4, f"{K.status()!r} said={K.said(n1)}\n{ls5}\n{K.voco_said(12, '(?i)warn|error|space|config')}")
    trial("dictating after a start with both folders full", L.SHORT, must="whole")
    L.quit_voco(); time.sleep(1); L.sh(f"mkdir -p /root/aside; mv {CONF}/config.json {CONF}/config.json.last /root/aside/; ls -la {CONF}"); fill(CONF)   # the room they left too
    n2 = len(K.notes()); pid = K.start(seconds=40); time.sleep(8); L.q.shot("no-settings-full-disk")
    L.note("a start with no settings file and no room to write one", f"runs={bool(pid)} worker={bool(K.worker_pid())} status={K.status()!r} said={K.said(n2)}\n{L.me('ls -la ' + CONF)[1]}\n{K.voco_said(12, '(?i)warn|error|space|config|settings')}")
    popover(); time.sleep(2); L.q.shot("no-settings-full-disk-window"); L.note("its window", L.names()[-700:] + " | " + L.screen_words()[-500:])
    r = trial("a dictation with no settings file and no room", L.SHORT, open_wait=8)
    L.note("that dictation", r["verdict"])
    L.quit_voco(); time.sleep(1)
    L.sh(f"rm -f {CONF}/config.json {CONF}/config.json.last {CONF}/.config*; mv /root/aside/config.json /root/aside/config.json.last {CONF}/; chown tester:tester {CONF}/config.json*")
    free(CONF); free(STATE); back(CONF, "conf"); back(STATE, "state")
    L.seed_config(); pid = K.start(); time.sleep(8)
    trial("after the small filesystems are gone", L.SHORT, must="whole")


def model_ready(since_lines, seconds):
    """Waits for VOCO's word on the speech model after a start: ('ready'|'failed'|'nothing', seconds, its lines)."""
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        said = K.voco_said(500, "Nemotron|speech model|Speech worker|worker").splitlines()[since_lines:]
        if any("streaming model ready" in l for l in said): return "ready", round(time.monotonic() - t, 1), said
        if any("startup failed" in l for l in said): return "failed", round(time.monotonic() - t, 1), said
        time.sleep(1)
    return "nothing", seconds, K.voco_said(500, "Nemotron|speech model|Speech worker|worker").splitlines()[since_lines:]
def lines(): return len(K.voco_said(500, "Nemotron|speech model|Speech worker|worker").splitlines())


def slow(P):
    """The model read from a slow disk at start-up: VOCO waits 30 s for its worker."""
    size = int(L.sh(f"stat -c %s {K.MODEL}")[1].strip() or 0) // 1000000
    L.note("the speech model", f"{size} MB; {K.cached_mb()} MB of it in the file cache now")
    for speed in P.get("speeds", [0, 30, 20]):
        L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); time.sleep(1.5)
        left = K.forget_model(); n0 = len(K.notes()); l0 = lines()
        if speed and not K.disk_speed(read_mb=speed): L.note("a slow disk", "QEMU refused the limit"); return
        label = f"start-up with the model on a disk that reads {speed} MB/s" if speed else "start-up with the model not in memory, the disk at full speed"
        t0 = time.monotonic(); K.start(wait=False); early = []
        for moment in (4, 12, 25):
            time.sleep(max(0, moment - (time.monotonic() - t0))); early.append(f"{moment}s: {K.status()!r}")
        what, took, said = model_ready(l0, 240)
        took = round(time.monotonic() - t0, 1)
        L.note(label, f"model {what} after {took} s; cache held {left} MB before, {K.cached_mb()} MB after; shown meanwhile {early}; now {K.status()!r}; said {K.said(n0)}; log {said[-4:]}; worker {K.worker_log(1)[-260:]}")
        if what != "ready":
            L.q.shot(f"slow-start-{speed}")
            # The disk is still slow. What do the next dictations do, and what does VOCO show once one works?
            for i in range(4):
                r = trial(f"dictation {i + 1} after the model missed its 30 s at {speed} MB/s", L.LONGER, open_wait=15, settle=40)
                L.note(f"after dictation {i + 1}", f"{r['verdict']}; VOCO shows {K.status()!r}; cache {K.cached_mb()} MB; worker {'runs' if K.worker_pid() else 'none'}")
                if r["verdict"] == "whole": break
                time.sleep(20)
            K.disk_speed(); time.sleep(2)
            r = trial(f"a dictation once the disk is fast again, after {speed} MB/s", L.SHORT)
            shows = K.status(); L.q.shot(f"after-slow-start-{speed}")
            L.check(f"after a slow start at {speed} MB/s VOCO shows it is ready once dictation works", r["verdict"] != "whole" or "attention" not in shows.lower(),
                    f"dictation: {r['verdict']}; VOCO shows {shows!r}; panel: {L.screen_words()[:160]!r}")
        K.disk_speed()
    # The shortcut in VOCO's first seconds, model not in memory, disk at full speed: as at a login.
    for wait in P.get("early", [2, 5]):
        L.quit_voco(); L.me("pkill -9 -f stream_worker.py; true"); time.sleep(1.5); K.forget_model(); l0 = lines()
        t0 = time.monotonic(); K.start(wait=False); time.sleep(wait)
        r = trial(f"the shortcut {wait} s after VOCO starts, the model still loading", L.LONGER, open_wait=15, settle=40)
        what, took, said = model_ready(l0, 120)
        L.note(f"the shortcut {wait} s after a start", f"{r['verdict']}; said {r['said']}; model {what} {round(time.monotonic() - t0, 1)} s after the start; worker {K.worker_log(1)[-200:]}")
        trial(f"the next dictation after an early one ({wait} s)", L.SHORT, must="whole")


def copying(P):
    """What a person sees who dictates while a large file is copied to a slow disk (a USB stick or an old drive with
    the home folder on it). VOCO saves and syncs its crash journal before it opens the microphone, and a sync waits
    for the disk's backlog. What is said before the microphone opens is lost, so the wait is what counts."""
    def times(label, n):
        out = []
        for i in range(n):
            before = text(); t = time.monotonic(); L.toggle(); shown = ""
            while time.monotonic() - t < 45 and not L.recording():
                if time.monotonic() - t > 1.5 and not shown: shown = K.status(); L.q.shot(f"copying-{label}-{i + 1}")
                time.sleep(.1)
            opened = round(time.monotonic() - t, 1) if L.recording() else None
            if opened is None: L.log("the microphone never opened:", K.status(), K.voco_said(6)); time.sleep(20); out.append((None, shown, "")); K.rest(label); continue
            L.say(L.SHORT); time.sleep(.6); L.toggle(); t = time.monotonic(); got = L.settle(text, before, seconds=40)[len(before):]; K.closes(20)
            out.append((opened, shown, "words ok" if L.good(L.reference(L.SHORT), got) else f"got {got!r}")); time.sleep(1.5)
        return out
    L.note("the filesystem of the home folder", L.sh("findmnt -T /home/tester -no FSTYPE,OPTIONS; cat /proc/sys/vm/dirty_ratio /proc/sys/vm/dirty_background_ratio")[1])
    base = times("no-copy", 4); L.note("shortcut to microphone, the disk at rest", f"{[b[0] for b in base]} s")
    for speed in P.get("copy_speeds", [20, 50]):
        if not K.disk_speed(write_mb=speed): L.note("a slow disk", "QEMU refused the limit"); return
        L.app("sh -c 'while :; do dd if=/dev/zero of=/home/tester/lab-copy bs=1M count=3000 2>/dev/null; done'", "lab-copy"); time.sleep(20)
        L.sh("grep -E '^(Dirty|Writeback):' /proc/meminfo", quiet=False)
        got = times(f"{speed}MB", P.get("copies", 8)); L.me("systemctl --user stop lab-copy; rm -f ~/lab-copy; true", timeout=300); K.disk_speed(); L.sh("sync", timeout=300); time.sleep(3)
        opened = [g[0] for g in got]; late = [o for o in opened if o is None or o > 2]
        L.check(f"while a file is copied to a disk that writes {speed} MB/s the microphone opens within 2 s", not late,
                f"{len(late)} of {len(got)} later than 2 s; shortcut to microphone {opened} s (disk at rest {[b[0] for b in base]} s); shown meanwhile {sorted({g[1] for g in got if g[1]})}; {[g[2] for g in got]}")
        trial(f"right after the copy at {speed} MB/s", L.SHORT, must="whole")


def root(P):
    """The whole disk full, as the person's own files fill it."""
    HOME = "/home/tester"; kind = L.sh(f"findmnt -T {HOME} -no FSTYPE")[1].strip(); n0 = len(K.notes()); c0, _ = settings()
    trial("before the disk is full", L.SHORT, must="whole"); fill(HOME)
    L.sh("df -h / /tmp /dev/shm | cat; df -i / | tail -1", quiet=False)
    trial(f"dictating with the whole disk ({kind}) full", L.LONGER, must="whole"); L.note("what VOCO said on a full disk", list(dict.fromkeys(K.said(n0))))
    ok = open_settings(); was = (c0 or {}).get("englishSpelling"); ok2, names, words = choose("British English" if was == "american" else "American English"); L.q.shot("root-full-save")
    c1, ls1 = settings(); told = speaks(names, words)
    L.check("the whole disk full: the settings are what they were, or what was chosen and shown as saved", bool(c1) and {**c1, "englishSpelling": was} == c0 and ".tmp-" not in ls1,
            f"opened={ok} chose={ok2} was {was!r} is {c1 and c1.get('englishSpelling')!r}; what speaks of a failed save: {told}\n{ls1}\nthe window: {names[-500:]}")
    hide(); c2, _ = settings(); n1 = len(K.notes()); L.quit_voco(); time.sleep(1); pid = K.start(); time.sleep(10); c3, ls3 = settings(); L.q.shot("root-full-start")
    L.check("VOCO starts with the whole disk full and keeps its settings", bool(pid) and bool(c3) and c3 == c2, f"{K.status()!r} said={K.said(n1)}\n{ls3}\n{K.voco_said(10, '(?i)warn|error|space')}")
    trial("dictating after a start with the whole disk full", L.SHORT, must="whole")
    free(HOME); trial("once the disk has room again, no restart", L.SHORT, must="whole")


def writes(P):
    """A disk that can hardly write: the crash journal is saved and synced before the microphone opens."""
    base = trial("the disk at full speed", L.SHORT, must="whole")
    for ops in P.get("write_ops", [8, 2]):
        if not K.disk_speed(write_ops=ops): L.note("a slow disk", "QEMU refused the limit"); return
        time.sleep(1)
        a = trial(f"the disk writes {ops} times a second", L.LONGER, open_wait=40, settle=60)
        b = trial(f"the disk writes {ops} times a second, a short dictation", L.SHORT, open_wait=40, settle=60)
        K.disk_speed(); time.sleep(3)
        L.note(f"a disk that writes {ops} times a second", f"microphone opened after {a['opened']} s and {b['opened']} s (at full speed {base['opened']} s); "
               f"idle {a.get('idle_after_s')} s and {b.get('idle_after_s')} s after the stop (at full speed {base.get('idle_after_s')} s); {a['verdict']} / {b['verdict']}")
        trial(f"right after the disk wrote {ops} times a second", L.SHORT, must="whole")


UNIT = "[Unit]\nDescription=lab: VOCO started without systemd-run\n[Service]\nEnvironment=VOCO_PERFORMANCE_LOG=1 RUST_LOG=debug\nExecStart=/usr/bin/voco\n"
def runtime(P):
    """$XDG_RUNTIME_DIR full. systemd-run needs room there, so VOCO's restart uses a unit written beforehand."""
    L.me("mkdir -p ~/.config/systemd/user && cat > ~/.config/systemd/user/lab-voco-plain.service && systemctl --user daemon-reload", stdin=UNIT)
    L.sh(f"df -k {RUN} | tail -1; ls -la {RUN}/voco", quiet=False)
    L.me(f"dd if=/dev/zero of={RUN}/lab-fill bs=1M 2>/dev/null; dd if=/dev/zero of={RUN}/lab-fill2 bs=1k 2>/dev/null; df -k {RUN} | tail -1", quiet=False, timeout=600)
    n0 = len(K.notes())
    trial("dictating with the runtime folder full", L.LONGER, must="whole")
    rc, out = L.me("voco --toggle; echo rc=$?"); time.sleep(2); live = L.recording()
    if live: L.me("voco --toggle"); time.sleep(3)
    L.check("voco --toggle reaches VOCO with the runtime folder full", "rc=0" in out and live, f"{out} recording={live}")
    L.me("pkill -x voco"); L.wait("VOCO to quit", lambda: not L.voco_pid(), 15); L.me("systemctl --user stop lab-voco 2>/dev/null; true"); time.sleep(1)
    rc, out = L.me("systemctl --user start lab-voco-plain; echo rc=$?"); time.sleep(12); pid = L.voco_pid()
    L.q.shot("runtime-full-start")
    L.note("a start with the runtime folder full", f"runs={bool(pid)} start={out} status={K.status()!r} said={K.said(n0)}\n{K.voco_said(10)}")
    if pid:
        trial("a dictation after a start with the runtime folder full", L.SHORT)
    else:
        L.check("a VOCO that can't start with the runtime folder full says why", any("could not start" in s.lower() or "tray icons" in s.lower() for s in K.said(n0)), f"{K.said(n0)}")
    L.me(f"rm -f {RUN}/lab-fill {RUN}/lab-fill2; df -k {RUN} | tail -1; systemctl --user stop lab-voco-plain 2>/dev/null; pkill -x voco; true", quiet=False); time.sleep(2)
    K.start(); time.sleep(8)
    trial("after the runtime folder has room again", L.SHORT, must="whole")
    L.me("rm -f ~/.config/systemd/user/lab-voco-plain.service; systemctl --user daemon-reload")


def tmp(P):
    kind = L.sh("findmnt -no FSTYPE /tmp")[1].strip()
    if not kind: return L.note("/tmp full", "not tried: /tmp is part of the root filesystem here")
    L.me("dd if=/dev/zero of=/tmp/lab-fill bs=1M 2>/dev/null; dd if=/dev/zero of=/tmp/lab-fill2 bs=1k 2>/dev/null; df -k /tmp | tail -1", quiet=False, timeout=600)
    trial(f"dictating with /tmp ({kind}) full", L.LONGER, must="whole")
    K.restart()
    trial("a dictation after a start with /tmp full", L.SHORT, must="whole")
    L.me("rm -f /tmp/lab-fill /tmp/lab-fill2; df -k /tmp | tail -1", quiet=False)


PARTS = {"full": full, "slow": slow, "writes": writes, "copying": copying, "root": root, "runtime": runtime, "tmp": tmp}
def run(P):
    K.watch(); K.restart()
    if not open_terminal(): return
    trial("before anything", L.SHORT, must="whole")
    for name in P.get("parts", list(PARTS)):
        L.log("part", name, "begins")
        try: PARTS[name](P)
        except Exception as e:
            traceback.print_exc(); L.check(f"the part {name} ran to its end", False, repr(e)); L.q.shot(f"disk-{name}-exception")
        # Whatever a part left behind: full speed, room everywhere, VOCO running on the real folders.
        K.disk_speed(); L.me(f"systemctl --user stop lab-copy 2>/dev/null; rm -f {RUN}/lab-fill* /tmp/lab-fill* {CONF}/lab-fill* {STATE}/lab-fill* ~/lab-fill* ~/lab-copy; true", timeout=300)
        if L.sh(f"findmnt -n {CONF} || findmnt -n {STATE}")[1].strip():
            L.quit_voco(); time.sleep(1); back(CONF, "conf"); back(STATE, "state")
        if not L.voco_pid(): K.start(); time.sleep(8)
        if L.me("pgrep -f term-home.py")[0] != 0: close_terminal(); open_terminal()
    close_terminal()
