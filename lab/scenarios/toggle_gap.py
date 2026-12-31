"""What a VOCO that starts does to the person who is already typing and pressing: letters typed all through its start
must all reach the app (a window of VOCO's that takes the keyboard for a moment would swallow some), and the shortcut
pressed at every tenth of a second after the start must reach VOCO or, before VOCO holds it, the app: never neither.
Round 1 saw presses about 0.8 s after a start reach nobody on GNOME Wayland. For each press the calls between GNOME's
companion and VOCO, VOCO's own trace and the terminal's focus reports say where it went."""
import difflib, json, random, threading, time
import vmlib as L
from scenarios import toggle_lib as T

LETTERS = "abcdefghijklmnopqrstuvwyz"
STREAM = "".join(random.Random(7).choices(LETTERS, k=400))   # no rhythm in it, so each lost letter can be named


def companion(): return L.DE == "gnome" and L.SESSION == "wayland"   # asked each time: desktops_next.py changes the session


def app_start_wall():
    """The wall-clock second at which this VOCO's setup began, from its own log."""
    out = L.me("(journalctl --user -b -o cat --since '-60s' 2>/dev/null; tail -60 ~/voco.log 2>/dev/null) | grep 'app start -> hotkey' | tail -1 | sed 's/^\\[\\([^ ]*\\)Z.*/\\1/' | xargs -r -I@ date -u -d @ +%s.%N")[1]
    try: return float(out.split()[-1])
    except (ValueError, IndexError): return None


def typed_through_start(P):
    """A steady stream of letters, 20 a second, with VOCO started one second into it."""
    rows, bad = [], []; n, step = P.get("letters", 150), .05
    for i in range(P.get("typed_reps", 5)):
        L.quit_voco(); time.sleep(1.5); before = L.terminal_text(); off = T.clock(); began = []
        def start(): time.sleep(1.0); began.append(time.monotonic()); L.start_voco()
        th = threading.Thread(target=start); t0 = time.monotonic(); th.start(); sent = []
        for k in range(n):
            if (w := t0 + k * step - time.monotonic()) > 0: time.sleep(w)
            sent.append(time.monotonic()); L.q.key(STREAM[k], True); time.sleep(T.GAP); L.q.key(STREAM[k], False)
        th.join(60); pid = L.ready(60); time.sleep(1.5); want = STREAM[:n]; got = T.new_text(before); zero = app_start_wall() or began[0] + off
        lost, extra = [], ""
        for op, a, b, c, d in difflib.SequenceMatcher(None, want, got, autojunk=False).get_opcodes():
            if op in ("delete", "replace"): lost += [round((sent[k] + off - zero) * 1000) for k in range(a, b)]
            if op in ("insert", "replace"): extra += got[c:d]
        focus = T.focus_changes(t0 + off, zero); rows.append((i, len(lost), lost[:1] + lost[-1:], extra[:20], focus[:8]))
        if lost or extra or not pid: bad.append((i, f"{len(lost)} letters lost, typed at these ms after VOCO's setup began: {lost[:12]}", f"extra={extra[:30]!r}", f"focus={focus[:8]}")); L.q.shot(f"typed-through-start-{i}")
    L.check(f"letters typed all through VOCO's start ({len(rows)} starts of {n} letters) all reach the app", not bad, f"{len(bad)} of {len(rows)}: {bad[:4]}")
    gone = [b[1] - a[1] for r in rows for a, b in [([0, next((ms for ms, f in r[4] if not f), None)], [0, next((ms for ms, f in r[4] if f and any(not g and m < ms for m, g in r[4])), None)])] if a[1] is not None and b[1] is not None]
    L.note("typed through the start: how long the app was without the keyboard, in ms", gone)
    L.note("typed through the start: (try, letters lost, first and last lost at ms after VOCO's setup began, strangers, the terminal lost (0) and got (1) the keyboard at ms)", rows)


