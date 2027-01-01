"""Helpers of the toggle scenarios (shortcut storms and the dictation lifecycle): the person's shortcut pressed fast,
VOCO's own trace of every press read back, and the questions asked after every storm. Not a scenario of its own."""
import collections, json, re, time
import vmlib as L

AFTER = False
TRACE = f"{L.STATE_DIR}/hotkey-trace.jsonl"
GAP = .013   # between two key events: QEMU's USB keyboard hands the guest one event a poll, about 8 to 10 ms
MOD, KEY = ("meta_l", "x") if L.OWN_KEY else (None, "f8")


def run(P): L.note("toggle_lib", "helpers only")


# ── VOCO with its shortcut trace on ─────────────────────────────────────
def tracing():
    out = L.me("p=$(pgrep -x voco | head -1); [ -n \"$p\" ] && tr '\\0' '\\n' < /proc/$p/environ | grep -c '^VOCO_HOTKEY_TRACE=1$'")[1]
    return out.strip().endswith("1")


def restart_voco(wait=6):
    """Ends VOCO and starts it as this desktop does at login. Returns its process id once the speech worker runs."""
    L.quit_voco(); time.sleep(1); L.start_voco(); pid = L.ready(90); time.sleep(wait); return pid


def start_loose():
    """Starts VOCO as a launcher does, with nothing around it that would end its helpers for it when it dies
    (L.start_voco's unit ends every process VOCO leaves behind, which would hide one that outlives it)."""
    exe = "/home/tester/start-voco" if L.DE in ("sway", "hyprland") else "snap run voco" if L.SNAP else "voco"
    return L.me(f"systemd-run --user --collect -q -p KillMode=process -E VOCO_PERFORMANCE_LOG=1 -E VOCO_HOTKEY_TRACE=1 -- {exe}")


RULE = "/etc/udev/rules.d/99-lab-keyboard.rules"
def steady_keyboard(steady=True):
    """QEMU's USB keyboard is on systemd's list of devices that may sleep after two idle seconds. The key that wakes it would
    arrive late, and two presses after a rest look closer together than the lab sent them: toggle_keys.py asks whether that is
    so. Until then the lab keeps the keyboard awake, over restarts too; steady=False gives the sleep back."""
    rule = 'SUBSYSTEM=="usb", ATTR{idVendor}=="0627", TEST=="power/control", ATTR{power/control}="on"'
    L.sh((f"cat > {RULE}" if steady else f"rm -f {RULE}; cat > /dev/null") + "; udevadm control --reload 2>/dev/null; for d in /sys/bus/usb/devices/*; do "
         f"[ \"$(cat $d/idVendor 2>/dev/null)\" = 0627 ] && echo {'on' if steady else 'auto'} > $d/power/control; done; true", stdin=rule + "\n")


def built(path, needle=None):
    """Whether the source this computer's package was built from has a file, or some words in it: a check of a fix waits for the fix."""
    f = L.REPO / path
    return f.exists() and (needle is None or needle in f.read_text(errors="replace"))


def trace_on():
    """VOCO_HOTKEY_TRACE=1 makes VOCO write every shortcut event, with no words, to hotkey-trace.jsonl: the storms count from it."""
    steady_keyboard()
    # Ubuntu 26.04 opens its welcome window at every sign-in, and it takes the keyboard.
    L.sh("find /usr -xdev -type f -name gnome-initial-setup -exec chmod a-x {} + 2>/dev/null; true")
    if tracing(): return True
    L.me("systemctl --user set-environment VOCO_HOTKEY_TRACE=1; mkdir -p ~/.config/environment.d; "
         "printf 'VOCO_PERFORMANCE_LOG=1\\nVOCO_HOTKEY_TRACE=1\\n' > ~/.config/environment.d/voco-lab.conf; "
         "grep -q VOCO_HOTKEY_TRACE ~/start-voco 2>/dev/null || sed -i 's/VOCO_PERFORMANCE_LOG=1/VOCO_HOTKEY_TRACE=1 VOCO_PERFORMANCE_LOG=1/' ~/start-voco 2>/dev/null; "
         # A session a display manager starts outside systemd (Xfce, MATE, Cinnamon) reads these instead, at the next sign-in.
         "for f in ~/.profile ~/.xprofile ~/.xsessionrc; do grep -qs VOCO_HOTKEY_TRACE $f || echo 'export VOCO_HOTKEY_TRACE=1 VOCO_PERFORMANCE_LOG=1' >> $f; done; true")
    restart_voco(); ok = tracing()
    L.check("VOCO runs with its shortcut trace on", ok, L.me(f"ls -la {L.STATE_DIR} 2>&1 | tail -6")[1])
    return ok


