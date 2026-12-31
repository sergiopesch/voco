"""The snap and the Debian package installed together, which docs/install.md warns against ("Install only one of
them: both claim the same name on the session bus"). People still do it, so the failure must be graceful: no crash,
one press never starts two dictations whose words arrive twice, no microphone left open, and whichever VOCO can't
work says so. First both running side by side, then as after a sign-in with the package's GNOME panel enabled, which
is how the guided installer leaves a package. Afterwards the package is removed again."""
import json, time
import vmlib as L
from scenarios import snap_lib as S

NAME = "com.sergiopesch.voco.Panel"
BUS = "gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus."


def who():
    """Each VOCO that runs, and which one owns VOCO's name on the session bus."""
    procs = L.me("for p in $(pgrep -x voco); do echo \"$p $(readlink /proc/$p/exe 2>/dev/null || echo snap)\"; done")[1]
    owner = L.me(f"{BUS}GetConnectionUnixProcessID {NAME} 2>&1")[1]
    return f"processes: {procs.replace(chr(10), '; ')} | owner of {NAME}: {owner}"


def one_press(label):
    if not L.open_terminal(): return
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(2); streams = L.streams(); live = L.recording()
    L.say(L.SHORT); time.sleep(.7); L.toggle(); got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(2); open_ = L.recording(); ref = L.reference(L.SHORT)
    twice = L.wer(ref + " " + ref, got) < L.wer(ref, got)
    L.note(f"{label}: one press, speech, one press", f"microphone streams while dictating={streams} typed={got!r} microphone open afterwards={open_} | {who()} | notifications={S.notes(t)}")
    L.check(f"{label}: one press starts one dictation, and its words arrive once", live and streams == "1" and L.good(ref, got) and not twice, f"streams={streams} got={got!r}")
    L.check(f"{label}: no microphone stays open", not open_, L.me("pactl list source-outputs | grep -E 'application.name|application.process.binary'")[1])
    if open_:
        for _ in range(2): L.toggle(); time.sleep(3)
        if L.recording(): L.me("pkill -x voco"); time.sleep(3)
    L.close_terminal()


def run(P):
    if L.FAMILY != "ubuntu": return L.note("snap_both", "needs APT and snapd")
    S.notes_start(); since = L.now()
    rc, out = L.sh(f"wget -q -O /root/voco.deb {L.released_url()} && ls -l /root/voco.deb", timeout=900, quiet=False)
    rc, out = L.pm_install("/root/voco.deb")
    if not L.check("the released Debian package installs beside the snap", rc == 0, out[-500:]): return
    L.me("command -v voco; /usr/bin/voco --version; /snap/bin/voco --version; /usr/bin/voco --check-desktop-input; echo package-check=$?; /snap/bin/voco --check-desktop-input; echo snap-check=$?", quiet=False)
    L.me("mkdir -p ~/.config/voco && chmod 700 ~/.config/voco && cat > ~/.config/voco/config.json && chmod 600 ~/.config/voco/config.json", stdin=json.dumps(L.SEED))

    # 1. The snap's VOCO runs; the package's is started as well.
    t = S.clock(); L.me("systemd-run --user --collect -q --unit=lab-voco-deb -E VOCO_PERFORMANCE_LOG=1 -- /usr/bin/voco"); time.sleep(28)
    n = L.me("pgrep -x voco | wc -l")[1].strip()
    L.note("the package's VOCO started while the snap's runs", f"{who()} | notifications={S.notes(t)} | the package's VOCO said: {L.me('journalctl --user -u lab-voco-deb --no-pager -o cat | tail -12 | cut -c1-300')[1]}")
    L.check("both VOCOs run without a crash", n == "2" and not L.crashes(since), f"{n} processes; {L.crashes(since)}")
    one_press("side by side, the snap started first")

    # 2. The other order.
    L.me("pkill -x voco"); time.sleep(4); t = S.clock()
    L.me("systemctl --user reset-failed lab-voco-deb 2>/dev/null; systemd-run --user --collect -q --unit=lab-voco-deb -E VOCO_PERFORMANCE_LOG=1 -- /usr/bin/voco"); time.sleep(12)
    L.start_voco(); time.sleep(25)
    L.note("the snap's VOCO started while the package's runs", f"{who()} | notifications={S.notes(t)} | the snap's VOCO said: {L.me('journalctl --user -u lab-voco --no-pager -o cat | tail -12 | cut -c1-300')[1]}")
    one_press("side by side, the package started first")

    # 3. As the guided installer leaves a package: its GNOME panel enabled, then a sign-in that starts both.
    if P.get("panel", True):
        L.me("/usr/bin/voco --setup-panel; echo setup-panel=$?; ls -la ~/.config/autostart/ ~/snap/voco/current/.config/autostart/ 2>&1", quiet=False)
        L.me("pkill -x voco"); time.sleep(3); L.restart(); time.sleep(25); S.notes_start(); time.sleep(20)
        L.me("gnome-extensions list --enabled | grep -i voco; /usr/bin/voco --check-panel; echo package-panel=$?; /snap/bin/voco --check-panel; echo snap-panel=$?", quiet=False)
        L.note("after a sign-in with both installed and the package's panel enabled", who()); L.q.shot("both-after-login"); S.crop("both-bar")
        one_press("after a sign-in with the package's panel")
        L.me("gnome-extensions disable voco-panel@sergiopesch.com; true")
    # The same window as a screen reader finds it: the package's, to compare with the snap's (snap_quiet).
    L.me("pkill -x voco"); time.sleep(3); L.launch("/usr/share/applications/VOCO.desktop"); time.sleep(12); L.q.shot("package-window")
    L.note("the package's window through AT-SPI", f"{L.names()[:500]!r} | on the screen: {L.screen_words()[:200]}")
    # Back to the snap alone.
    L.me("pkill -x voco"); time.sleep(3)
    L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get remove -y voco 2>&1 | tail -3; rm -rf /home/tester/.config/voco /home/tester/.local/state/voco /home/tester/.config/autostart/voco-login.desktop /home/tester/.local/share/gnome-shell/extensions/voco-panel*", timeout=300, quiet=False)
    L.me("pkill -9 -x voco; true"); time.sleep(1); L.start_voco(); L.ready(90); time.sleep(8)
    L.check("nothing crashed with both installed", not L.crashes(since), "\n".join(L.crashes(since))[-600:])
