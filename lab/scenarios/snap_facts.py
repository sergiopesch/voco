"""The snap as it stands after setup: who may read the files under ~/snap/voco, what snapd connected, what GNOME
holds for it, what its command-line checks say, and every AppArmor and seccomp refusal logged so far."""
import re
import vmlib as L
from scenarios import snap_lib as S

HOME = "/home/tester"


def modes():
    """Each file and folder under ~/snap/voco with its mode; fails for anything of VOCO's settings or state others may read."""
    out = L.sh(f"stat -c '%a %U:%G %n' {HOME} {HOME}/snap {HOME}/snap/voco; find {HOME}/snap/voco/ -xdev \\( -type f -o -type d -o -type s \\) -printf '%m %u:%g %y %p\\n' | sort -k4 | head -400", keep=60000)[1]
    L.group("modes under ~/snap/voco"); print(out); L.end()
    rows = [l.split(" ", 3) for l in out.splitlines() if l.count(" ") >= 3 and l.split(" ", 3)[2] in ("f", "d", "s")]
    open_ = [f"{m} {p}" for m, _, _, p in rows if int(m, 8) & 0o077 and re.search(r"/\.config/voco(/|$)|/\.local/state/voco(/|$)", p)]
    other = [f"{m} {p}" for m, _, _, p in rows if int(m, 8) & 0o077 and f"{m} {p}" not in open_]
    foreign = [f"{o} {p}" for _, o, _, p in rows if o != "tester:tester"]
    top = {path: mode for mode, path in re.findall(r"(?m)^(\d+) \S+ (/\S+)$", out)}
    L.check("~/snap is closed to other accounts", int(top.get(f"{HOME}/snap", "777"), 8) & 0o077 == 0, str(top))
    L.check("VOCO's settings, token, journal and logs are owner-only", not open_, "; ".join(open_)[:1200])
    L.note("other files under ~/snap/voco that the group or others may read (behind ~/snap's own mode)", f"{len(other)}: " + "; ".join(other)[:1200])
    L.check("every file under ~/snap/voco is the person's own", not foreign, "; ".join(foreign)[:600])
    L.sh("ls -la /run/user/1000/snap.voco/ /run/user/1000/snap.voco/* 2>&1 | head -40", quiet=False)


def run(P):
    L.sh("snap version; snap list voco; snap info voco | sed -n '/^channels/,$p' | head -12; snap connections voco; snap changes | tail -6; snap get system refresh 2>&1 | head -5", quiet=False)
    L.me("voco --version; voco --check-desktop-input; echo check-desktop-input=$?; voco --check-panel; echo check-panel=$?", quiet=False)
    L.me(f"ls -la {L.CONFIG_DIR} {L.STATE_DIR} ~/snap/voco/current/.config/autostart 2>&1; cat ~/snap/voco/current/.config/autostart/*.desktop; cat {L.CONFIG_DIR}/config.json", quiet=False)
    L.note("GNOME's custom shortcuts", S.shortcuts())
    L.note("processes in the snap's cgroups", S.scope())
    L.note("GNOME typing sessions at rest", S.typing_sessions())
    L.check("no typing session and no microphone while idle", S.typing_sessions() <= 0 and not L.recording(), f"sessions={S.typing_sessions()}")
    L.me("for t in remote-desktop screencast; do echo \"$t: $(gdbus call --session --dest org.freedesktop.impl.portal.PermissionStore --object-path /org/freedesktop/impl/portal/PermissionStore --method org.freedesktop.impl.portal.PermissionStore.List $t 2>&1)\"; done; ls -la ~/.local/share/flatpak/db/ 2>&1", quiet=False)
    modes()
    d = S.denials("refusals after setup and one restart")
    L.note("AppArmor and seccomp refusals after setup and one restart", f"{sum(d.values())} lines of {len(d)} kinds")