def mark():
    out = L.me(f"stat -c %s {TRACE} 2>/dev/null || echo 0")[1].strip().splitlines()
    try: return int(out[-1])
    except (ValueError, IndexError): return 0


def events(since=0):
    """The trace's events after a mark: (name, backend, milliseconds since VOCO started)."""
    out = L.me(f"s=$(stat -c %s {TRACE} 2>/dev/null || echo 0); if [ \"$s\" -lt {since} ]; then cat {TRACE}; else tail -c +{since + 1} {TRACE}; fi 2>/dev/null", timeout=90)[1]
    ev = []
    for l in out.splitlines():
        if not l.startswith("{"): continue
        try: r = json.loads(l)
        except ValueError: continue
        ev.append((r.get("event", "?"), r.get("backend_used", ""), int(r.get("t_ms", 0))))
    return ev


def quiet(since, silence=2.0, limit=40):
    """Waits until VOCO has written nothing to its trace for a while, and returns the events since the mark."""
    last, at, t = mark(), time.monotonic(), time.monotonic()
    while time.monotonic() - t < limit:
        time.sleep(.5); now = mark()
        if now != last: last, at = now, time.monotonic()
        elif time.monotonic() - at >= silence: break
    return events(since)


SHORT = {"hotkey_event_received_global_shortcut": "x11", "hotkey_event_received_evdev": "evdev", "socket_toggle_received": "socket",
    "socket_toggle_repeat_ignored": "socket-repeat", "bus_toggle_received": "bus", "bus_toggle_repeat_ignored": "bus-repeat",
    "eval_toggle_entered": "entered", "eval_toggle_debounced": "debounced", "eval_toggle_suppressed_locked": "locked",
    "eval_toggle_suppressed_panel": "panel-muted", "eval_toggle_suppressed_ibus": "ibus-muted", "eval_toggle_x11_consumed_during_ibus_poll": "x11-during-ibus-poll", "toggle_event_buffered": "buffered",
    "pending_toggle_replayed": "replayed", "pending_toggle_dropped_locked": "dropped-locked", "pending_toggle_dropped_paused": "dropped-paused", "late_stop_taken": "late-stop", "toggle_event_emitted": "emitted",
    "frontend_toggle_received": "renderer", "dictation_trigger_toggle_admitted": "admitted", "dictation_trigger_stop_admitted": "stop-admitted",
    "dictation_trigger_start_rejected": "start-rejected", "dictation_trigger_stop_rejected": "stop-rejected",
    "recording_state_requested": "starts", "recording_state_active": "live", "dictation_recording_stopped": "stops",
    "dictation_stop_to_idle": "idle", "dictation_interrupted": "interrupted", "launcher_activation_requested": "launch",
    "launcher_activation_presented": "presented", "launcher_activation_preserved_capture": "kept-dictating",
    "interactive_surface_shown": "shown", "interactive_surface_dismissed": "dismissed", "app_start": "app-start",
    "frontend_hotkey_handler_ready": "ready", "web_process_reloaded": "reloaded", "session_locked_stop": "lock-stop",
    "dictation_desktop_paste_dispatched": "pastes", "dictation_desktop_remainder_copied": "copied", "dictation_desktop_remainder_kept": "kept",
    "dictation_desktop_stream_failed": "stream-failed", "dictation_desktop_paste_unavailable": "paste-unavailable",
    "dictation_desktop_paste_deferred": "deferred", "desktop_notification_accepted": "notices"}
