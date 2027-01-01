"""The shortcut pressed while VOCO's popover is open, as someone does who opened VOCO from the launcher and now wants
to dictate. docs/everyday-use.md: on Wayland VOCO hides its window instead of starting, and the next press dictates; "in an
X11 session the small window that VOCO's launcher opens closes as you press the shortcut, so there VOCO starts at once and
types in the app you used before". Each must hold every time, and the keyboard must be back in that app."""
import time
import vmlib as L
from scenarios import toggle_lib as T

EXE = "snap run voco" if L.SNAP else "voco"
STEPS = ("popover_focus_gained", "popover_focus_lost", "popover_focus_loss_ignored", "interactive_surface_dismissed", "hotkey_event_received_global_shortcut",
         "eval_toggle_entered", "frontend_toggle_received", "recording_state_requested", "recording_state_active", "launcher_activation_presented", "interactive_surface_shown")


def order(ev):
    """What VOCO traced around the press, in order: 'focus_lost@1234 surface_dismissed@1236 ...' in ms of VOCO's life."""
    return " ".join(f"{e.replace('hotkey_event_received_global_shortcut', 'X11-GRAB').replace('interactive_', '').replace('popover_', '').replace('recording_state_', 'mic-')}@{t}" for e, _, t in ev if e in STEPS)


def focus():
    """The window that has the keyboard, as the X server and the window manager say (X11 only)."""
    if L.SESSION != "x11": return ""
    return L.me("w=$(xprop -root _NET_ACTIVE_WINDOW 2>/dev/null | grep -o '0x[0-9a-f]*'); echo active=$(xprop -id $w WM_CLASS 2>/dev/null | cut -d= -f2); "
                "f=$(xdotool getwindowfocus 2>/dev/null); echo keyboard=$(xprop -id $f WM_CLASS 2>/dev/null | cut -d= -f2) $f")[1].replace("\n", " ")


def open_popover(m):
    L.me(f"timeout 20 {EXE} >/dev/null 2>&1")
    return bool(L.wait("the popover", lambda: T.surface_open(m), 8, .3))


def with_popover(hold, wait):
    """Opens the popover from the terminal, waits, presses the shortcut (the letter held for `hold` s) and speaks if VOCO listens."""
    L.q.click(640, 420); time.sleep(.5); before, m = L.terminal_text(), T.mark(); opened = open_popover(m); time.sleep(wait); at = focus()
    open_still = T.surface_open(m); T.press(hold); time.sleep(1.4); live = L.recording(); there = focus(); r = dict(hold=hold, wait=wait, opened=opened, open_at_press=open_still, started=live, focus_before=at, focus_after=there)
    if live:
        L.say(L.LONGER); time.sleep(.7); T.press(); got = L.settle(L.terminal_text, before, 30)[len(before):]; r["wer"] = round(L.wer(L.reference(L.LONGER), got), 2)
    else: got = ""
    r["order"] = order(T.quiet(m, 1.5, 12)); time.sleep(.5)
    if L.recording(): T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .5)
    # The keyboard afterwards, without a click: two plain letters must reach the terminal.
    mid = L.terminal_text(); L.q.type("kj"); time.sleep(.8); r["typed_after"] = L.terminal_text()[len(mid):]
    if r["typed_after"] != "kj": L.q.shot(f"window-keyboard-{hold}-{wait}")
    if not live:
        # The press after it, with no click first: does it dictate into the app?
        mid = L.terminal_text(); got2, ref, live2 = L.dictate(L.terminal_text, L.SHORT, toggle=T.press); r["next_live"], r["next_wer"] = bool(live2), round(L.wer(ref, got2), 2)
    r["got"] = got[-90:]; T.hide(m); time.sleep(2.3)
    return r


