"""Exact text in real apps. VOCO runs with a scripted worker, so the words are known to the letter: a sentence with
a pause in it, then accented names right after, into shells, terminal editors, tmux, GTK and Qt editors, browser
fields and LibreOffice. What arrives must be the same text: every word once, in order, one space between two
dictations that end a sentence, no stray characters. Then the same with words no recognizer would write in a shell.

Params: targets (names, default: all that fit this desktop), skip (names), key (start the first with the shortcut)."""
import time
import vmlib as L
from scenarios import delivery_common as C
from scenarios.delivery_apps import APPS

PAUSE = {8: 14}     # 1.4 s of silence before the ninth word: the held last letter goes out on its own
def unquoted(text): return text.replace("\\'", "'")   # fish writes \' for each ' pasted after a quote that is still open


def editors():
    return {"gnome": ["gnome-text-editor", "gedit"], "xfce": ["mousepad", "gedit"], "mate": ["pluma"], "kde": ["kate", "kwrite"],
            "cinnamon": ["gedit"], "cinnamon-wayland": ["gedit"], "sway": ["mousepad"], "hyprland": ["mousepad"]}.get(L.DE, [])


def make(name):
    if name == "raw": return C.RawTerm("t")
    if name == "raw-bracketed": return C.RawTerm("tb", bracketed=True)
    if name == "tmux": return C.RawTerm("tm", tmux=True) if C.install("tmux", "tmux") else None
    if name in ("bash", "zsh", "fish"): return C.Prompt(name)
    if name == "vim": return C.Vim()
    if name == "nano": return C.Nano()
    if name in ("gtk", "gtk-entry", "gtk-password"): return C.GtkLogger("t", {"gtk": "textview", "gtk-entry": "entry", "gtk-password": "password"}[name])
    if name in C.EDITORS: return C.Editor(name)
    if name in C.RawTerm.OTHERS: return C.RawTerm(name[:3], program=name)     # on XWayland, xterm is an X11 program
    if name == "gtk-x11": return C.GtkLogger("tx", xwayland=True)
    if name in APPS: return APPS[name]()
    return None


def strip_brackets(text): return text.replace("\x1b[200~", "").replace("\x1b[201~", "")


def two(target, label=None, key=False, clean=lambda t: t):
    """A sentence with a pause, then accented names right after it, in one target."""
    name = label or target.name
    for n, (text, plan) in enumerate(((C.PLAIN, {"pauses": PAUSE, "every": 2}), (C.UNICODE, {"every": 2}))):
        got, facts = C.dictate(text, target, key=key and n == 0, **plan)
        want, raw, got = C.expected(text), got, clean(got)
        if target.drops_end and got == want.rstrip(" "): got = want; L.log(name, "took the last space away as it saved")
        if clean is unquoted and raw != got: L.note(f"{name}: its own quoting", f"{raw.count(chr(92))} backslashes that fish put before apostrophes")
        if not C.exact(f"{name}: {'a sentence with a pause' if n == 0 else 'accented names right after it'}, exactly", got, want, facts):
            L.q.shot(f"targets-{name}-{n + 1}"); L.log("VOCO said:\n" + L.voco_log(12))


def web(browser, fields):
    t = C.Web(browser)
    if not C.opened(t): return
    try:
        for field in fields:
            t.focus(field)
            if not L.focused(t.read, f"{browser} {field}"): continue
            for n, (text, plan) in enumerate(((C.PLAIN, {"pauses": PAUSE, "every": 2}), (C.UNICODE, {"every": 2}))):
                got, facts = C.dictate(text, t, **plan); want = C.expected(text)
                hard = t.hard
                # A browser trims nothing inside a field, but a contenteditable reports its last space as it likes.
                if field == "editable" and got == want.rstrip(" "): got = want
                ok = C.exact(f"{browser} {field}: {'a sentence with a pause' if n == 0 else 'accented names right after it'}, exactly", got, want, facts)
                if hard: L.note(f"{browser} {field}: no-break spaces", f"{hard} (the docs allow one for each pause and one after a sentence in rich text)")
                if not ok: L.q.shot(f"targets-{browser}-{field}-{n + 1}")
    finally: t.close()


