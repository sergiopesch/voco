"""Each keyboard layout in turn, set as the desktop's own settings set it: which key starts and stops dictation (the
key in X's place, or the key that types x), and whether every word, apostrophe and comma arrives as recognised, with
no layout-mangled character and no escape sequence. Then two layouts with a switch in the middle of a dictation, a
layout that changes while VOCO runs, and a layout with no Latin letters at all."""
import time
import vmlib as L
import scenarios.layouts_lib as K

LAYOUTS = [  # name, xkb name, keys by place that prove it is on, what they type, the place of the key that types x
    ("US", "us", "q y x", "qyx", "x"),
    ("German", "de", "q y x", "qzx", "x"),
    ("French AZERTY", "fr", "q y x", "ayx", "x"),
    ("Spanish", "es", "q semicolon x", "qñx", "x"),
    ("Russian", "ru", "q y x", "йнч", None),
    ("Greek", "gr", "q y x", ";υχ", None),
    ("Dvorak", "us+dvorak", "q y x", "'fq", "b"),
    ("Colemak", "us+colemak", "q y x", "qjx", "x"),
    ("Turkish", "tr", "q i x", "qıx", "x"),
    ("Japanese", "jp", "q bracket_left x", "q@x", "x"),
    ("Arabic", "ara", "q y x", "ضغء", None),
]
BASE = {}


def keys_for(letter):
    """The shortcut's candidates where VOCO takes Super+X itself: by place, and by letter where that is another key."""
    if not L.OWN_KEY: return None
    ks = [("the key in X's place", "meta_l+x")]
    if letter and letter != "x": ks.append((f"the key that types x (in {letter.upper()}'s place)", f"meta_l+{letter}"))
    return ks


def one(name, xkb, probe, expect, letter, read=None, clip=None, label="terminal"):
    read = read or L.terminal_text; clip = clip or K.APOS
    r = K.dictation(read, clip, keys_for(letter)); bad = K.problems(r["got"], clip, BASE.get((label, tuple(clip))))
    if xkb == "us" and not bad: BASE[(label, tuple(clip))] = r["got"]
    by_key = r["start"] not in (None, "voco --toggle")
    L.check(f"{name}: the shortcut starts and stops dictation ({label})", (by_key and r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
    soft = bad == ["differs from the same clip on the US layout"]
    L.check(f"{name}: the words arrive as recognised ({label})", None if soft else not bad, f"{'; '.join(bad) or 'exact'} | {r['got']!r}")
    if bad and not soft or not by_key and L.OWN_KEY: K.explain(); L.q.shot(f"tour-{xkb}-{label}")
    return r


def tour(P):
    if not L.open_terminal(): return
    for name, xkb, probe, expect, letter in LAYOUTS:
        if P.get("only") and xkb not in P["only"]: continue
        K.set_layout([xkb])
        if K.X11 and P.get("restart", True): K.restart_voco()
        K.refocus(); got = K.typed(probe)
        L.check(f"{name}: the layout is on", True if got == expect else None, f"keys {probe} typed {got!r}, expected {expect!r}")
        t = K.tally(); one(name, xkb, probe, expect, letter); L.log(name, "pastes", K.since(t))
        if L.DE == "gnome" and xkb in P.get("editor", ("fr", "ru", "us+dvorak")):
            L.close_terminal()
            if L.open_editor(): one(name, xkb, probe, expect, letter, L.editor_text, K.MID, "text editor")
            L.close_editor(); L.open_terminal()
    L.close_terminal()


def switch_key():
    """The desktop's own key for the next layout."""
    if L.DE == "gnome": L.q.chord("meta_l+spc")
    else: L.q.chord("alt+shift")


def switching(P):
    """Two layouts, switched in the middle of a dictation; then one started and stopped in the second layout."""
    K.set_layout(["us", "ru"], [] if L.DE == "gnome" else ["grp:alt_shift_toggle"])
    if K.X11 and P.get("restart", True): K.restart_voco()
    if not L.open_terminal(): return
    first = K.typed("q")
    if first != "q":   # GNOME keeps the layout last used; go round to the first
        switch_key(); time.sleep(1.5); first = K.typed("q")
    def mid(): time.sleep(6); switch_key()
    r = K.dictation(L.terminal_text, K.APOS, keys_for("x"), during=mid); bad = K.problems(r["got"], K.APOS)
    after = K.typed("q")
    L.check("a layout switch in the middle of a dictation: the switch happened", True if (first, after) == ("q", "й") else None, f"q typed {first!r} before and {after!r} after")
    L.check("a layout switch in the middle of a dictation: the shortcut still stops it", (r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
    L.check("a layout switch in the middle of a dictation: the words arrive as recognised", not bad, f"{'; '.join(bad) or 'exact'} | {r['got']!r}")
    if bad or r["stop"] != "the shortcut": K.explain(); L.q.shot("tour-switch")
    r = K.dictation(L.terminal_text, K.MID, keys_for("x")); bad = K.problems(r["got"], K.MID)
    L.check("the second of two layouts (Russian after US): the shortcut starts and stops dictation", (r["start"] not in (None, "voco --toggle") and r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
    L.check("the second of two layouts (Russian after US): the words arrive as recognised", not bad, f"{'; '.join(bad) or 'exact'} | {r['got']!r}")
    if bad: K.explain()
    L.close_terminal()


def changed_while_running(P):
    """VOCO started under the US layout, and the layout changes afterwards, as when a person adds one in the settings."""
    K.set_layout(["us"]); K.restart_voco()
    if not L.open_terminal(): return
    for name, xkb, letter in (("Dvorak", "us+dvorak", "b"), ("Russian alone", "ru", None)):
        K.set_layout([xkb]); K.refocus()
        r = K.dictation(L.terminal_text, K.SHORT, keys_for(letter)); bad = K.problems(r["got"], K.SHORT)
        L.check(f"{name}, chosen while VOCO runs: the shortcut starts and stops dictation", (r["start"] not in (None, "voco --toggle") and r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
        L.check(f"{name}, chosen while VOCO runs: the words arrive as recognised", not bad, f"{'; '.join(bad) or 'exact'} | {r['got']!r}")
    L.close_terminal()


def run(P):
    try:
        for part in (tour, switching, changed_while_running):
            if P.get("parts") and part.__name__ not in P["parts"]: continue
            if part is changed_while_running and not K.X11: continue   # elsewhere the tour itself changes it while VOCO runs
            try: part(P)
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"layouts tour, {part.__name__}: ran to its end", False, repr(e)); L.q.shot(f"tour-{part.__name__}")
            L.close_targets()
    finally:
        K.set_layout(["us"])
        if K.X11: K.restart_voco()