def press_ladder(P):
    """The shortcut once, at each moment of the start."""
    if not T.MOD: return L.note("the shortcut at each moment of the start", "VOCO takes no key itself here")
    rows = []; delays = P.get("delays", [round(.1 * i, 1) for i in range(25)] + [3.0, 4.0])
    if companion(): L.app("bash /home/tester/guest/toggle_busmon.sh", "lab-bus"); time.sleep(1)
    for rep in range(P.get("ladder_reps", 2)):
        for delay in delays:
            L.quit_voco(); time.sleep(1.2); before, m, off = L.terminal_text(), T.mark(), T.clock()
            t0 = time.monotonic(); L.start_voco(); t = time.monotonic()
            if (w := t + delay + rep * .05 - time.monotonic()) > 0: time.sleep(w)
            at = time.monotonic(); T.press()
            if (w := max(t + 2.5, at + 1.5) - time.monotonic()) > 0: time.sleep(w)
            ev = T.quiet(m, 1.0, 12); c = T.tally(ev); rec = L.recording(); letters = T.new_text(before).lower().count("x"); zero = app_start_wall()
            if zero is None: L.log("no start in VOCO's log", delay, L.voco_log(6)); continue
            press = round((at + off - zero) * 1000); went = "VOCO" if T.reached(c) else "app" if letters else "NOBODY"
            route = [n for n in ("x11", "evdev", "socket", "bus", "by-panel", "by-ibus") if c[n]]
            r = dict(delay=delay, press_ms=press, went=went, route=route, muted=c["panel-muted"] + c["ibus-muted"] + c["debounced"], listening=rec, letters=letters, focus=T.focus_changes(t0 + off, zero)[:6]); bus = None
            if companion():
                out = L.me(f"python3 ~/guest/toggle_bus.py {zero:.3f} {time.monotonic() + off:.3f}")[1]
                try: bus = json.loads(out.splitlines()[-1])["calls"]
                except (ValueError, IndexError, KeyError): bus = [[0, out[-200:], None, None]]
                r["attach"] = next(((b[0], b[2], b[3]) for b in bus if b[1] == "Attach"), None); r["reserved"] = next(((b[0], b[2], b[3]) for b in bus if b[1] == "ReserveShortcut"), None)
                r["action"] = [(b[0], b[2], b[3]) for b in bus if b[1].startswith("Action")]
            rows.append(r)
            if went == "NOBODY" or (went == "VOCO" and not rec) or T.unhanded(c):
                L.log("a press that did nothing:", r); L.log("  VOCO traced:", [(e, b, t_) for e, b, t_ in ev][:60]); L.log("  the companion and VOCO:", bus)
            if rec: T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .4)
    if companion(): L.me("systemctl --user stop lab-bus; wc -c /tmp/lab-bus.txt; cat /tmp/lab-bus.err", quiet=False)
    rows.sort(key=lambda r: r["press_ms"]); nobody = [r for r in rows if r["went"] == "NOBODY"]; idle = [r for r in rows if r["went"] == "VOCO" and not r["listening"]]
    works = next((r["press_ms"] for i, r in enumerate(rows) if all(x["went"] == "VOCO" for x in rows[i:])), None)
    L.check(f"the shortcut pressed once at {len(rows)} moments of VOCO's start never vanishes: VOCO or the app gets it", not nobody, f"{len(nobody)} reached nobody, at ms after VOCO's setup began: {[r['press_ms'] for r in nobody]}; {nobody[:3]}")
    L.check("each press that reached VOCO while it started opened the microphone", not idle, f"{len(idle)}: {idle[:4]}")
    L.note("from this many ms after VOCO's setup began every press reaches VOCO", works)
    L.note("presses through the start: (ms after VOCO's setup began, who got it, by which route)", [(r["press_ms"], r["went"], "+".join(r["route"])) for r in rows])
    if companion(): L.note("the companion at each start: (attached at ms, answer, took ms), (first reservation)", [(r["attach"], r["reserved"]) for r in rows][:30])


def run(P):
    if not T.trace_on(): return
    if not T.open_focus_terminal(): return
    since = L.now()
    for part in (typed_through_start, press_ladder):
        if part.__name__ in P.get("skip", []): continue
        L.log("part", part.__name__); part(P)
    L.ready(60); time.sleep(5); T.close_focus_terminal()
    if companion(): L.me("journalctl --user -b --no-pager 2>/dev/null | grep -iE 'JS ERROR|voco-panel' | tail -12 | cut -c1-300", quiet=False)
    L.check("start: nothing crashed", not L.crashes(since), L.crashes(since))
    if L.recording(): T.press(); time.sleep(3)
    if not L.open_terminal(): return
    T.one_dictation("start: the next dictation is whole"); L.close_terminal()
