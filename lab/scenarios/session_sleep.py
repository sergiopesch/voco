"""Sleep and wake, as a laptop lid does (`systemctl suspend`, then the machine's wake-up): in the middle of a
dictation, with the desktop locking for the sleep and without, and at rest, several times. A dictation must not go
on listening after the wake as if nothing had happened: the person closed the lid, and may open it hours later in
other company. No microphone stream may be left, the words said before the sleep must be in the app, on the
clipboard or in Review, and the shortcut must start the next dictation at the first press.
The machine's first sleep after a start is a real one; the later ones ended by themselves after a second in the
first round (Sway and Fedora), so each trial that matters starts the computer afresh and the kernel's own words
about every sleep are kept."""
import subprocess, time
import vmlib as L
from scenarios import session_lib as S
from scenarios import session_power as power


def status():
    try: return L.q.q("query-status")["status"]
    except Exception as e: return f"? {e}"


def kernel(since): return L.sh(f"journalctl -k -b --no-pager -o short-monotonic --since=@{int(since)} | grep -iE 'PM:|suspend|resume|wake|xhci|usb.*(error|reset|disconnect)|ACPI' | tail -30 | cut -c1-170", keep=6000)[1]


def sleep_and_wake(seconds=6):
    """Puts the computer to sleep and wakes it. Returns {"slept": how long the machine itself said it slept, or None when
    it never did, "woke": the wall-clock time after the wake}."""
    t0 = S.wall(); L.sh("systemd-run -q --collect --on-active=1 --timer-property=AccuracySec=100ms systemctl suspend", timeout=20)
    asleep = S.until(lambda: status() == "suspended", 25, .15); r = {"slept": None, "asked": t0}
    if asleep:
        time.sleep(seconds); L.q.q("system_wakeup"); S.until(lambda: status() == "running", 30, .2); r["slept"] = seconds
        for u in ("root", "tester"): subprocess.run(L.SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    L.up(180); r["woke"] = S.wall(); L.log(f"sleep: {r}; the kernel said:\n" + kernel(t0)); return r


def usb_again():
    """The machine's USB controller, taken off and put back: what was left of the last wake may be what ends the next sleep at once."""
    L.sh("d=$(ls /sys/bus/pci/drivers/xhci_hcd | grep : | head -1); [ -n \"$d\" ] && { echo $d > /sys/bus/pci/drivers/xhci_hcd/unbind; sleep 1; echo $d > /sys/bus/pci/drivers/xhci_hcd/bind; }; true"); time.sleep(3)


def lock_for_sleep(on):
    """Whether this desktop locks as it goes to sleep. Returns False where the lab knows no way to choose."""
    if L.DE == "gnome":
        L.me(f"gsettings set org.gnome.desktop.screensaver lock-enabled {'true' if on else 'false'}; gsettings set org.gnome.desktop.screensaver ubuntu-lock-on-suspend {'true' if on else 'false'} 2>/dev/null; true"); return True
    if L.DE == "kde":
        L.me(f"w=$(command -v kwriteconfig6 || command -v kwriteconfig5); $w --file kscreenlockerrc --group Daemon --key LockOnResume {'true' if on else 'false'}; dbus-send --session --dest=org.freedesktop.ScreenSaver /ScreenSaver org.kde.screensaver.configure"); time.sleep(1); return True
    return not on   # Sway runs no locker for a sleep unless the person set one up; Xfce, MATE and Cinnamon as they come


def mid_dictation(label, lock, seconds):
    """The first sleep after a start, five seconds into speech that goes on through the sleep and after the wake."""
    L.restart(); pid = L.ready(120); time.sleep(8); S.watch_start()
    if not lock_for_sleep(lock) or not L.open_terminal(): return L.note(f"{label}: tried", "not here")
    known = {e.get("id") for e in power.review()}; before = L.terminal_text(); live = S.start_dictation(); speech = S.Speech(S.TALK); time.sleep(5)
    held = (power.active() or {}).get("text", ""); mid = L.terminal_text()[len(before):]
    r = sleep_and_wake(seconds); on_wake = L.recording(); time.sleep(4); later = L.recording(); time.sleep(6); still = L.recording(); locked = S.is_locked()
    now = L.terminal_text()[len(before):]; w = S.watched(r["asked"]); tr = S.trace(r["asked"] - 1, "session_locked|dictation_trigger|dictation_interrupted|dictation_recording_stopped|paste:|remainder|notification", slept=bool(r["slept"])); speech.stop()
    slept_at = next((x["t"] for x in w if x["what"] == "PrepareForSleep" and x.get("value")), None); up_at = next((x["t"] for x in w if x["what"] == "PrepareForSleep" and not x.get("value")), None)
    mic = [(round(x["t"] - (up_at or r["asked"]), 2), x["value"]) for x in w if x["what"] == "mic"]; told = sorted({x["name"] for x in w if x["what"] == "notice"})
    L.log(f"{label}: watcher {S.show(w, r['asked'])}"); L.log(f"{label}: trace (what is older than the sleep reads as late as the sleep was long) {S.show(tr, r['asked'], 60)}"); L.q.shot(f"{label}-woke")
    facts = f"really slept={r['slept']} s; locked after the wake={locked}; microphone at the wake={on_wake}, 4 s later={later}, 10 s later={still}; its stream (s from the wake): {mic}; typed before the sleep {mid!r}, since then {now[len(mid):]!r}; the desktop was told {told}; VOCO's log: {L.voco_log(4)[-420:]!r}"
    L.check(f"{label}: the dictation ran and the computer slept", live and r["slept"] is not None if r["slept"] is not None else None, facts)
    L.check(f"{label}: nobody listens after the wake", not later and not still, facts)
    if locked: L.check(f"{label}: nothing typed behind the lock", len(now.split()) <= len(held.split()) + 3, f"before {held!r}, now {now!r}"); S.unlock(); time.sleep(1)
    if L.recording(): S.at_rest()
    time.sleep(1); entries = [e for e in power.review() if e.get("id") not in known]; clip = S.clipboard(); said = L.words(held); have = " ".join([now] + [e.get("text", "") for e in entries] + [clip])
    lost = [x for x in said if x not in L.words(have)]
    L.check(f"{label}: no word recognized before the sleep is lost", not lost, f"recognized {held!r}; now in the app {now!r}; new in Review {[e.get('text', '')[:120] for e in entries]}; clipboard {clip[:120]!r}; missing {lost}")
    streams = L.me("pactl list source-outputs short 2>/dev/null")[1]; L.check(f"{label}: no microphone stream is left", not streams.strip(), streams[:300])
    L.q.click(640, 420); time.sleep(.6); got, ref, live2 = L.dictate(L.terminal_text, L.SHORT); first = live2 and L.good(ref, got)
    if not first: L.q.shot(f"{label}-next"); S.at_rest(); L.q.click(640, 420); got2, ref, live2 = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{label}: the next dictation arrives at the first press, from the same VOCO", first and L.voco_pid() == pid, f"got={got!r} pid {pid} -> {L.voco_pid()}" + ("" if first else f"; second try live={live2} got={got2!r}; {L.voco_log(5)[-500:]!r}"))
    L.close_terminal()


def run(P):
    S.prepare()
    try: trials(P, P.get("seconds", 15))
    finally: lock_for_sleep(True)


def trials(P, seconds):
    for lock in P.get("locks", [True, False] if L.DE in ("gnome", "kde") else [False]):
        mid_dictation(f"asleep mid-dictation, {'the desktop locks for it' if lock else 'no lock' if L.DE in ('gnome', 'kde', 'sway') else 'as this desktop comes'}", lock, seconds)
    # At rest, one sleep after another, the shortcut pressed straight after each wake.
    if not L.open_terminal(): return
    pid = L.voco_pid(); n = P.get("times", 4); bad = []; slept = 0
    for i in range(n):
        usb_again(); r = sleep_and_wake(3); slept += r["slept"] is not None
        if S.is_locked(): S.unlock(); time.sleep(.5)
        L.q.click(640, 420); time.sleep(.4); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
        if not (live and L.good(ref, got)): bad.append((i, r["slept"], live, got)); L.q.shot(f"again-{i}"); S.at_rest()
    L.check(f"{n} more sleeps at rest: a dictation arrives straight after each wake", not bad and L.voco_pid() == pid, f"{slept} of {n} were real sleeps, the others ended by themselves; trouble: {bad}; pid {pid} -> {L.voco_pid()}")
    S.at_rest(); L.close_terminal()