ORDER = ("x11", "evdev", "socket", "socket-repeat", "bus", "bus-repeat", "by-panel", "by-ibus", "entered", "debounced", "locked", "panel-muted", "ibus-muted", "buffered",
    "replayed", "dropped-locked", "dropped-paused", "late-stop", "emitted", "renderer", "admitted", "stop-admitted", "start-rejected", "stop-rejected", "starts", "live", "stops", "idle",
    "interrupted", "pastes", "deferred", "copied", "kept", "stream-failed", "paste-unavailable", "notices", "launch", "presented", "kept-dictating", "shown",
    "dismissed", "app-start", "ready", "reloaded", "lock-stop", "x11-during-ibus-poll")


def tally(ev):
    """Counts the trace's events by a short name; `by-panel` is the presses the GNOME companion handed over."""
    c = collections.Counter(SHORT[e] for e, _, _ in ev if e in SHORT)
    c["by-panel"] = sum(1 for e, b, _ in ev if e == "eval_toggle_entered" and b == "gnome_panel")
    c["by-ibus"] = sum(1 for e, b, _ in ev if e == "eval_toggle_entered" and b == "ibus")
    return c


def line(c): return " ".join(f"{k}={c[k]}" for k in ORDER if c[k]) or "nothing traced"


def belief(ev):
    """What VOCO's own trace says it is doing after these events: idle, starting, recording or stopping."""
    state = "unknown"
    for e, _, _ in ev:
        state = {"recording_state_requested": "starting", "recording_state_active": "recording", "dictation_recording_stopped": "stopping",
                 "dictation_stop_to_idle": "idle", "dictation_interrupted": "idle", "app_start": "idle"}.get(e, state)
    return state


def reached(c):
    """Presses that got as far as VOCO, by whichever route this desktop uses."""
    return c["x11"] + c["evdev"] + c["socket"] + c["bus"] + c["by-panel"] + c["by-ibus"]


def unhanded(c):
    """Presses VOCO took in and neither debounced, refused for a named reason, kept for the window, nor handed to it: must be 0."""
    return c["entered"] - c["debounced"] - c["locked"] - c["panel-muted"] - c["ibus-muted"] - c["late-stop"] - c["buffered"] + c["replayed"] - c["emitted"]


# ── Hands ───────────────────────────────────────────────────────────────
def press(hold=GAP, late_modifier=0.0):
    """One press of the person's shortcut, as fast as a keyboard gives it: about 50 ms for Super+X, 15 ms for F8."""
    if MOD: L.q.key(MOD, True); time.sleep(GAP)
    L.q.key(KEY, True); time.sleep(hold); L.q.key(KEY, False)
    if MOD: time.sleep(GAP + late_modifier); L.q.key(MOD, False)


def presses(n, interval):
    """n presses, one every interval seconds. Under about 70 ms the modifier stays down and only the letter is tapped.
    Returns how long they took."""
    start = time.monotonic(); held = bool(MOD) and interval < .07
    if held: L.q.key(MOD, True); time.sleep(GAP)
    for i in range(n):
        if (w := start + i * interval - time.monotonic()) > 0: time.sleep(w)
        if held or not MOD: L.q.key(KEY, True); time.sleep(GAP); L.q.key(KEY, False)
        else: press()
    if held: time.sleep(GAP); L.q.key(MOD, False)
    return time.monotonic() - start


def keyboard_keeps_up(n=40, interval=.03):
    """The lab's own keyboard at the storms' fastest rate: n taps of a plain letter must all reach the terminal."""
    before = L.terminal_text(); start = time.monotonic()
    for i in range(n):
        if (w := start + i * interval - time.monotonic()) > 0: time.sleep(w)
        L.q.key("a", True); time.sleep(GAP); L.q.key("a", False)
    time.sleep(1.5); got = L.terminal_text()[len(before):]
    return L.check(f"the lab's keyboard delivers {n} taps {int(interval * 1000)} ms apart", got == "a" * n, repr(got))


