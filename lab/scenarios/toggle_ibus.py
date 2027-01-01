"""The optional VOCO Dictation input source (IBus) takes the shortcut in text fields. With it selected in the
desktop's keyboard settings and GNOME Text Editor in front: every press must reach VOCO once, no letter may reach
the editor, a storm must end with the microphone closed, and dictations must arrive whole. On GNOME Wayland the
companion is turned off for this, since its own grab would take the key first; both are put back afterwards.
Then the hand-over: the engine dies, IBus starts again, the person switches to another keyboard, the engine comes back, and
the shortcut is pressed 0.05 to 1.8 s after it. In an X11 session VOCO's own grab must take over, so no press may vanish."""
import time
import vmlib as L
from scenarios import toggle_lib as T

UUID = "voco-panel@sergiopesch.com"


def new_text(before):
    text = L.editor_text()
    return text[len(before):] if text.startswith(before) else text


def letters(text): return sum(text.lower().count(k) for k in ("x",))


def hand_over(P):
    """One press just after the input source went away or came back: who gets it?"""
    def back():
        """The person's input source and its engine, as before."""
        if L.me("pgrep -f 'voco_ibus_engin[e]'")[0] != 0 or "voco" not in L.me("ibus engine 2>&1")[1]: L.me("ibus engine voco 2>&1", quiet=False)
        L.wait("the engine", lambda: L.me("pgrep -f 'voco_ibus_engin[e]'")[0] == 0, 10, .4); time.sleep(3)
    kill = lambda: L.me("pkill -KILL -f 'voco_ibus_engin[e]'"); rows = []
    events = {"the engine dies": (None, kill), "IBus starts again": (None, lambda: L.me("(ibus restart) >/dev/null 2>&1 &")),
              "the person switches to the US keyboard": (None, lambda: L.q.chord("meta_l+spc")), "the engine comes back": (kill, lambda: L.me("(ibus engine voco) >/dev/null 2>&1 &"))}
    for name, (first, event) in events.items():
        for d in P.get("handover", [.05, .15, .3, .6, 1.0, 1.8]):
            back()
            if first: first(); time.sleep(1.5)
            before, m = L.editor_text(), T.mark(); event(); time.sleep(d); T.press(); time.sleep(1.8); c = T.tally(T.events(m)); rec = L.recording(); n = letters(new_text(before))
            rows.append((name, d, "VOCO" if T.reached(c) else "app" if n else "NOBODY", "+".join(k for k in ("x11", "by-ibus", "evdev") if c[k]), c["emitted"], int(rec)))
            if T.reached(c) > 1 or c["emitted"] > 1: L.log("one press counted twice:", rows[-1], T.line(c))
            if rec: T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .4)
            if L.recording(): T.cli([0]); time.sleep(3)
            if "US keyboard" in name: L.q.chord("meta_l+spc")   # back to the input source the same way
            time.sleep(2)
    back(); x11 = L.SESSION == "x11"; nobody = [r for r in rows if r[2] == "NOBODY"]; late = [r for r in rows if r[1] >= .3 and r[2] != "VOCO"]; twice = [r for r in rows if r[4] > 1]
    L.check(f"a press 0.05 to 1.8 s after the input source went or came back never vanishes ({len(rows)} times)", not nobody if x11 else None, f"{len(nobody)}: {nobody}")
    L.check("and from 0.3 s on VOCO takes it, by its own grab or the input source", not late if x11 else None, f"{len(late)}: {late}")
    L.check("and it counts once", not twice, twice)
    L.note("around the input source's end and return: (what happened, s before the press, who got it, by which way, toggles, listening)", rows)


