"""Two quick presses after a rest, where VOCO takes the shortcut itself: round 2 saw VOCO take two presses 170 to 200 ms
apart for one (its rule for a bouncing key is 120 ms). Is that VOCO, or QEMU's USB keyboard, which the distributions let
sleep after two idle seconds, so that the first press arrives late? The same presses go out with that sleep on, as in
round 2, and off, and VOCO's own trace says how far apart it saw them. With a keyboard that stays awake two presses from
170 ms apart must count as two, each time."""
import time
import vmlib as L
from scenarios import toggle_lib as T


def keyboard():
    """How QEMU's keyboard stands: allowed to sleep (auto) or not (on), asleep now or not, and after how long."""
    return L.sh("for d in /sys/bus/usb/devices/*; do [ \"$(cat $d/idVendor 2>/dev/null)\" = 0627 ] && grep -qi keyboard $d/product && echo $(cat $d/power/control) $(cat $d/power/runtime_status) $(cat $d/power/autosuspend_delay_ms) ms; done; true")[1].strip()


def doubles(steady, P):
    """Two presses after a rest, at each distance. Returns [(ms sent, ms VOCO saw, debounced, left listening, the keyboard before)]."""
    T.steady_keyboard(steady); rows = []
    for gap in P.get("gaps", [170, 200, 260]):
        for i in range(P.get("reps", 5)):
            m = T.mark(); time.sleep(P.get("rest", 4.0)); state = keyboard(); a = time.monotonic(); T.press()
            if (w := a + gap / 1000 - time.monotonic()) > 0: time.sleep(w)
            T.press(); ev = T.quiet(m, 2.0, 25); c = T.tally(ev); at = [t for e, _, t in ev if e == "eval_toggle_entered"]
            rec, thinks, closed = T.bring_to_rest(f"double {gap} ms", ev); rows.append((gap, at[1] - at[0] if len(at) == 2 else None, c["debounced"], int(rec), state))
    return rows


def run(P):
    if not T.MOD: return L.note("toggle_keys", "VOCO takes no key itself here")
    if not T.trace_on() or not L.open_terminal(): return
    L.note("QEMU's keyboard as the distribution sets it up", L.sh("grep -rhs -A1 'v0627p0001' /usr/lib/udev/hwdb.d/60-autosuspend*.hwdb | head -4")[1])
    table = {}
    for steady in (False, True):
        rows = doubles(steady, P); table[steady] = rows; name = "that stays awake" if steady else "that may sleep"
        one = [r for r in rows if r[2] or r[3]]; off = [r[1] - r[0] for r in rows if r[1] is not None]
        L.note(f"two presses after a rest, a keyboard {name}: (ms sent, ms VOCO saw, debounced, left listening, the keyboard just before)", rows)
        L.note(f"two presses after a rest, a keyboard {name}: taken for one", f"{len(one)} of {len(rows)}; VOCO saw them closer together by {round(-sum(off) / len(off)) if off else '?'} ms on average, at most {-min(off, default=0)}")
    rows = table[True]; bad = [r for r in rows if r[1] is None or r[2] or r[3]]
    L.check(f"two presses 170 to 260 ms apart after a rest count as two, on a keyboard that stays awake ({len(rows)} times)", not bad, f"{len(rows) - len(bad)} of {len(rows)}; wrong: {bad}")
    T.one_dictation("keys: the next dictation is whole"); L.close_terminal()
