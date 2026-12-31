"""What a screen reader finds in the snap's window, and why it finds nothing. Round 2: only "frame: VOCO", where the
package's window on the same computer lists every control, and AppArmor refused WebKit's web process a name on the
accessibility bus. The experiment: the same look at the same window as snapd confines it, then with that one bus
allowed in the profile snapd wrote for this computer, then with the profile only complaining. Whichever brings the
controls back names the cause; if none does, it isn't the confinement. The profile is put back afterwards."""
import re, time
import vmlib as L
from scenarios import snap_lib as S

PROFILE = "/var/lib/snapd/apparmor/profiles/snap.voco.voco"
WANT = ("hide to tray", "help", "settings")
IN = "/snap/snapd/current/usr/lib/snapd"
LOAD = f"""f={PROFILE}; for abi in 4.0 3.0; do p={IN}; [ -x $p/apparmor_parser ] && $p/apparmor_parser --config-file $p/apparmor/parser.conf --base $p/apparmor.d --policy-features $p/apparmor.d/abi/$abi -r -T $f && echo loaded with snapd\\'s parser, abi $abi && exit 0; done
apparmor_parser -r -T $f && echo loaded with the system\\'s parser"""


def look(label):
    """VOCO started again with this profile, its window opened: (its words are on the screen, controls a screen reader finds, refusals on the accessibility bus)."""
    L.quit_voco(); time.sleep(2); t = S.clock(); S.click_launcher(); L.ready(60); time.sleep(8); w = S.eyes()
    shown = S.near(w, "Hide to tray") or S.near(w, "System default")
    if not shown: S.click_launcher(); time.sleep(6); w = S.eyes(); shown = S.near(w, "Hide to tray") or S.near(w, "System default")
    names = L.names(); L.q.shot(f"reader-{label}"); found = [x for x in WANT if x in names.lower()]
    log = L.sh(f"journalctl --no-pager -o short-monotonic --since=@{int(t)} | grep -E 'bus=\"accessibility\"|apparmor=\"ALLOWED\".*snap.voco'", keep=60000)[1]
    for kind in sorted({re.sub(r'pid=\d+|\d+\.\d+|:1\.\d+|\[ *\d+[.\d]*\]|\b\d{3,}\b', '#', l)[:420] for l in log.splitlines()})[:14]: L.log("   ", kind)
    L.log(f"{label}: window shown={shown}, a screen reader finds {len(names.splitlines())} lines, of the controls {found}\n{names[:900]}"); L.q.chord("esc"); time.sleep(1)
    return shown, found, len(log.splitlines())


def change(edit):
    """Writes the profile changed by edit(text) and loads it. Returns whether the computer took it."""
    text = L.sh(f"cat {PROFILE}.lab", keep=10**7)[1]; new = edit(text)
    if new == text: L.log("the profile has no place for this change:", text[:300]); return False
    L.sh(f"cat > {PROFILE}", stdin=new + "\n"); rc, out = L.sh(LOAD, timeout=120, quiet=False); return "loaded" in out


def run(P):
    if not L.SNAP: return L.note("snap_reader", "for the snap")
    shown, found, refused = look("as-installed")
    L.check("a screen reader finds the controls of VOCO's window in the snap", shown and len(found) == len(WANT), f"window shown={shown}, found {found} of {WANT}, {refused} refusals on the accessibility bus")
    if len(found) == len(WANT) or L.sh(f"test -s {PROFILE} && cp {PROFILE} {PROFILE}.lab")[0] != 0: return
    try:
        rule = "\n  # lab: is this what keeps screen readers out?\n  dbus bus=accessibility,\n"
        for label, edit in (("with-the-accessibility-bus-allowed", lambda s: re.sub(r"\}\s*$", rule + "}", s)), ("with-the-profile-only-complaining", lambda s: re.sub(r"(profile \"?snap\.voco\.voco\"? flags=\()", r"\1complain,", s, count=1))):
            if not change(edit): L.note(f"the experiment {label}", "the computer didn't take the changed profile"); continue
            shown, found, refused = look(label); L.note(f"what a screen reader finds {label}", f"window shown={shown}, found {found} of {WANT}, {refused} lines about it in the log")
            if len(found) == len(WANT): break
    finally:
        L.sh(f"cp {PROFILE}.lab {PROFILE}; rm {PROFILE}.lab"); L.sh(LOAD, timeout=120, quiet=False)
        L.quit_voco(); time.sleep(1); L.start_voco(); L.ready(90); time.sleep(6)
