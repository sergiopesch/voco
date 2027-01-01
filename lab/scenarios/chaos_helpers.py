"""The programs around VOCO killed while it works: the clipboard helpers that hold each paste (xclip, wl-copy), GNOME's
panel companion (disabled and enabled again, also at the instant of a paste; gnome-shell started again on X11), ibus-daemon
and xdg-desktop-portal. What must hold: VOCO keeps running, a dictation can always be stopped, the words arrive or the
person is told where they are, no Shift stays held, and dictation works afterwards."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)
HELPERS = "pkill -KILL -x xclip; pkill -KILL -x wl-copy"


def stop_somehow():
    """Stops a dictation with the shortcut, or with the command where the shortcut no longer reaches VOCO. Says which."""
    if not L.recording(): return "it had stopped by itself"
    L.toggle()
    if C.closed(5): return "the shortcut"
    L.me("voco --toggle"); return "voco --toggle" if C.closed(8) else "nothing"


def clipboard(how):
    """once: the helpers die once in mid-sentence. storm: they die every 60 ms for the whole dictation."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin(); name = f"clipboard helpers killed ({how})"
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    if how == "storm": L.me(f"systemd-run --user --collect -q --unit=lab-chaos-storm -- sh -c 'while :; do {HELPERS}; sleep 0.06; done'")
    speech = L.play(L.clip(L.LONGER[0]))
    if how == "once": time.sleep(6); L.me(HELPERS + "; true", quiet=False)
    speech.wait(); time.sleep(.7); by = stop_somehow(); L.me("systemctl --user stop lab-chaos-storm 2>/dev/null; true")
    got = C.arrived(before, 10); notes = C.since(n); e = L.wer(REF, got)
    L.check(f"{name}: VOCO runs and the dictation stops when asked", bool(C.main()) and not L.recording(), f"stopped by {by}")
    L.check(f"{name}: the words arrive, or the person is told where they are", e <= .34 or bool(notes), f"wer={e:.2f} told={notes} got={got!r}")
    L.check(f"{name}: nothing strange is typed", "[2~" not in got and C.head(REF, got) <= .5, repr(got))
    L.note(f"{name}: the clipboard afterwards", L.me("timeout 3 xclip -o -selection clipboard 2>/dev/null | head -c 240")[1])
    time.sleep(1); got, opened, shut = C.dictate(L.SHORT, 12)
    L.check(f"{name}: the next dictation works", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}")


def panel(): return L.me("voco --check-panel 2>&1 | tail -2 | tr '\\n' ' '; echo rc=$?")[1]
def enable():
    L.me(f"gnome-extensions enable {C.UUID}"); ok = L.wait("the companion", C.companion_types, 15, 1); time.sleep(4); return bool(ok)


def companion_rest():
    """The companion is turned off while VOCO is idle, a sentence is dictated without it, and it is turned on again."""
    n = C.mark(); L.me(f"gnome-extensions disable {C.UUID}"); time.sleep(4); before = L.terminal_text()
    L.note("companion disabled at rest: what VOCO reports", f"{panel()}; told={C.since(n)}"); L.q.shot("companion-off")
    opened = C.begin(5); key = opened is not None
    if not key: L.me("voco --toggle"); L.wait("the microphone", L.recording, 6, .3)
    live = L.recording()
    if live: time.sleep(.5); L.say(L.LONGER); time.sleep(.7)
    by = stop_somehow(); got = C.arrived(before, 10); e = L.wer(REF, got)
    L.note("companion disabled at rest: does the shortcut still reach VOCO", f"{key} (stopped by {by}); told={C.since(n)}")
    L.check("companion disabled at rest: a dictation still arrives, through VOCO's own keyboard", live and e <= .34, f"wer={e:.2f} got={got!r} told={C.since(n)}")
    on = enable(); got, opened, shut = C.dictate(L.SHORT, 10)
    L.check("companion enabled again: it attaches, and the shortcut and dictation work", on and opened is not None and L.good(L.reference(L.SHORT), got), f"attached={on} {panel()} microphone after {opened}s got={got!r}")


def companion_hearing(at_paste):
    """The companion is turned off in mid-sentence; with at_paste, at the instant the first words of a paste arrive."""
    before, n = L.terminal_text(), C.mark(); opened = C.begin(); name = "companion disabled " + ("at the instant of a paste" if at_paste else "in mid-sentence")
    if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
    speech = L.play(L.clip(L.LONGER[0]))
    if at_paste:
        r = C.strike("term", 0, "ext-off", 25); L.log("the companion went off", r)
    else: time.sleep(6); L.me(f"gnome-extensions disable {C.UUID}")
    speech.wait(); time.sleep(.7); by = stop_somehow(); got = C.arrived(before, 10)
    # Only now, with VOCO's own words all there, does a letter of the person's stand by itself.
    letter = C.typed_letter(); L.check(f"{name}: the keyboard types lower case", letter == "a", repr(letter))
    notes = C.since(n); e = L.wer(REF, got)
    L.check(f"{name}: the dictation can be stopped and the microphone closes", not L.recording(), f"stopped by {by}")
    L.check(f"{name}: the words arrive, or the person is told where they are", e <= .34 or bool(notes), f"wer={e:.2f} told={notes} got={got!r}")
    on = enable(); got, opened, shut = C.dictate(L.SHORT, 10)
    L.check(f"{name}: enabled again, the shortcut and dictation work", on and opened is not None and L.good(L.reference(L.SHORT), got), f"attached={on} microphone after {opened}s got={got!r}")


