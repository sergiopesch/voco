"""Why did nothing typed arrive on Ubuntu 24.04 GNOME Wayland in the first run until VOCO was started again?
Looks at the session, the screen, the keyboard's own keys and VOCO's journal before and after one dictation,
then starts VOCO again and repeats."""
import time
import vmlib as L


def state(label):
    L.group(f"state {label}")
    L.sh("loginctl list-sessions; for s in $(loginctl list-sessions --no-legend | awk '{print $1}'); do loginctl show-session $s -p Id -p Name -p Active -p State -p Type -p Class -p VTNr -p Seat -p LockedHint -p IdleHint | tr '\\n' ' '; echo; done; echo active VT: $(cat /sys/class/tty/tty0/active); getfacl -p /dev/uinput 2>/dev/null | grep -v '^#' | tr '\\n' ' '; ls -l /dev/input/ | head -20", quiet=False)
    L.me("gnome-extensions list --enabled; gnome-extensions info voco-panel@sergiopesch.com | tail -6; voco --check-panel; echo check-panel=$?; voco --check-desktop-input; echo check-input=$?; ps -eo pid,lstart,args | grep -E '[v]oco|[s]tream_worker' | cut -c1-200", quiet=False)
    L.me("journalctl --user -b --no-pager -o short-precise | grep -iE 'voco' | grep -viE 'performance' | tail -120 | cut -c1-330", quiet=False, keep=40000)
    L.me("journalctl --user -b --no-pager -o short-precise _COMM=gnome-shell | tail -25 | cut -c1-300", quiet=False, keep=12000)
    L.q.shot(f"state-{label}"); L.end()


def one(label):
    if not L.open_terminal(): return
    before = L.terminal_text(); L.q.chord("a"); time.sleep(.6); typed = L.terminal_text()[len(before):]
    L.check(f"{label}: the person's own key reaches the terminal", typed == "a", repr(typed))
    got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check(f"{label}: a dictation arrives", L.good(ref, got), f"live={live} got={got!r}")
    L.log("VOCO's timing log for it:\n" + L.perf_events("paste|keyboard|clipboard|deliver|stream|session", 40))
    L.q.shot(f"after-dictation-{label}")
    # The person's own Shift+Insert: does the terminal take a paste from the clipboard at all?
    before = L.terminal_text(); L.q.chord("shift+insert"); time.sleep(.8); L.note(f"{label}: the person's own Shift+Insert gives", repr(L.terminal_text()[len(before):]))
    L.close_terminal()


def run(P):
    state("as VOCO came up at login"); one("VOCO from login"); one("VOCO from login, again")
    state("after two dictations")
    L.quit_voco(); time.sleep(2); L.start_voco(); L.ready(90); time.sleep(8)
    state("after VOCO was started again"); one("VOCO started again")