def run(P):
    if L.DE != "gnome" or L.SNAP: return L.note("toggle_ibus", "tried on GNOME with the package only")
    if "voco" not in L.me("ibus list-engine 2>/dev/null | grep -i voco")[1].lower(): return L.check("the VOCO Dictation input source is installed", False, L.me("ibus list-engine 2>&1 | tail -5; ls /usr/share/ibus/component/ 2>&1")[1])
    if not T.trace_on(): return
    since = L.now(); wayland = L.SESSION == "wayland"
    was = L.me("gsettings get org.gnome.desktop.input-sources sources")[1].strip()
    L.me("gsettings set org.gnome.desktop.input-sources sources \"[('ibus', 'voco'), ('xkb', 'us')]\"; gsettings set org.gnome.desktop.input-sources mru-sources \"[('ibus', 'voco'), ('xkb', 'us')]\"")
    if wayland: L.me(f"gnome-extensions disable {UUID}"); time.sleep(3)
    T.restart_voco(8); L.open_editor(); L.focused(L.editor_text, "the editor"); time.sleep(2)
    L.note("the input source in use", L.me("ibus engine 2>&1; gsettings get org.gnome.desktop.input-sources sources; gnome-extensions list --enabled 2>/dev/null | grep -i voco")[1])
    try:
        # One press at a time: each must come by the input source and leave no letter.
        before, rows, bad = L.editor_text(), [], []
        for i in range(P.get("singles", 12)):
            m = T.mark(); T.press(); time.sleep(1.6); c = T.tally(T.events(m)); rec = L.recording(); rows.append((T.reached(c), c["by-ibus"], c["x11"], c["evdev"], c["emitted"], int(rec)))
            if T.reached(c) != 1 or c["emitted"] != 1 or rec != (i % 2 == 0) or T.unhanded(c): bad.append((i, T.line(c), f"listening={rec}"))
            time.sleep(.5 + .13 * i)
        new = new_text(before)
        if L.recording(): T.press(); time.sleep(3)
        L.check(f"with VOCO Dictation selected each of {len(rows)} presses in a text field reaches VOCO once and toggles", not bad, f"{len(bad)} wrong: {bad[:5]}")
        L.check("no letter of the shortcut reaches the editor", letters(new) == 0, repr(new[-120:]))
        L.note("single presses: (reached, by the input source, by the X11 grab, by evdev, toggles, listening)", rows)
        # Storms around the engine's one-second arming.
        table, bad = [], []
        for ms in P.get("intervals", [150, 300, 500, 800, 1000, 1150, 1600]):
            before, m = L.editor_text(), T.mark(); n = 12 if ms < 900 else 8; T.presses(n, ms / 1000)
            ev = T.quiet(m, 2.0, 25); c = T.tally(ev); rec = L.recording(); new = new_text(before); want = (c["entered"] - c["debounced"]) % 2 == 1
            table.append((ms, n, T.reached(c), c["by-ibus"], c["x11"], c["debounced"], c["emitted"], letters(new), int(rec)))
            if T.reached(c) + letters(new) != n or letters(new) or T.unhanded(c) or c["emitted"] > c["renderer"] or rec != want: bad.append((ms, T.line(c), f"letters={letters(new)} listening={rec} wanted={want}"))
            if rec:
                T.press(); L.wait("the microphone to close", lambda: not L.recording(), 12, .5)
            time.sleep(2.3)
        L.check(f"storms with VOCO Dictation selected ({len(table)} intervals): every press reaches VOCO, none reaches the editor, VOCO's view matches the microphone", not bad, f"{len(bad)} wrong: {bad[:5]}")
        L.note("input-source storms: (ms, sent, reached, by the input source, by the X11 grab, debounced, toggles, letters in the editor, listening)", table)
        bad = []
        for i in range(P.get("dictations", 6)):
            got, ref, live = L.dictate(L.editor_text, L.SHORT, toggle=T.press); time.sleep(1.2)
            if not live or L.recording() or not L.good(ref, got) or letters(got): bad.append((i, live, got))
            if L.recording(): T.press(); time.sleep(3)
            time.sleep(1.5)
        L.check("dictations into the editor by the input source's shortcut arrive whole", not bad, f"{bad}")
        hand_over(P)
    finally:
        L.close_editor()
        L.me(f"gsettings set org.gnome.desktop.input-sources sources \"{was}\"; gsettings reset org.gnome.desktop.input-sources mru-sources")
        if wayland: L.me(f"gnome-extensions enable {UUID}"); time.sleep(4)
        T.restart_voco(10)
    L.note("afterwards", L.me("ibus engine 2>&1; gnome-extensions list --enabled 2>/dev/null | grep -i voco; voco --check-panel 2>&1 | tail -2")[1])
    L.check("input source: nothing crashed", not L.crashes(since), L.crashes(since))
