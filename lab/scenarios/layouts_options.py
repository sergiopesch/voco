"""XKB options and lock keys, each set as the desktop's settings set it, with two dictations under each: Caps Lock
and Escape swapped, Caps Lock as Ctrl, a Compose key, AltGr, Caps Lock and Num Lock on, the options that give a Shift
key a second job (cancel Caps Lock, switch layouts), and a dead key or a Compose sequence left pending when the first
words arrive. Every word must arrive, nothing else, and the locks and the layout must be as the person left them."""
import time, traceback
import vmlib as L
import scenarios.layouts_lib as K

CASES = [  # name; ids: layouts; opts: XKB options; probe: (keys by place, what they must type) proving the option is on; caps/num: lock to turn on
    dict(name="Caps Lock and Escape swapped (caps:swapescape)", opts=["caps:swapescape"], probe=("caps_lock", "\x1b")),
    dict(name="Caps Lock as another Ctrl (ctrl:nocaps)", opts=["ctrl:nocaps"], probe=("caps_lock+c", "\x03")),
    dict(name="a Compose key (compose:ralt)", opts=["compose:ralt"], probe=("alt_r apostrophe e", "é")),
    dict(name="German with AltGr (lv3:ralt_switch)", ids=["de"], opts=["lv3:ralt_switch"], probe=("alt_r+q", "@")),
    dict(name="Caps Lock on", caps=True),
    dict(name="Num Lock the other way", num=True),
    dict(name="both Shift keys together make Caps Lock (shift:both_capslock), Caps Lock on", opts=["shift:both_capslock"], caps=True),
    dict(name="Shift cancels Caps Lock (shift:breaks_caps), Caps Lock on", opts=["shift:breaks_caps"], caps=True),
    dict(name="one Shift key cancels Caps Lock (shift:both_capslock_cancel), Caps Lock on", opts=["shift:both_capslock_cancel"], caps=True),
    dict(name="Caps Lock locks Shift (caps:shiftlock), on", opts=["caps:shiftlock"], caps=True),
    dict(name="Alt+Shift switches layouts (grp:alt_shift_toggle)", ids=["us", "ru"], opts=["grp:alt_shift_toggle"]),
    dict(name="both Shift keys together switch layouts (grp:shifts_toggle)", ids=["us", "ru"], opts=["grp:shifts_toggle"]),
    dict(name="the left Shift key switches layouts (grp:lshift_toggle)", ids=["us", "ru"], opts=["grp:lshift_toggle"]),
]


def state():
    """What the keys in A's, Q's and keypad 1's places type now: the Caps Lock state, the layout and the Num Lock state."""
    return K.typed("a q kp_1", wait=.5)