def esc_then_press(gap):
    """Escape closes the popover and the shortcut follows `gap` s later: this is an ordinary start, its words belong to the app."""
    L.q.click(640, 420); time.sleep(.5); before, m = L.terminal_text(), T.mark(); opened = open_popover(m); time.sleep(1.2)
    L.q.key("esc", True); time.sleep(T.GAP); L.q.key("esc", False); time.sleep(gap); T.press(.08); time.sleep(1.4); live = L.recording(); there = focus(); got = ""
    if live: L.say(L.LONGER); time.sleep(.7); T.press(); got = L.settle(L.terminal_text, before, 30)[len(before):]
    ev = T.quiet(m, 1.5, 12); time.sleep(.5)
    if L.recording(): T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .5)
    mid = L.terminal_text(); L.q.type("kj"); time.sleep(.8); typed = L.terminal_text()[len(mid):]
    T.hide(m); time.sleep(2.3)
    return dict(gap=gap, opened=opened, started=live, wer=round(L.wer(L.reference(L.LONGER), got.replace("\x1b", " ")), 2) if live else None, typed_after=typed, focus_after=there, order=order(ev), got=got[-90:])


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    since = L.now(); rows = []
    for wait in P.get("waits", [1.2, 3.0]):
        for hold in P.get("holds", [.013, .06, .12, .3]):
            for _ in range(P.get("reps", 2)):
                r = with_popover(hold, wait); rows.append(r); L.log("popover then shortcut:", r)
    seen = [r for r in rows if r["opened"] and r["open_at_press"]]
    if len(seen) < len(rows): L.note("tries where the popover was not open at the press (they say nothing)", f"{len(rows) - len(seen)} of {len(rows)}")
    began = [r for r in seen if r["started"]]; lost = [r for r in began if r["wer"] > .34]; away = [r for r in seen if r["typed_after"] != "kj"]
    x11 = L.SESSION == "x11"
    L.check(f"the shortcut with the popover open ({len(seen)} times) {'starts a dictation at once' if x11 else 'hides it and starts nothing'}, as the guide says", bool(seen) and len(began) == (len(seen) if x11 else 0), f"started {len(began)} of {len(seen)}")
    L.check("a dictation started by a press with the popover open puts its words into the app", not lost, f"{len(lost)} of {len(began)} lost: {[(r['hold'], r['wait'], r['wer'], r['got'], r['focus_after']) for r in lost][:5]}")
    L.check("after the popover went away the keyboard is back in the app without a click", not away, f"{len(away)} of {len(seen)}: {[(r['hold'], r['started'], r['typed_after'], r['focus_after']) for r in away][:5]}")
    second = [r for r in seen if not r["started"]]
    if second: L.check("the press after it, with no click first, dictates into the app", all(r["next_live"] and r["next_wer"] <= .34 for r in second), f"{sum(r['next_live'] and r['next_wer'] <= .34 for r in second)} of {len(second)}")
    L.note("popover then shortcut: (letter held s, popover open for s, started, wer, letters typed afterwards)", [(r["hold"], r["wait"], int(r["started"]), r.get("wer"), r["typed_after"]) for r in rows])
    rows = [esc_then_press(g) for g in P.get("esc_gaps", [.02, .06, .12, .25, .5]) for _ in range(P.get("esc_reps", 1))]
    for r in rows: L.log("Escape then shortcut:", r)
    bad = [r for r in rows if r["opened"] and r["started"] and r["wer"] > .34]; none = [r["gap"] for r in rows if r["opened"] and not r["started"]]
    L.check(f"Escape on the popover and the shortcut right behind it ({len(rows)} times): the words reach the app", not bad, f"{len(bad)} lost: {[(r['gap'], r['wer'], r['got'], r['focus_after']) for r in bad]}")
    L.check("and from a quarter of a second after Escape the press starts a dictation", not [g for g in none if g >= .25], f"started nothing at these s after Escape: {none}")
    L.note("Escape then shortcut: (s between, started, wer, letters typed afterwards)", [(r["gap"], int(r["started"]), r["wer"], r["typed_after"]) for r in rows])
    who = T.people(); L.check("window: one VOCO and one speech worker", who["voco"] == 1 and who["workers"] == 1, who)
    L.check("window: nothing crashed", not L.crashes(since), L.crashes(since))
    L.q.click(640, 420); time.sleep(.5); T.one_dictation("window: the next dictation is whole")
    L.close_terminal()