def bystander(kind, label, when):
    """A program of the desktop that VOCO talks to dies: while VOCO is idle, or in mid-sentence."""
    pids = C.others(kind); name = f"{label} killed {'at rest' if when == 'rest' else 'in mid-sentence'}"
    if not pids: return L.note(f"{name}", "it doesn't run here")
    before, n = L.terminal_text(), C.mark()
    if when == "rest":
        for p in pids: C.sig(p, "KILL")
        time.sleep(6); again = C.others(kind); got, opened, shut = C.dictate(L.LONGER, 12)
    else:
        opened = C.begin()
        if opened is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
        speech = L.play(L.clip(L.LONGER[0])); time.sleep(6)
        for p in pids: C.sig(p, "KILL")
        speech.wait(); time.sleep(.7); stop_somehow(); got = C.arrived(before, 10); shut = not L.recording(); again = C.others(kind)
    letter = C.typed_letter(); e = L.wer(REF, got); notes = C.since(n)
    L.check(f"{name}: VOCO runs, the words arrive and the keyboard types as before", bool(C.main()) and shut and e <= .34 and letter == "a",
            f"microphone after {opened}s closed={shut} wer={e:.2f} letter={letter!r} told={notes} {label} now={again} got={got!r}")
    if e > .34 or letter != "a": L.q.shot(f"{kind}-{when}"); L.log(L.voco_log(20))


def shell(when):
    """GNOME Shell starts again under an X11 session (Alt+F2, r), as a person does when it misbehaves: windows stay.
    Killing it instead makes GNOME show "Oh no! Something has gone wrong", which only a new login ends."""
    name = f"gnome-shell started again {'at rest' if when == 'rest' else 'while VOCO listens'}"
    before, n = L.terminal_text(), C.mark()
    if when != "rest":
        if C.begin() is None: return L.check(f"{name}: the dictation started", False, L.voco_log(15))
        speech = L.play(L.clip(L.LONGER[0])); speech.wait(); C.arrived(before, 6)   # it listens on in silence, so no word goes into the Shell's own dialog
    began = L.now(); L.q.chord("alt+f2"); time.sleep(1.2); L.q.type("r"); time.sleep(.3); L.q.chord("ret")
    again = L.wait("gnome-shell to come back", lambda: L.sh(f"journalctl --since=@{began} --no-pager -o cat | grep -cE 'GNOME Shell started|Running GNOME Shell'")[1].strip() not in ("0", ""), 30, 1); time.sleep(8)
    if when != "rest":
        L.q.click(640, 420); time.sleep(1); by = stop_somehow(); got = C.arrived(before, 10); e = L.wer(REF, got)
        L.check(f"{name}: the dictation can be stopped, and the words arrive or the person is told", not L.recording() and (e <= .34 or bool(C.since(n))), f"stopped by {by} wer={e:.2f} told={C.since(n)} got={got!r}")
    L.q.shot(f"shell-{when}"); L.q.click(640, 420); time.sleep(1); C.target()
    got, opened, shut = C.dictate(L.SHORT, 12)
    L.check(f"{name}: VOCO runs and the shortcut and dictation work once the Shell is back", bool(again) and bool(C.main()) and opened is not None and L.good(L.reference(L.SHORT), got),
            f"shell back={bool(again)} microphone after {opened}s got={got!r} {panel()} told={C.since(n)}")


def run(P):
    since = L.now(); C.setup(); C.restore("before the helpers scenario")
    if not L.open_terminal(): return
    L.note("around VOCO here", str([(p["kind"], p["pid"], p["parent"]) for p in C.ps() if p["kind"] not in ("web", "net")]) + f" companion types={C.companion_types()} {panel()}")
    C.step("clipboard helpers killed once", clipboard, "once")
    C.step("clipboard helpers killed all the time", clipboard, "storm")
    for when in ("rest", "hearing"):
        C.step(f"ibus-daemon {when}", bystander, "ibus-daemon", "ibus-daemon", when)
        C.step(f"portal {when}", bystander, "portal", "xdg-desktop-portal", when)
    if C.companion_types():
        C.step("companion off and on at rest", companion_rest)
        C.step("companion off in mid-sentence", companion_hearing, False)
        C.step("companion off at a paste", companion_hearing, True)
        if not C.companion_types(): enable()
    elif L.DE == "gnome": L.note("companion", f"not loaded here, so nothing to disable: {panel()}")
    if P.get("shell") and L.DE == "gnome" and L.SESSION == "x11":
        C.step("gnome-shell started again at rest", shell, "rest")
        C.step("gnome-shell started again while VOCO listens", shell, "hearing")
    C.finish("chaos_helpers", since)