def office(app):
    t = C.Office(app)
    if not C.opened(t): return
    try:
        if app == "writer": two(t)
        else:
            t.edit(); L.me(f": > {C.WLOG}"); mark = C.perf_mark(); seconds = C.write_plan(C.PLAIN, pauses=PAUSE, every=2)
            live = C.start_dictation(); C.said_all(seconds + 12); time.sleep(1.3); C.stop_dictation(); time.sleep(3); t.commit()
            cells = t.read().split("\n"); facts = {"live": live, "said": True, "perf": C.perf_since(mark)}; facts["summary"] = C.pastes(facts["perf"])
            if not C.exact("LibreOffice Calc, a cell being edited: a sentence with a pause, exactly", cells[1] if len(cells) > 1 else "", C.expected(C.PLAIN), facts): L.q.shot("targets-calc-edit")
            # A cell that is only selected, as after one click: does each paste replace what the one before it left?
            L.q.chord("down"); time.sleep(.4); L.me(f": > {C.WLOG}"); seconds = C.write_plan(C.FRAGMENT, every=3)
            C.start_dictation(); C.said_all(seconds + 12); time.sleep(1.3); C.stop_dictation(); time.sleep(3); L.q.shot("targets-calc-selected")
            L.q.chord("ret"); time.sleep(.5); now = t.read().split("\n"); got = now[2] if len(now) > 2 else ""
            L.note("LibreOffice Calc, a cell that is only selected, as after one click (the guide: each phrase replaces the one before)", f"said {C.FRAGMENT!r}; the cell holds {got!r}; the sheet's cells are {now!r}")
    finally: t.close()


def hostile():
    """Words with every sign a shell acts on: none may act, and all must arrive as said."""
    for name in ("raw", "bash", "zsh", "fish"):
        t = make(name)
        if not t or not C.opened(t): continue
        try:
            got, facts = C.dictate(C.HOSTILE, t, every=2)
            if not C.exact(f"{t.name}: signs a shell acts on arrive as text", unquoted(got) if name == "fish" else got, C.expected(C.HOSTILE), facts): L.q.shot(f"hostile-{name}")
            if name == "raw":
                text = "line one\nline two\tafter a tab \x1b[2~ and \x07 a bell\r done."
                got, facts = C.dictate(text, t, every=2); want = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in text) + " "
                C.exact(f"{t.name}: line breaks, tabs and escapes arrive as spaces", got, want, facts)
        finally: t.close()
    L.check("no dictated command ran", L.me("ls /tmp/x ~/x 2>/dev/null")[1] == "", L.me("ls -la /tmp/x ~/x 2>&1 | head -3")[1])


def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    try:
        names = P.get("targets") or ["raw", "raw-bracketed", "tmux", "bash", "zsh", "fish", "vim", "nano", "gtk", "gtk-entry", "gtk-password", *editors(), "firefox", "chromium", "writer", "calc", "hostile"]
        for name in [n for n in names if n not in P.get("skip", [])]:
            L.log("target", name)
            try:
                if name == "firefox": web("firefox", P.get("fields", ["input", "textarea", "editable", "password", "search"]))
                elif name == "chromium": web("chromium", P.get("fields", ["input", "textarea", "editable", "password"]))
                elif name in ("writer", "calc"): office(name)
                elif name == "hostile": hostile()
                else:
                    t = make(name)
                    if not t or not C.opened(t): continue
                    try: two(t, key=P.get("key", True) and name == "raw", clean=strip_brackets if name in ("raw-bracketed", "tmux") else unquoted if name == "fish" else (lambda x: x))
                    finally: t.close()
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)); L.q.shot(f"targets-{name}-exception")
    finally:
        L.close_targets(); C.real_voco()
