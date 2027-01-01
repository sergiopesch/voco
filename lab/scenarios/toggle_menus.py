"""A menu or a dialog is open when the person wants to stop: GNOME's calendar, quick settings, VOCO's own menu and the
Alt+F2 box; an app's menu and a panel's menu on the X11 desktops, which take the whole keyboard. docs/everyday-use.md says
the shortcut still stops VOCO then, that a click on GNOME's panel item stops it too with a menu of the top bar open, and that
the words wait or are copied. A dictation runs, the menu opens in the middle of the sentence, and the stop comes while it is
open: the microphone must close, and every word must be in the app or come out of the clipboard with Shift+Insert."""
import subprocess, time
import vmlib as L
from scenarios import toggle_lib as T

MID = ["251-118436-0000"]   # six seconds
FIX = "integrations/gnome/voco-panel@sergiopesch.com/shortcut.js", "ActionMode.POPUP"   # fix/quiet, in the source this package was built from
FIX_X11 = "vendor/global-hotkey/src/platform_impl/x11/grabbed.rs", None


def picture(name):
    L.q.q("screendump", filename=f"{L.W}/menu-{name}.png", format="png"); return f"{L.W}/menu-{name}.png"
def differs():
    """How many of the screen's million points changed between the two pictures: a menu is some ten thousand."""
    out = subprocess.run(["compare", "-metric", "AE", "-fuzz", "12%", f"{L.W}/menu-a.png", f"{L.W}/menu-b.png", "null:"], capture_output=True, text=True).stderr
    try: return int(float(out.split()[0]))
    except (ValueError, IndexError): return -1


def cases():
    """The menus of this desktop: {name: (how it opens, how it closes)}."""
    esc = lambda: (L.q.chord("esc"), time.sleep(.5), L.q.chord("esc"))
    app = lambda: L.q.click(640, 420, "right")
    if L.DE == "gnome":
        def own():
            at = T.pill("VOCO") or T.pill("Stop dictation")
            if at: L.q.click(at[0], at[1], "right")
        c = {"the calendar": (lambda: L.q.chord("meta_l+v"), esc), "quick settings": (lambda: L.q.chord("meta_l+s"), esc), "the Alt+F2 box": (lambda: L.q.chord("alt+f2"), lambda: L.q.chord("esc")), "the terminal's menu": (app, esc)}
        if T.pill("VOCO"): c["VOCO's own menu"] = (own, esc)
        return c
    c = {"the terminal's menu": (app, esc)}
    if L.DE == "xfce": c["the panel's menu"] = (lambda: L.me("(xfce4-popup-applicationsmenu || xfce4-popup-whiskermenu) >/dev/null 2>&1 &"), esc)
    if L.DE == "mate": c["the panel's menu"] = (lambda: L.q.chord("alt+f1"), esc)
    return c


def one(name, open_, close, stop, i):
    """One dictation with the menu opened two seconds in. Returns what happened."""
    L.q.click(640, 420); time.sleep(.4); before, m, t = L.terminal_text(), T.mark(), T.wall(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .2))
    voice = L.play(L.clip(MID[0])); time.sleep(2.2); picture("a"); open_(); time.sleep(1.6); picture("b"); moved = differs(); i == 0 and L.q.shot(f"menu-{name}")
    voice.wait(); time.sleep(.6); a = time.monotonic(); did = stop(); closed = bool(L.wait("the microphone to close", lambda: not L.recording(), 4, .15)); took = round(time.monotonic() - a, 1); time.sleep(1.5)
    close(); time.sleep(1.0); L.q.click(640, 420); time.sleep(.5)
    if not closed: T.press(); L.wait("the microphone to close", lambda: not L.recording(), 10, .3)
    ref = L.reference(MID); got = L.settle(L.terminal_text, before, 15)[len(before):]; typed = got
    if L.wer(ref, got) > .2: L.q.chord("shift+insert"); time.sleep(1.2); got = T.new_text(before)
    c = T.tally(T.quiet(m, 1.5, 12)); r = dict(opened=moved > 8000, pixels=moved, live=live, did=did is not False, closed=closed, took=took, typed=len(L.words(typed)), wer=round(L.wer(ref, got), 2), trace=T.line(c), told=[s[:110] for s in T.told(t)], got=got[-120:])
    if L.recording(): T.press(); time.sleep(3)
    time.sleep(2.3); return r


