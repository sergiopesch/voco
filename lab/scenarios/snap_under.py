"""Why a dictation goes silent when snapd puts an update in under it. Rounds 2 and 3, 3 of 3: about five seconds after
the refresh begins, as snapd switches VOCO's AppArmor profile, no paste arrives any more, VOCO listens on without a
word, and at Stop the rest is in no place. Nothing says which call fails: VOCO neither logs nor shows a refused paste.
Here it is asked three ways. VOCO's own logs are kept where the old process may still write (~/snap/voco/common), so
they go on after the switch, and with them its checkpoint for Review, which shows whether keeping that there would
save the words. AppArmor reports even what it refuses silently. And from outside, in VOCO's own mount namespace and
under its profile, the same small steps a paste takes: find xclip, start it, copy, read the typing permission, ask
logind. One dictation more runs under strace, for the exact call. Findings are notes; the one check is the words."""
import re, shlex, time
import vmlib as L
from scenarios import snap_lib as S, snap_refresh

LOGS = "/home/tester/snap/voco/common/lab-state"
AUDIT = "/sys/module/apparmor/parameters/audit"

# Runs as root in the computer: a few steps in the mount namespace of the running VOCO, as its person, with its
# environment, once under its AppArmor profile and once without.
INSIDE = r'''
import os, subprocess, sys
pid = sys.argv[1]
env = dict(x.split("=", 1) for x in open(f"/proc/{pid}/environ").read().split("\0") if "=" in x)
steps = r"""
echo "label: $(cat /proc/self/attr/current 2>/dev/null)"; echo "SNAP=$SNAP HOME=$HOME DISPLAY=$DISPLAY XAUTHORITY=$XAUTHORITY"
x=$(command -v xclip) && echo "xclip is $x" || echo "NO XCLIP ON PATH: $PATH"
ls -laL "$SNAP/usr/bin/xclip" "$SNAP/usr/lib/voco/snap/run-helper" 2>&1
ls -la /snap/voco/ 2>&1 | tail -6
xclip -version 2>&1 | head -2; echo "xclip -version: $?"
echo lab | timeout 4 xclip -selection secondary -in 2>&1; echo "a copy: $?"
timeout 4 xclip -selection secondary -out 2>&1; echo "reading it back: $?"
[ -s "$HOME/.config/voco/remote-desktop-token" ] && echo "the typing permission can be read" || echo "THE TYPING PERMISSION CAN'T BE READ"
touch "$HOME/.lab-write" 2>&1 && echo "its own folder can be written"
touch "$SNAP_USER_COMMON/.lab-write" 2>&1 && echo "the common folder can be written"
"""
for label in (True, False):
    script = ('echo "exec snap.voco.voco" > /proc/self/attr/apparmor/exec 2>/dev/null || echo "exec snap.voco.voco" > /proc/self/attr/exec; ' if label else "") + 'exec /bin/sh -c "$LAB_STEPS"'
    print("under VOCO's profile:" if label else "without a profile:", flush=True)
    subprocess.run(["nsenter", "-t", pid, "-m", "-S", "1000", "-G", "1000", "--", "/bin/sh", "-c", script], env={**env, "LAB_STEPS": steps}, timeout=60)
'''

# Every half second: VOCO's profile, whether xclip stands on its path as it sees it, its helpers, its microphone.
SAMPLES = """pid=$1; snap=$2; end=$(( $(date +%s) + 24 )); last=
while [ $(date +%s) -lt $end ] && [ -d /proc/$pid ]; do
  now="current=$(readlink /proc/$pid/root/snap/voco/current 2>&1) xclip=$([ -x /proc/$pid/root$snap/usr/bin/xclip ] && echo there || echo GONE) helper=$([ -e /proc/$pid/root$snap/usr/lib/voco/snap/run-helper ] && echo there || echo GONE) mounts=$(wc -l < /proc/$pid/mountinfo) helpers=$(pgrep -cx xclip) profile=$(md5sum < /var/lib/snapd/apparmor/profiles/snap.voco.voco | cut -c1-6)"
  [ "$now" != "$last" ] && echo "$(date +%s.%N | cut -c1-14) $now"; last=$now; sleep .4
done"""


