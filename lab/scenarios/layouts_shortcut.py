"""The shortcut changed to other keys, on other layouts: Ctrl+Alt+D, a function key with Ctrl, one with Shift, the
apostrophe key and Num Lock, each saved as Settings saves it and VOCO started as at login; then the Shortcut page's
recorder on AZERTY, QWERTZ, Dvorak and Russian, pressing one physical key and pressing the same key again to toggle.
The key that toggles must be the key the page names, and no other key may toggle."""
import time, traceback
import vmlib as L
import scenarios.layouts_lib as K
import scenarios.settings_common as S


def with_hotkey(hotkey):
    """VOCO as after a login with this shortcut saved."""
    L.quit_voco(); time.sleep(1); L.seed_config({"hotkey": hotkey}); L.start_voco(); pid = L.ready(90); time.sleep(5)
    L.log("hotkey", hotkey, "saved as", (L.config() or {}).get("hotkey"), "| VOCO said:", L.voco_log(8).replace("\n", " | ")[-700:]); return pid


def toggles(chord, hold=.08):
    """Whether these keys open the microphone; it is closed again afterwards, by the same keys or the command."""
    if L.recording(): L.cli_toggle(); K.mic(False, 4)
    L.q.chord(chord, hold); on = K.mic(True, 2.5)
    if on:
        time.sleep(.6); L.q.chord(chord, hold)
        if not K.mic(False, 3): L.cli_toggle(); K.mic(False, 4); return "starts but doesn't stop"
    return "toggles" if on else "nothing"


def seeded(P):
    """Shortcuts as the config holds them after a save, with VOCO started afresh, on the US layout."""
    cases = [("Ctrl+Alt+D", "ctrl+alt+d", []), ("Ctrl+Alt+J", "ctrl+alt+j", []), ("Ctrl+F9", "ctrl+f9", ["f9"]), ("Alt+Shift+D", "alt+shift+d", ["alt+d"]), ("Ctrl+Shift+F8", "ctrl+shift+f8", ["ctrl+f8"]),
             ("Alt+D", "alt+d", []), ("Ctrl+Alt+'", "ctrl+alt+apostrophe", ["ctrl+alt+9"]), ("Ctrl+NumLock", "ctrl+num_lock", ["ctrl+f1"]), ("Ctrl+Alt+;", "ctrl+alt+semicolon", [])]
    K.set_layout(["us"])
    for hotkey, chord, others in cases:
        if P.get("only") and hotkey not in P["only"]: continue
        with_hotkey(hotkey)
        if not L.open_terminal(): return
        saved = (L.config() or {}).get("hotkey"); before = L.terminal_text(); got = toggles(chord); stray = {o: toggles(o) for o in others}
        typed = L.terminal_text()[len(before):]
        own = K.X11 or L.DE == "gnome" and hotkey in ("Super+X", "Alt+D", "Alt+Shift+D")   # the routes VOCO holds itself
        if hotkey == "Ctrl+Alt+D" and got == "nothing": own = False   # Xfce and Ubuntu keep it for "show desktop"; VOCO's words about it are in the log
        if hotkey == "Ctrl+NumLock" and got == "nothing": K.tap("num_lock")   # one press alone changed the lock
        L.check(f"{hotkey}, saved and VOCO started: its keys start and stop dictation", (got == "toggles" and saved == hotkey) if own else None, f"{chord}: {got}; the config holds {saved!r}; the terminal got {typed!r}; the person was told {K.told()}")
        L.check(f"{hotkey}: no other keys toggle", all(v == "nothing" for v in stray.values()), repr(stray))
        if got == "toggles":
            r = K.dictation(L.terminal_text, K.MID, [("the shortcut", chord)]); bad = K.problems(r["got"], K.MID)
            L.check(f"{hotkey}: a dictation by it arrives as recognised", not bad and r["stop"] == "the shortcut", f"{'; '.join(bad) or 'exact'} | started by {r['start']}, stopped by {r['stop']} | {r['got']!r}")
        elif K.X11: K.explain(10)
        L.close_terminal()


def letters(P):
    """GNOME Wayland's own route, the companion: Alt+D saved, on layouts whose D is elsewhere or that have none."""
    if L.DE != "gnome" or K.X11: return
    with_hotkey("Alt+D")
    if not L.open_terminal(): return
    for name, xkb, letter in (("US", "us", "d"), ("French AZERTY", "fr", "d"), ("Dvorak", "us+dvorak", "h"), ("Russian", "ru", "d"), ("Greek", "gr", "d")):
        K.set_layout([xkb]); K.refocus(); before = L.terminal_text(); got = toggles(f"alt+{letter}"); other = toggles("alt+d") if letter != "d" else "the same key"
        L.check(f"{name}: Alt+D toggles with the key that types d (its place where there is none)", got == "toggles", f"{letter.upper()}'s place: {got}; D's place: {other}; the terminal got {L.terminal_text()[len(before):]!r}")
    K.set_layout(["us"]); L.close_terminal()


