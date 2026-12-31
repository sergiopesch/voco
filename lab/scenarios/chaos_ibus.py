"""VOCO's optional IBus input source ("VOCO Dictation") killed or frozen while it is the person's input source on GNOME,
in a text field, where it takes the shortcut: at rest, in mid-sentence, and with ibus-daemon. What must hold: the person
can type on within seconds, VOCO's own way for the shortcut comes back, a dictation can be stopped and its words arrive."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)
ENGINE = "voco_ibus_engine"


def engines(): return [p["pid"] for p in C.ps() if p["kind"] == "ibus-engine"]
def new(before):
    now = L.editor_text(); return now[len(before):] if now.startswith(before) else now
def letter(seconds=8):
    """Seconds until a letter typed on the keyboard arrives in the editor, and what arrived."""
    before, t = L.editor_text(), time.monotonic()
    while time.monotonic() - t < seconds:
        L.q.chord("a", .04); time.sleep(.5); got = new(before)
        if got: return round(time.monotonic() - t, 1), got
    return None, ""
def spoken(name, ids=L.SHORT, press=None):
    before = L.editor_text(); (press or L.toggle)(); live = bool(L.wait("the microphone", L.recording, 8, .2))
    if live: time.sleep(.5); L.say(ids); time.sleep(.7); (press or L.toggle)(); C.closed()
    L.settle(L.editor_text, before, 12); got = new(before); return live, got


def rest(s):
    name = f"VOCO's input source {s} at rest"; pids = engines(); n = C.mark()
    if not pids: return L.check(f"{name}: an engine to end", False, L.me("ibus engine 2>&1; pgrep -af ibus | cut -c1-150")[1])
    for p in pids: C.sig(p, s)
    # A frozen input source holds up typing in any text field, whoever wrote it: what then happens is a note.
    ok = lambda v: v if s != "STOP" else None
    took, got = letter(12); L.check(f"{name}: the person can type again within 5 s", ok(took is not None and took <= 5 and got.strip("a") == ""), f"after {took} s, {got!r}")
    L.note(f"{name}: is there a new engine", f"{engines()}; {L.me('ibus engine 2>&1')[1]}")
    live, got = spoken(name); L.check(f"{name}: the next press starts a dictation and its words arrive", ok(live and L.good(L.reference(L.SHORT), got)), f"microphone={live} got={got!r} told={C.since(n)}")
    if s == "STOP":
        for p in pids: C.sig(p, "CONT")
        time.sleep(3); live, got = spoken(name); L.check(f"{name}, then it goes on: a dictation works", live and L.good(L.reference(L.SHORT), got), f"microphone={live} got={got!r}")


def hearing(what):
    """The engine, or the whole of ibus-daemon, dies six seconds into a sentence dictated into the text field."""
    name = f"{what} killed in mid-sentence, with VOCO's input source in use"; before, n = L.editor_text(), C.mark(); L.toggle()
    if not L.wait("the microphone", L.recording, 8, .2): return L.check(f"{name}: the dictation started", False, L.voco_log(12))
    speech = L.play(L.clip(L.LONGER[0])); time.sleep(6)
    for p in (engines() if what == "the engine" else C.others("ibus-daemon")): C.sig(p, "KILL")
    speech.wait(); time.sleep(.6); L.toggle(); by = "the shortcut"
    if not C.closed(5): L.me("voco --toggle"); by = "voco --toggle" if C.closed(8) else "nothing"
    L.settle(L.editor_text, before, 15); got = new(before); e = L.wer(REF, got)
    L.check(f"{name}: the shortcut stops the dictation", by == "the shortcut", by); L.check(f"{name}: the words arrive, or the person is told", e <= .34 or bool(C.since(n)), f"wer={e:.2f} told={C.since(n)} got={got!r}")
    took, got = letter(12); L.check(f"{name}: the person can type again within 5 s", took is not None and took <= 5, f"after {took} s, {got!r}")
    time.sleep(3); live, got = spoken(name); L.check(f"{name}: the next dictation works", live and L.good(L.reference(L.SHORT), got), f"microphone={live} got={got!r}")


def run(P):
    since = L.now(); C.setup()
    if L.DE != "gnome" or L.SNAP: return L.note("chaos_ibus", "tried on GNOME with the package only")
    if "voco" not in L.me("ibus list-engine 2>/dev/null | grep -i voco")[1].lower(): return L.check("the VOCO Dictation input source is installed", False, L.me("ibus list-engine 2>&1 | tail -5; ls /usr/share/ibus/component/ 2>&1")[1])
    S = "org.gnome.desktop.input-sources"; was = L.me(f"gsettings get {S} sources")[1].strip(); wayland = C.companion_types()
    L.me(f"gsettings set {S} sources \"[('ibus', 'voco'), ('xkb', 'us')]\"; gsettings set {S} mru-sources \"[('ibus', 'voco'), ('xkb', 'us')]\"")
    if wayland: L.me(f"gnome-extensions disable {C.UUID}"); time.sleep(3)   # its own grab would take the key first
    try:
        C.stop_all(); C.start(); L.open_editor(); L.focused(L.editor_text, "the editor"); time.sleep(2)
        L.note("the input source in use", f"{L.me('ibus engine 2>&1')[1]}; engines={engines()}"); live, got = spoken("before anything")
        L.check("with VOCO's input source in use a dictation arrives in the editor", live and L.good(L.reference(L.SHORT), got), f"microphone={live} got={got!r}")
        for f, a in ((rest, "KILL"), (rest, "SEGV"), (rest, "STOP"), (hearing, "the engine"), (hearing, "ibus-daemon")):
            try: f(a)
            except Exception as e: L.check(f"chaos_ibus {f.__name__} {a}: ran to its end", False, repr(e))
            if L.recording(): L.me("voco --toggle"); C.closed()
            if not engines(): L.me("ibus engine voco 2>&1", quiet=False); time.sleep(3)
            L.focused(L.editor_text, "the editor")
    finally:
        L.close_editor(); L.me(f"gsettings set {S} sources \"{was}\"; gsettings reset {S} mru-sources; pkill -CONT -f {ENGINE}")
        if wayland: L.me(f"gnome-extensions enable {C.UUID}"); time.sleep(4)
        C.stop_all(); C.start()
    C.finish("chaos_ibus", since)