def open_focus_terminal():
    """The desktop's own terminal on a program that logs what it gets and when its window gets and loses the keyboard."""
    L.me("rm -f /tmp/lab-term.jsonl"); t, run = L.terminal_command("python3 /home/tester/guest/toggle_term.py")
    if not run: return L.check("a terminal to test in", False, t)
    L.app(run, "lab-term"); L.wait("terminal", lambda: L.me("pgrep -f guest/toggle_term.p[y]")[0] == 0, 30); time.sleep(3); L.q.click(640, 420); time.sleep(.6)
    L.focused(L.terminal_text, t); return t
def close_focus_terminal(): L.me("pkill -f guest/toggle_term.p[y]; systemctl --user stop lab-term 2>/dev/null; true"); time.sleep(1)


def clock():
    """What to add to the lab's time.monotonic() for the computer's own wall clock, to a few milliseconds."""
    best = None
    for _ in range(6):
        a = time.monotonic(); rc, out = L.sh("date +%s.%N", "tester"); b = time.monotonic()
        try: at = float(out.split()[-1])
        except (ValueError, IndexError): continue
        if best is None or b - a < best[0]: best = (b - a, at - (a + b) / 2)
    return best[1] if best else 0.0


def focus_changes(since, zero):
    """When the terminal lost (0) and got (1) the keyboard since a wall-clock time, in ms from another."""
    return [(round((e["w"] - zero) * 1000), e["f"]) for e in L.terminal_events() if "f" in e and e["w"] >= since]


def new_text(before):
    text = L.terminal_text()
    return text[len(before):] if text.startswith(before) else text


def leak(text, speech=False):
    """Whether a shortcut leaked into the terminal: Super+X leaves an x, F8 an escape sequence. With speech only the latter can be told."""
    if "\x1b" in text or "[19~" in text or "[2~" in text: return True
    # Among dictated words a leaked letter stands alone: no clip's reference has a lone x.
    return bool(re.search(r"(?<![A-Za-z'])[xX]+(?![A-Za-z'])", text)) if speech else bool(text.strip())


# ── What the person is told ─────────────────────────────────────────────
NOTES = "/home/tester/toggle-notes.jsonl"
def wall():
    """The computer's own clock, in seconds."""
    try: return float(L.sh("date +%s.%N", "tester")[1].split()[-1])
    except (ValueError, IndexError): return 0.0
def notes_on():
    """Writes down every notification from now on. Safe to call again, and needed again after a restart."""
    if L.me("pgrep -f 'guest/ui_note[s].py'")[0] == 0 and L.me(f"test -s {NOTES}")[0] == 0: return
    L.app(f"python3 /home/tester/guest/ui_notes.py {NOTES}"); L.wait("the notification watcher", lambda: L.me(f"test -s {NOTES}")[0] == 0, 15, .5); time.sleep(1.5)
def told(since):
    """VOCO's notifications since a moment of the computer's clock: ['title: text']. GNOME's own service hands each one on
    with a second call, so the same words twice within a second are one."""
    out, last = [], {}
    for l in L.me(f"cat {NOTES} 2>/dev/null", 40)[1].splitlines():
        try: n = json.loads(l)
        except ValueError: continue
        if "title" not in n or n["t"] < since or n.get("app") not in ("VOCO", "voco"): continue
        say = f"{n['title']}: {n['body']}"
        if n["t"] - last.get(say, 0) > 1.0: out.append(say)
        last[say] = n["t"]
    return out
def tells():
    """Whether anything on this desktop shows notifications: a bare Sway has no such service, and VOCO's then go nowhere."""
    return L.me("busctl --user list --acquired --activatable --no-legend 2>/dev/null | grep -q '^org.freedesktop.Notifications '")[0] == 0