def judge(name, rows, fixed, field=False):
    """field: what is open has a text field of its own, which may take the words said meanwhile, as any field with the keyboard does."""
    opened = [r for r in rows if r["opened"] and r["live"] and r["did"]]
    L.log(name, rows)
    if not opened: return L.note(name, f"nothing opened on the screen, so this says nothing: {[(r['pixels'], r['live'], r['did']) for r in rows]}")
    stopped = [r for r in opened if r["closed"]]; whole = [r for r in opened if r["wer"] <= .34]
    L.check(f"{name}: the microphone closes", len(stopped) == len(opened) if fixed else None, f"{len(stopped)} of {len(opened)} {[(r['took'], r['trace'], r['told']) for r in opened if not r['closed']][:3]}")
    L.check(f"{name}: every word is in the app, or comes with Shift+Insert", len(whole) == len(opened) if fixed and not field else None, f"{len(whole)} of {len(opened)}; (words typed by themselves, wer, told, text): {[(r['typed'], r['wer'], r['told'], r['got']) for r in opened]}")


def pill_click():
    at = T.pill("Stop dictation") or T.pill("VOCO")
    if not at: return False
    L.q.click(at[0], at[1]); time.sleep(.2); return True


def starts(P):
    """GNOME on Wayland: the shortcut pressed with the calendar open starts a dictation too; in the Alt+F2 box it starts none."""
    for name, chord, want in (("the calendar", "meta_l+v", True), ("the Alt+F2 box", "alt+f2", False)):
        rows = []
        for i in range(P.get("reps", 2)):
            L.q.click(640, 420); time.sleep(.3); before, m = L.terminal_text(), T.mark(); L.q.chord(chord); time.sleep(1.5); T.press(); time.sleep(2); rec = L.recording(); L.q.chord("esc"); time.sleep(.4); L.q.chord("esc"); time.sleep(.6); L.q.click(640, 420); time.sleep(.3); got = ""
            if rec: L.say(L.SHORT); time.sleep(.6); T.press(); got = L.settle(L.terminal_text, before, 15)[len(before):]
            rows.append((rec, round(L.wer(L.reference(L.SHORT), got), 2) if rec else None, T.line(T.tally(T.quiet(m, 1.5, 12)))))
            if L.recording(): T.press(); time.sleep(3)
            time.sleep(2.2)
        good = all(rec is want and (not rec or e <= .34) for rec, e, _ in rows)
        L.check(f"the shortcut pressed with {name} open {'starts a dictation whose words arrive once it is closed' if want else 'starts nothing: the box may ask for a password'}", good if T.built(*FIX) else None, rows)


def run(P):
    if L.OWN_KEY is False: return L.note("toggle_menus", "the desktop runs the command here, and takes its own shortcut first")
    if not T.trace_on() or not L.open_terminal(): return
    since = L.now(); T.notes_on(); wayland = T.companion(); fixed = T.built(*(FIX if wayland else FIX_X11))
    L.note("the fix for a stop with a menu open", "in this build: these are checks" if fixed else "not in this build: these are notes")
    for name, (open_, close) in cases().items():
        judge(f"stopped by the shortcut with {name} open", [one(name, open_, close, T.press, i) for i in range(P.get("reps", 2))], fixed, "Alt+F2" in name)
    if L.DE == "gnome" and T.pill("VOCO"):
        esc = lambda: L.q.chord("esc")
        for name, chord in (("the calendar", "meta_l+v"), ("quick settings", "meta_l+s")):
            judge(f"stopped by a click on VOCO's item with {name} open", [one(f"{name}, clicked", lambda chord=chord: L.q.chord(chord), esc, pill_click, i) for i in range(P.get("reps", 2))], T.built(*FIX))
    if wayland: starts(P)
    L.check("menus: nothing crashed", not L.crashes(since), L.crashes(since)); L.q.chord("esc"); L.q.click(640, 420); time.sleep(.5)
    T.one_dictation("menus: the next dictation is whole"); L.close_terminal()