def inside(label, pid):
    L.sh("cat > /root/lab-inside.py", stdin=INSIDE); L.group(f"the steps of a paste, {label}"); print(L.sh(f"python3 /root/lab-inside.py {pid} 2>&1", timeout=150, keep=12000)[1]); L.end()


def mounts(pid): return set(L.sh(f"awk '{{print $4, $5}}' /proc/{pid}/mountinfo", keep=200000)[1].splitlines())


def logged(pattern, since):
    """VOCO's shortcut trace and performance log after the switch, from the common folder: event names and numbers, no words."""
    out = L.sh(f"cat $(find {LOGS} -name hotkey-trace.jsonl -o -name performance.jsonl) 2>/dev/null | grep -E {shlex.quote(pattern)} | grep -vE 'resource_sample|audio_level' | tail -90 | cut -c1-330", keep=60000)[1]
    L.group(f"what VOCO logged itself, {since}"); print(out); L.end(); return out


def under(i, trace):
    """One dictation with a refresh 4 s into it, VOCO's own logs in the common folder."""
    L.quit_voco(); time.sleep(1); L.me(f"rm -rf {LOGS}; mkdir -m 700 {LOGS}")
    S.start(f"-E VOCO_PERFORMANCE_LOG=1 -E VOCO_HOTKEY_TRACE=1 -E XDG_STATE_HOME={LOGS}"); pid = L.voco_pid(); snap = L.sh("readlink -f /snap/voco/current")[1].strip(); L.q.click(640, 420); time.sleep(.5)
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); S.rest()
    if not (live and L.good(ref, got)): return L.note("the log in the common folder", f"VOCO didn't dictate with it: {live} {got!r} {L.voco_log(8)}")
    L.log("its logs are in", L.sh(f"find {LOGS} -type f | head")[1].split()); was = mounts(pid)
    if i == 0: inside("before the refresh", pid)
    if trace: L.sh(f"systemd-run -q --unit=lab-strace strace -f -Z -tt -s 120 -e trace=%file,%process,connect,sendmsg,sendto,write,ioctl -p {pid} -o /root/under.strace"); time.sleep(3)
    L.sh("cat > /root/lab-samples.sh", stdin=SAMPLES); L.sh(f"systemctl reset-failed lab-samples 2>/dev/null; systemd-run -q --collect --unit=lab-samples sh -c 'sh /root/lab-samples.sh {pid} {snap} > /root/lab-samples.log 2>&1'")
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(4)
    began = S.clock(); rc, out = L.sh(f"snap install --dangerous --ignore-running {S.FILE} 2>&1 | tail -2; exit ${{PIPESTATUS[0]}}", timeout=900); done = S.clock(); speech.wait(); time.sleep(.6); still = L.recording(); mid = S.notes(t)
    if i == 0: inside("after the refresh, the dictation still open", pid)
    if still: L.toggle()
    typed = L.settle(L.terminal_text, before)[len(before):]; time.sleep(1.5); rest = S.paste_clipboard(); n = S.notes(t); now = mounts(pid)
    kept = L.me(f"cat {LOGS}/voco/crash-recovery/recovered.json 2>/dev/null", keep=60000)[1]
    L.log(f"refresh rc={rc} {out.strip()} from {began - t:.1f} to {done - t:.1f} s after the press; dictating={live}, microphone open until Stop={still}")
    L.log("its permissions after the refresh, before the lab connects them again:\n" + L.sh("snap connections voco | grep -E 'audio-record|login-session-observe'")[1]); L.sh(S.CONNECT + "; true")
    L.log(f"typed={typed!r} clipboard={rest!r}"); L.log("said before Stop:", mid, "after it:", n[len(mid):]); L.log("Review in the common folder:", kept[-900:] or "empty")
    L.group("VOCO's view of the computer, every change, by the computer's clock"); print(f"press {t:.1f}, refresh {began:.1f} to {done:.1f}\n" + L.sh("cat /root/lab-samples.log", keep=20000)[1]); L.end()
    L.group("what the refresh changed in VOCO's mounts"); print("gone:\n  " + "\n  ".join(sorted(was - now)[:40]) + "\nnew:\n  " + "\n  ".join(sorted(now - was)[:40])); L.end()
    log = logged("paste|deliver|stream|journal|recording_stopped|interrupted|capture", "the whole dictation")
    if trace:
        L.sh("systemctl stop lab-strace; sleep 1")
        L.group("calls of VOCO's that failed since the refresh, each kind with its count"); print(L.sh(f"awk -v t=$(date -d @{int(began)} +%H:%M:%S) '$2 >= t' /root/under.strace | grep -vE 'ENOENT|EAGAIN|ECHILD|resource_sample' | sed -E 's/^[0-9]+ +[0-9:.]+ //; s/0x[0-9a-f]+/P/g; s/[0-9]{{3,}}/N/g' | sort | uniq -c | sort -rn | head -50 | cut -c1-330", keep=30000)[1]); L.end()
        L.group("the same, missing files only"); print(L.sh(f"awk -v t=$(date -d @{int(began)} +%H:%M:%S) '$2 >= t' /root/under.strace | grep ENOENT | grep -E 'xclip|snap/|/bin/|voco' | sed -E 's/^[0-9]+ +[0-9:.]+ //; s/0x[0-9a-f]+/P/g; s/[0-9]{{3,}}/N/g' | sort | uniq -c | sort -rn | head -40 | cut -c1-300", keep=30000)[1]); L.end()
    S.denials(f"refused while dictating over the refresh, {i + 1}", int(began) - 1); L.log("VOCO's log:\n" + L.voco_log(14))
    e, k, whole = snap_refresh.best(len(L.words(L.reference(L.LONGER))), typed, typed + rest, typed + " " + rest, *re.findall(r'"text":\s*"((?:[^"\\]|\\.)*)"', kept))
    failed = len(re.findall("delivery_failed|paste_deferred", log)); asked = log.count("dictation_desktop_paste_requested"); sent = log.count("dictation_desktop_paste_dispatched")
    L.note(f"a refresh under a dictation{', under strace' if trace else ''}, VOCO's logs in the common folder", f"pastes asked for {asked}, sent {sent}, refused {failed}; {k} words kept, wer={e:.2f}, whole={whole}; told {n}")
    L.quit_voco(); time.sleep(1.5); L.me("pkill -9 -x voco; true"); S.start("-E VOCO_PERFORMANCE_LOG=1"); L.q.click(640, 420); time.sleep(.5)


def run(P):
    if not (L.SNAP and L.sh(f"test -s {S.FILE}")[0] == 0): return L.note("snap_under", "for this branch's snap")
    S.notes_start(); old = L.sh(f"cat {AUDIT}")[1].strip() or "normal"; limit = L.sh("sysctl -n kernel.printk_ratelimit")[1].strip() or "5"
    L.sh(f"echo noquiet > {AUDIT}; sysctl -w kernel.printk_ratelimit=0; cat {AUDIT}", quiet=False)
    if not L.open_terminal(): return
    try:
        for i in range(int(P.get("times", 2))): under(i, i == int(P.get("times", 2)) - 1)
    finally: L.sh(f"echo {old} > {AUDIT}; sysctl -w kernel.printk_ratelimit={limit}; systemctl stop lab-strace lab-samples 2>/dev/null; snap connections voco", quiet=False)
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); S.rest(); L.check("after all this the snap dictates", live and L.good(ref, got), f"live={live} got={got!r}"); L.close_terminal()