# ── The calls between GNOME's companion and VOCO ────────────────────────
def companion(): return L.DE == "gnome" and L.SESSION == "wayland"   # asked each time: desktops_next.py changes the session
def bus_on(): L.me("systemctl --user stop lab-bus 2>/dev/null; rm -f /tmp/lab-bus.txt"); L.app("bash /home/tester/guest/toggle_busmon.sh", "lab-bus"); time.sleep(1)
def bus_off(): L.me("systemctl --user stop lab-bus 2>/dev/null; cat /tmp/lab-bus.err 2>/dev/null")
def bus_calls(zero, until=None):
    """What the companion asked between two moments of the computer's clock: {member: (calls, slowest answer in ms, answers later
    than the companion's 1.5 s, never answered)}, and when it let go of the shortcut or took it again, in ms from the first."""
    out = L.me(f"python3 ~/guest/toggle_buslat.py {zero:.3f} {until or wall():.3f}", 60)[1]
    try: r = json.loads(out.splitlines()[-1]); return r["calls"], r["grabs"]
    except (ValueError, IndexError, KeyError): return {"unreadable": out[-200:]}, []


# ── The questions after a storm ─────────────────────────────────────────
def streams():
    try: return int(L.streams())
    except ValueError: return -1


def people():
    """How many VOCO programs, speech workers, clipboard helpers and unfinished `voco --toggle` commands run."""
    who = {"voco": 0, "workers": 0, "xclip": 0, "toggles": 0, "second": 0}
    for l in L.me("ps -eo comm=,args= | cut -c1-260")[1].splitlines():
        comm, _, args = l.strip().partition(" "); args = args.strip()
        if comm == "voco": who["toggles" if "--toggle" in args else "second" if " --" in args else "voco"] += 1
        elif comm.startswith("python") and "stream_worker.py" in args: who["workers"] += 1
        elif comm == "xclip": who["xclip"] += 1
    return who


def bring_to_rest(label, ev, wait=20):
    """Brings VOCO to rest the way the person would, with one more press. Returns (it was recording, what VOCO
    thought it was doing, the press closed the microphone)."""
    rec, thinks = L.recording(), belief(ev)
    if not rec: return False, thinks, True
    m = mark(); press(); closed = bool(L.wait(f"{label}: the microphone to close", lambda: not L.recording(), wait, .5)); quiet(m, 1.5, 15)
    if not closed:
        press(); time.sleep(4)
        if L.recording(): L.log(f"{label}: VOCO is started afresh, it kept the microphone"); restart_voco()
    return True, thinks, closed