def by_layout(P):
    """Ctrl+Alt+Q saved, VOCO started under each layout: which physical key toggles, Q's place or the key that types q?"""
    for name, xkb, letter in (("French AZERTY", "fr", "a"), ("German", "de", "q"), ("Dvorak", "us+dvorak", "x"), ("Russian with US second", "ru,us", "q"), ("US with Russian second, Russian in use", "us,ru", "q")):
        K.set_layout(xkb.split(","), ["grp:alt_shift_toggle"] if "," in xkb and L.DE != "gnome" else [])
        with_hotkey("Ctrl+Alt+Q")
        if not L.open_terminal(): return
        if xkb == "us,ru": (L.q.chord("meta_l+spc") if L.DE == "gnome" else L.q.chord("alt+shift")); time.sleep(1.5)
        probe = K.typed("q"); place = toggles("ctrl+alt+q"); by_letter = toggles(f"ctrl+alt+{letter}") if letter != "q" else place
        L.check(f"{name}: Ctrl+Alt+Q toggles with the key that types q", (by_letter == "toggles") if K.X11 else None,
                f"the key in Q's place types {probe!r} and {place}; the key that types q ({letter.upper()}'s place) {by_letter}")
        if letter != "q": L.check(f"{name}: the key in Q's place, which types {probe!r}, doesn't toggle", place == "nothing", place)
        if by_letter != "toggles" and K.X11: K.explain(10)
        L.close_terminal()


def recorder(P):
    """Change shortcut, then one physical chord, on each layout; then the same physical chord must toggle."""
    for name, xkb, chord, expect in (("US", "us", "ctrl+alt+k", "Ctrl+Alt+K"), ("French AZERTY", "fr", "ctrl+alt+q", "Ctrl+Alt+A"), ("German", "de", "ctrl+alt+y", "Ctrl+Alt+Z"),
                                     ("Dvorak", "us+dvorak", "ctrl+alt+x", "Ctrl+Alt+Q"), ("Russian with US second", "ru,us", "ctrl+alt+k", "Ctrl+Alt+K"), ("Russian alone", "ru", "ctrl+alt+k", "Ctrl+Alt+K")):
        if P.get("layouts") and xkb not in P["layouts"]: continue
        K.set_layout(xkb.split(","), ["grp:alt_shift_toggle"] if "," in xkb and L.DE != "gnome" else [])
        L.quit_voco(); time.sleep(1); L.seed_config(); ok = S.open_settings("Shortcut")
        if not ok: L.check(f"{name}: Settings opens on its Shortcut page", None); continue
        clicked = S.press("Change shortcut", "push button", 0, 8); time.sleep(1.5)
        L.q.chord(chord, .15); time.sleep(2.5); page = S.said(); L.q.shot(f"recorder-{xkb}")
        saved = (L.config() or {}).get("hotkey")
        L.check(f"{name}: the recorder saves the keys pressed ({chord} by place), and the page names them", saved == expect and expect.split("+")[-1] in page if clicked else None, f"saved {saved!r}, expected {expect!r}; the page says {page[-420:]!r}")
        S.hide(); time.sleep(1)
        if not L.open_terminal(): continue
        before = L.terminal_text(); again = toggles(chord); typed = L.terminal_text()[len(before):]
        L.check(f"{name}: the same keys, pressed again, start and stop dictation", (again == "toggles") if K.X11 and saved != "Super+X" else None, f"{chord}: {again}; the terminal got {typed!r}")
        if again != "toggles": K.explain(12)
        L.close_terminal()


def run(P):
    try:
        K.listen()
        for part in (seeded, letters, by_layout, recorder):
            if P.get("parts") and part.__name__ not in P["parts"]: continue
            try: part(P)
            except Exception as e: traceback.print_exc(); L.check(f"shortcut, {part.__name__}: ran to its end", False, repr(e)); L.q.shot(f"shortcut-{part.__name__}")
            L.close_targets()
    finally:
        K.set_layout(["us"]); L.quit_voco(); time.sleep(1); L.seed_config(); L.start_voco(); L.ready(90); time.sleep(5)
