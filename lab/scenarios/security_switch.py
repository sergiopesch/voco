"""/dev/uinput belongs to the person at the screen and to nobody else, measured as the screen changes hands. A second
account logs in on a text console while the person's desktop stays; the console is brought to the front in the middle
of a dictation; the person comes back; the second account logs out; and last the person logs out. At each step: who
the device's access list names, whether the second account can open it, whether VOCO records, and what
`voco --toggle` does while the person isn't in front."""
import time
import vmlib as L
from scenarios import security_base as B

AFTER = False   # the person is logged out at the end; the computer is restarted and asked the same questions here
OPEN = "import os, sys\ntry:\n os.close(os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)); print('OPENED')\nexcept OSError as e: print('refused:', e.strerror)\n"


def mallory_opens():
    return L.sh("runuser -u mallory -- python3 -", stdin=OPEN)[1].strip()


def state(label):
    users, groups, other, raw = B.uinput()
    sessions = L.sh("loginctl list-sessions --no-legend --no-pager | awk '{print $1, $3, $4, $5, $6, $7}' | tr '\\n' ';'")[1]
    front = L.sh("cat /sys/class/tty/tty0/active")[1].strip()
    L.log(f"{label}: in front {front}; /dev/uinput names {users} (groups {groups}, other {other}); sessions: {sessions}")
    return users, groups, other, front


def run(P):
    B.watch(); B.mark("switch begins"); L.ready(90)
    L.sh("id mallory >/dev/null 2>&1 || useradd -m -s /bin/bash mallory")
    sid = L.session_id(); vt = L.sh(f"loginctl show-session {sid} -p VTNr --value")[1].strip() or "2"
    users, groups, other, front = state("at the start")
    L.check("at the start /dev/uinput names the person alone", users == ["tester"] and not groups and other == "---", f"{users} {groups} {other}")
    L.check("another account can't open /dev/uinput", mallory_opens().startswith("refused"), mallory_opens())

    # mallory logs in on the third console, as at a text login. The desktop stays in front.
    L.sh("systemctl reset-failed labsec-login 2>/dev/null; systemd-run -q --collect --unit=labsec-login -p PAMName=login -p User=mallory -p TTYPath=/dev/tty3 -p StandardInput=tty-force -p StandardOutput=tty -p UtmpIdentifier=tty3 -p UtmpMode=user -- sleep 900", quiet=False)
    there = L.wait("mallory's login", lambda: "mallory" in L.sh("loginctl list-sessions --no-legend --no-pager | grep seat0")[1], 15)
    if not there:
        L.note("a second account's login on the console", "no login session could be made here, so the rest wasn't tried: " + L.sh("loginctl list-sessions --no-pager; systemctl status labsec-login --no-pager 2>&1 | tail -5")[1][-500:])
        return L.sh("systemctl stop labsec-login 2>/dev/null")
    users, groups, other, front = state("mallory logged in behind")
    L.check("a second account logged in behind the desktop gets no access to /dev/uinput", users == ["tester"] and mallory_opens().startswith("refused"), f"{users}; mallory: {mallory_opens()}")

    # Her console comes to the front in the middle of a dictation.
    opened = L.open_terminal(); before = L.terminal_text() if opened else ""
    L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(4)
    B.mark("switch: the console comes to the front"); L.sh("chvt 3"); closed = B.closes(6, .25); speech.wait(); time.sleep(1)
    users, groups, other, front = state("mallory in front")
    L.q.shot("switch-console")
    L.check("the switch away stops the dictation and closes the microphone", live and closed is not None, f"recording before: {live}; closed after {closed} s")
    L.check("with mallory in front /dev/uinput is hers and no longer the person's", users == ["mallory"], f"{users}; mallory: {mallory_opens()}")
    rc, said = L.cli_toggle(); time.sleep(2.5); behind = L.recording()
    L.check("voco --toggle starts nothing while the person isn't in front", not behind, f"recording: {behind}; it said: {said[-200:]}")
    if behind: L.cli_toggle(); time.sleep(2)
    if B.has_browser_host():
        got = B.browser(6, ["174-168635-0000"])
        L.check("the browser route records nothing while the person isn't in front", not got.get("mic_open") and not got.get("text"), f"microphone open in {got.get('mic_open')} of {got.get('looks')} looks; text={got.get('text')!r}")
    L.note("VOCO's own keyboard while someone else is in front", L.sh("grep -iB1 -A4 'voco' /proc/bus/input/devices | head -12")[1] or "no VOCO input device exists")

    B.mark("switch: the person comes back"); L.sh(f"chvt {vt}"); time.sleep(3)
    users, groups, other, front = state("the person back in front")
    L.check("back in front, /dev/uinput is the person's alone again", users == ["tester"] and mallory_opens().startswith("refused"), f"{users}; mallory: {mallory_opens()}")
    time.sleep(2); after = L.terminal_text() if opened else ""
    L.check("nothing was typed while the person was away or on their return", after == before or not opened, repr(after[len(before):][:200]))
    L.check("no recording starts by itself on the return", not L.recording(), "")
    if opened:
        L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
        L.check("dictation works again once the person is back", live and L.good(ref, got), f"live={live} got={got!r}")
        L.close_terminal()
    L.sh("systemctl stop labsec-login 2>/dev/null; loginctl terminate-user mallory 2>/dev/null; true"); time.sleep(2)
    users, groups, other, front = state("mallory logged out")
    L.check("after the second account logs out, nothing of hers is left on /dev/uinput", users == ["tester"], str(users))

    if not P.get("logout", True): return B.mark("switch ends")
    # The person logs out. Their SSH login (the lab's own) stays, as a person's own remote login could.
    B.mark("switch: the person logs out"); pid = L.voco_pid()
    out = L.me("gnome-session-quit --logout --no-prompt 2>&1 || true", 20)[1] if L.DE == "gnome" else ""
    if L.DE != "gnome" or L.wait("the session to end", lambda: sid not in L.sh("loginctl list-sessions --no-legend --no-pager | awk '{print $1}'")[1].split(), 25) is None:
        L.sh(f"loginctl terminate-session {sid}"); time.sleep(5)
    time.sleep(6); users, groups, other, front = state("the person logged out")
    left = L.sh("pgrep -u tester -a -x voco; pgrep -u tester -af 'stream_worker|WebKit' | cut -c1-120")[1]
    streams = L.me("pactl list source-outputs 2>/dev/null | grep -ciE 'voco|webkit'")[1].strip()
    L.check("after the person logs out, /dev/uinput no longer names them", "tester" not in users, f"{users} {groups} {other}; {out[-120:]}")
    L.check("after the person logs out, no VOCO process of theirs stays behind, though a remote login of theirs remains", not left.strip(), f"VOCO was {pid}; left: {left[:400]}")
    L.note("recording streams of VOCO's after the logout", streams)
    if left.strip():
        rc, said = L.me("voco --toggle 2>&1; echo rc=$?", 20); time.sleep(2.5)
        L.check("a VOCO left behind by a logout starts no recording on voco --toggle", not L.recording(), f"{said[-200:]}")
    L.restart(); ok = L.ready(120); time.sleep(8)
    L.check("after a restart VOCO starts at login again", bool(ok), L.voco_log(6)[-300:])
    B.watch(); users, groups, other, front = state("after the restart")
    L.check("after the restart /dev/uinput names the person alone", users == ["tester"] and not groups and other == "---", f"{users} {groups} {other}")
    L.canary("switch"); B.mark("switch ends")