def rest(label, before, since_mark, speech=False, canary=False):
    """After a storm: one VOCO and one worker, no stray character in the app, VOCO's view matches the microphone, and it stops when asked."""
    ev = quiet(since_mark); c = tally(ev)
    rec, thinks, closed = bring_to_rest(label, ev)
    who = people(); new = new_text(before); ok = True
    ok &= L.check(f"{label}: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1, who) is True
    ok &= L.check(f"{label}: no stray key in the app", not leak(new, speech), repr(new[-200:])) is True
    if rec and thinks == "idle": ok &= L.check(f"{label}: no microphone open while VOCO shows it is idle", False, f"streams={streams()} {line(c)}") is True
    if not rec and thinks == "recording": ok &= L.check(f"{label}: VOCO shows it listens and no microphone is open", False, line(c)) is True
    if rec: ok &= L.check(f"{label}: one more press stops VOCO and closes the microphone", closed, f"VOCO thought {thinks}") is True
    if who["toggles"] > 0: L.note(f"{label}: unfinished voco --toggle commands", who)
    if not ok: L.q.shot(f"rest-{label}"); L.log("VOCO said:\n" + L.voco_log(25))
    if canary: ok &= one_dictation(f"{label}: the next dictation is whole") is True
    return {"counts": c, "left_recording": rec, "thought": thinks, "ok": ok, "new": new, "events": ev}


def one_dictation(label, ids=None, read=None):
    """One ordinary dictation, which must start, close its microphone and arrive whole."""
    ids = ids or L.SHORT; read = read or L.terminal_text
    got, ref, live = L.dictate(read, ids); e = L.wer(ref, got); ok = bool(live and L.good(ref, got))
    time.sleep(1.2); still = L.recording()
    L.check(label, ok and not still, f"live={live} still-recording={still} wer={e:.2f} got={got!r}")
    if not ok or still:
        L.q.shot(label[:40]); L.log("VOCO said:\n" + L.voco_log(30))
        if L.recording(): press(); time.sleep(3)
    return ok and not still


def storm(label, send, sent, speech=False, canary=False):
    """Runs one storm of `sent` presses and accounts for each: reached VOCO, debounced, handed to the window, acted on."""
    before, m = L.terminal_text(), mark(); took = send()
    r = rest(label, before, m, speech, canary); c = r["counts"]
    r.update(sent=sent, reached=reached(c), lost=sent - reached(c), unhanded=unhanded(c), unheard=c["emitted"] - c["renderer"])
    L.note(f"{label}: account", f"sent={sent} in {took or 0:.1f}s reached={r['reached']} {line(c)} left-recording={r['left_recording']} thought={r['thought']}")
    return r


# ── The command, timed inside the computer ──────────────────────────────
CLI = r"""
import json, subprocess, sys, time
times, at_once = json.loads(sys.argv[1]), int(sys.argv[2])
exe = sys.argv[3:]
start, procs = time.monotonic(), []
for t in times:
    w = start + t - time.monotonic()
    if w > 0: time.sleep(w)
    for _ in range(at_once): procs.append((time.monotonic() - start, subprocess.Popen(exe, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)))
out = []
for at, p in procs:
    try: text = p.communicate(timeout=20)[0].decode(errors='replace')[:200]
    except subprocess.TimeoutExpired: p.kill(); text = 'TIMEOUT'
    out.append((round(at, 3), p.returncode, text))
print(json.dumps({'took': time.monotonic() - start, 'runs': out}))
"""


def cli(times, at_once=1):
    """Runs `voco --toggle` at these moments (seconds from now), at_once copies each time, from inside the computer.
    Returns (how long it took, [(moment, exit status, output)])."""
    exe = "snap run voco --toggle" if L.SNAP else "voco --toggle"
    rc, out = L.py(CLI, timeout=int(max(times) + 60), args=f"'{json.dumps(list(times))}' {at_once} {exe}")
    try: r = json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): L.log("cli storm said", rc, out[-600:]); return 0.0, []
    return r["took"], r["runs"]


# ── The GNOME companion's pill, pressed as a pointer does ───────────────
PILL = r"""
import sys, gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi
want = sys.argv[1]
d = Atspi.get_desktop(0)
def walk(n, depth=0):
    if n is None or depth > 30: return
    yield n
    try: kids = [n.get_child_at_index(i) for i in range(min(n.get_child_count(), 200))]
    except Exception: return
    for k in kids: yield from walk(k, depth + 1)
for i in range(d.get_child_count()):
    a = d.get_child_at_index(i)
    if not a or (a.get_name() or '') != 'gnome-shell': continue
    for n in walk(a):
        try:
            name = n.get_name() or ''
            if want in name and n.get_role_name() in ('push button', 'button', 'toggle button'):
                e = n.get_extents(Atspi.CoordType.SCREEN)
                print('FOUND', name.replace('\n', ' ')[:120], '|', e.x + e.width // 2, e.y + e.height // 2); sys.exit(0)
        except Exception: pass
print('NONE'); sys.exit(1)
"""


def pill(want="VOCO"):
    """Where the companion's pill is on the screen and what it says, or None: (x, y, its accessible name)."""
    rc, out = L.py(PILL, timeout=40, args=f"'{want}'")
    for l in out.splitlines():
        if l.startswith("FOUND"):
            name, _, where = l[6:].rpartition("|")
            try: x, y = map(int, where.split()); return x, y, name.strip()
            except ValueError: pass
    return None