def case(c):
    name = c["name"]; K.set_layout(c.get("ids", ["us"]), c.get("opts", [])); K.refocus()
    if c.get("probe"):
        got = K.typed(c["probe"][0]); L.check(f"{name}: the option is on", True if got == c["probe"][1] else None, f"{c['probe'][0]} typed {got!r}, expected {c['probe'][1]!r}")
    if c.get("caps"): K.tap("caps_lock"); time.sleep(.4)
    if c.get("num"): K.tap("num_lock"); time.sleep(.4)
    before = state(); t = K.tally(); bad, texts, routes = [], [], []
    for clip in (K.SHORT, K.MID):
        r = K.dictation(L.terminal_text, clip); p = K.problems(r["got"], clip); texts.append(r["got"]); routes.append((r["start"], r["stop"]))
        if p: bad.append(f"{' '.join(L.reference(clip).split()[:3])}…: {'; '.join(p)}")
        if not r["start"]: bad.append("VOCO opened no microphone, by its shortcut or by its command")
    after = state()
    L.check(f"{name}: both dictations arrive as recognised", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {texts!r} | the person was told {K.told()}")
    L.check(f"{name}: the shortcut started and stopped both", all(a == "the shortcut" and b == "the shortcut" for a, b in routes) if L.OWN_KEY else None, repr(routes))
    L.check(f"{name}: the locks and the layout are as they were", before == after, f"A, Q and keypad 1 typed {before!r} before and {after!r} after")
    if bad or before != after: K.explain(); L.q.shot("options-" + "".join(ch for ch in name if ch.isalnum())[:30])
    # Back to no lock and the first layout, whatever happened.
    for _ in range(3):
        now = K.typed("a", wait=.4)
        if now == "a": break
        if now == "A": K.tap("caps_lock")
        else: K.set_layout(["us"], [])
        time.sleep(.4)
    if c.get("num"): K.tap("num_lock"); time.sleep(.3)


def by_hand(name, keys, read, target):
    """The same without VOCO: the pending key, then the person's own Shift+Insert, then Ctrl+V. Does the desktop take those too?"""
    K.press("spc"); time.sleep(.3); K.copy("labword")
    before = read(); K.press(keys); time.sleep(.2); K.press("shift+insert shift+insert"); time.sleep(.8); a = read()[len(before):]
    K.press("ctrl+shift+v" if target == "terminal" else "ctrl+v"); time.sleep(.8); b = read()[len(before) + len(a):]; K.press("spc"); time.sleep(.3)
    L.note(f"{name}: the person's own Shift+Insert, twice, and then the app's own paste keys ({target})", f"Shift+Insert gave {a!r}, the paste keys {b!r}")


def overwriting(P):
    """GNOME's text editor: a plain Insert switches it to overwriting. After the first paste became one, the person's
    next letter must still go in between the others, not over one."""
    if L.DE != "gnome": return
    K.set_layout(["us"], ["shift:breaks_caps"])
    if not L.open_editor(): return
    K.press("m n o p ret"); K.tap("caps_lock"); time.sleep(.4); r = K.dictation(L.editor_text, K.SHORT); time.sleep(.5)
    if K.typed("a", read=L.editor_text).startswith("A"): K.tap("caps_lock"); time.sleep(.3)
    before = L.editor_text(); K.press("ctrl+home"); time.sleep(.3); K.press("a"); time.sleep(.6); after = L.editor_text(); L.q.shot("options-overwriting")
    L.check("after a dictation with Caps Lock on (shift:breaks_caps), typing in the editor still inserts", after == "a" + before, f"the dictation gave {r['got']!r}; before {before[:80]!r}; A typed at the start: {after[:80]!r}")
    L.close_editor()


def pending(P):
    """A dead key, then a Compose key, pressed just before dictating: the first words must not be swallowed with it."""
    for name, ids, opts, keys in (("a dead key pending (US international, the \" key)", ["us+intl"], [], "shift+apostrophe"),
                                  ("a Compose sequence pending (compose:ralt)", ["us"], ["compose:ralt"], "alt_r")):
        K.set_layout(ids, opts); K.refocus()
        for target in (("terminal",) + (("editor",) if L.DE == "gnome" else ())):
            if target == "editor":
                L.close_terminal()
                if not L.open_editor(): continue
                read = L.editor_text
            else: read = L.terminal_text
            K.press("h i spc"); time.sleep(.3); K.press(keys); time.sleep(.3); t = K.tally()
            r = K.dictation(read, K.MID); p = K.problems(r["got"], K.MID); tail = K.typed("a", read=read)
            L.check(f"{name}: the words arrive whole ({target})", not p, f"{'; '.join(p) or 'exact'} | pastes {K.since(t)} | {r['got']!r}, then A typed {tail!r} | the person was told {K.told()} | the clipboard holds {K.clipboard()!r}")
            if p: K.explain(); L.q.shot(f"pending-{target}")
            by_hand(name, keys, read, target)
            if target == "editor": L.close_editor(); L.open_terminal()


def run(P):
    try:
        K.listen()
        if not L.open_terminal(): return
        L.note("at rest, the keys in A's, Q's and keypad 1's places type", repr(state()))
        for c in CASES:
            if P.get("only") and not any(o in c["name"] for o in P["only"]): continue
            for _ in range(P.get("times", 1)):
                try: case(c)
                except Exception as e: traceback.print_exc(); L.check(f"{c['name']}: ran to its end", False, repr(e))
        for part in (pending, overwriting):
            if P.get("only") and part.__name__ not in P["only"]: continue
            if part is overwriting: L.close_terminal()
            try: part(P)
            except Exception as e: traceback.print_exc(); L.check(f"{part.__name__}: ran to its end", False, repr(e))
    finally:
        L.close_targets(); K.set_layout(["us"], [])