# ── VOCO's own window ───────────────────────────────────────────────────
def surface_open(since=0):
    """Whether VOCO's trace says one of its windows is open: the last of shown and dismissed since a mark."""
    last = False
    for e, _, _ in events(since):
        if e == "interactive_surface_shown": last = True
        elif e in ("interactive_surface_dismissed", "app_start"): last = False
    return last


def hide(since=None):
    """Closes VOCO's popover as a person does (Escape, else its Hide to tray) and gives the keyboard back to the terminal."""
    time.sleep(.6); L.q.chord("esc"); time.sleep(.8)
    if since is not None and surface_open(since):
        L.press("Hide to tray", 6); time.sleep(.8)
        if surface_open(since): L.log("VOCO's window is still open"); L.q.shot("window-still-open")
    L.q.click(640, 420); time.sleep(.6)


# ── The tray menu, chosen as a click on one of its items does ───────────
TRAY = r"""
import sys, gi
from gi.repository import Gio, GLib
want, click = sys.argv[1].lower(), sys.argv[2] == 'click'
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
def call(name, path, iface, method, args=None):
    return bus.call_sync(name, path, iface, method, args, None, Gio.DBusCallFlags.NONE, 5000, None)
try:
    items = call('org.kde.StatusNotifierWatcher', '/StatusNotifierWatcher', 'org.freedesktop.DBus.Properties', 'Get',
                 GLib.Variant('(ss)', ('org.kde.StatusNotifierWatcher', 'RegisteredStatusNotifierItems'))).unpack()[0]
except Exception as e:
    print('NO-WATCHER', str(e)[:120]); sys.exit(2)
seen = []
for item in items:
    name, _, path = item.replace('@/', '/').partition('/'); path = '/' + path if path else '/StatusNotifierItem'
    try: props = call(name, path, 'org.freedesktop.DBus.Properties', 'GetAll', GLib.Variant('(s)', ('org.kde.StatusNotifierItem',))).unpack()[0]
    except Exception as e: seen.append((item, str(e)[:60])); continue
    ident = ' '.join(str(props.get(k, '')) for k in ('Id', 'Title', 'IconThemePath', 'IconName'))
    seen.append((item, ident[:120]))
    try: pid = call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetConnectionUnixProcessID', GLib.Variant('(s)', (name,))).unpack()[0]; comm = open(f'/proc/{pid}/comm').read().strip()
    except Exception: comm = ''
    if comm != 'voco' and 'voco' not in ident.lower(): continue
    if props.get('Status') == 'Passive': print('HIDDEN', item, ident[:80]); sys.exit(3)   # the GNOME panel took its place
    menu = props.get('Menu')
    layout = call(name, menu, 'com.canonical.dbusmenu', 'GetLayout', GLib.Variant('(iias)', (0, -1, []))).unpack()[1]
    found = []
    def walk(node):
        found.append((node[0], str(node[1].get('label', '')), bool(node[1].get('enabled', True))))
        for k in node[2]: walk(k)
    walk(layout)
    print('MENU', [(l, e) for i, l, e in found if l])
    for i, l, e in found:
        if want in l.replace('_', '').lower():
            if click: call(name, menu, 'com.canonical.dbusmenu', 'Event', GLib.Variant('(isvu)', (i, 'clicked', GLib.Variant('i', 0), 0)))
            print('ITEM', i, '|', l, '|', 'enabled' if e else 'disabled'); sys.exit(0)
    print('NO-ITEM'); sys.exit(1)
print('NO-TRAY', seen); sys.exit(3)
"""


def tray(item="Quit VOCO", click=False):
    """VOCO's tray menu over D-Bus, as the panel that draws it reads and clicks it. Returns (found, enabled, what the
    menu holds); found is None where the desktop has no tray for VOCO."""
    rc, out = L.py(TRAY, timeout=30, args=f"'{item}' {'click' if click else 'look'}")
    menu = next((l[5:] for l in out.splitlines() if l.startswith("MENU")), out[-300:])
    if rc in (2, 3): return None, False, menu
    return rc == 0, "| enabled" in out, menu
