"""A microphone chosen in Settings: VOCO records it and not the system's default, also after the default changes and
after the sound service restarted while the microphone stayed connected; when it is pulled out, idle or in the middle of
a dictation, VOCO says so before it records another one; of two microphones with the same name the one chosen is
recorded; and an output monitor the list offers can be dictated from. Different people speak into the microphones at the
same time, so the words that arrive tell which one VOCO heard."""
import time
import vmlib as L
from scenarios import audio_common as A

AX = r'''
import sys, time, gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib
def walk(n, depth=0):
    if n is None or depth > 45: return
    yield n, depth
    try: kids = [n.get_child_at_index(i) for i in range(min(n.get_child_count(), 300))]
    except GLib.Error: return
    for k in kids: yield from walk(k, depth + 1)
def nodes():
    d = Atspi.get_desktop(0)
    for a in (d.get_child_at_index(i) for i in range(d.get_child_count())):
        if a and "voco" in (a.get_name() or "").lower(): yield from walk(a)
def facts(n):
    acts = [n.get_action_name(i) for i in range(n.get_n_actions())] if n.get_n_actions() else []
    s = n.get_state_set(); st = [k for k, v in (("showing", Atspi.StateType.SHOWING), ("sensitive", Atspi.StateType.SENSITIVE), ("selected", Atspi.StateType.SELECTED), ("expanded", Atspi.StateType.EXPANDED), ("focused", Atspi.StateType.FOCUSED)) if s.contains(v)]
    return n.get_role_name(), (n.get_name() or "").strip(), acts, st
cmd = sys.argv[1]
if cmd == "dump":
    for n, depth in nodes():
        try:
            role, name, acts, st = facts(n)
            if name or acts: print(" " * min(depth, 30) + f"{role} | {name[:90]} | {acts} | {st}")
        except GLib.Error: pass
elif cmd == "text":   # everything the window says
    seen = []
    for n, _ in nodes():
        try:
            c = Atspi.Text.get_character_count(n); t = Atspi.Text.get_text(n, 0, min(c, 400)) if c else ""
            if t.strip(): seen.append(t.strip().replace("\ufffc", ""))
        except (GLib.Error, TypeError, AttributeError): pass
    print("\n".join(dict.fromkeys(seen))[:6000])
elif cmd == "act":   # act ROLES NAME-PART [SECONDS] [NTH]: the nth node of these roles whose name holds the part (=NAME: is it); an item below a list's edge counts
    role, part, end = sys.argv[2], sys.argv[3].lower(), time.monotonic() + float(sys.argv[4] if len(sys.argv) > 4 else 8)
    nth = int(sys.argv[5]) if len(sys.argv) > 5 else 1
    while time.monotonic() < end:
        k = 0
        for n, _ in nodes():
            try:
                r, name, acts, st = facts(n)
                if r in role.split("|") and (name.lower() == part[1:] if part.startswith("=") else part in name.lower()) and "sensitive" in st and acts:
                    k += 1
                    if k == nth: print("acted" if n.do_action(0) else "refused", r, name, acts, st); sys.exit(0)
            except GLib.Error: pass
        time.sleep(.4)
    print("none", role, part); sys.exit(1)
'''


def ax(*args, timeout=40): return L.py(AX, timeout=timeout, args=" ".join(f"'{a}'" for a in args))


def open_settings():
    """VOCO's Settings window, from a click on its launcher and the popover's Settings button."""
    L.launch(); time.sleep(4)
    ok = L.press("Settings", 15); time.sleep(3)
    return ok


def choose(part, nth=1):
    """Chooses the microphone whose label holds `part` in Settings' list (the nth of them), as a person who opened
    Settings and refreshed the list does. Returns what Settings then says it selected."""
    if not open_settings(): L.log("Settings didn't open:", L.names()[:500]); leave(); return None
    L.press("Refresh devices", 6); time.sleep(1.5)
    rc, out = ax("act", "combo box", "Microphone"); L.log("open the list:", out.splitlines()[-1:]); time.sleep(1.2)
    offered = [l.split(": ", 1)[1] for l in L.names().splitlines() if l.split(": ")[0] in ("list item", "option", "menu item")]
    rc, out = ax("act", "list item|option|menu item", part, 8, nth); L.log("choose:", out.splitlines()[-1:], "offered:", offered); time.sleep(1.5)
    said = ax("text")[1]; selected = next((l.strip() for l in (said + "\n" + L.names()).splitlines() if "Selected:" in l), None)
    if rc or not selected: tree = ax("dump")[1]; L.group("VOCO's window to AT-SPI"); print(tree[:7000]); print(said[:2500]); L.end(); L.q.shot("choose")
    leave(); return None if rc else selected or "picked; Settings' own word for it wasn't readable"


def leave():
    L.q.chord("esc"); time.sleep(1); L.press("Hide to tray", 4); time.sleep(1); L.q.click(640, 420); time.sleep(.8)


def run(P):
    if not A.begin(): return L.close_terminal()
    home = A.default_source(); card = A.cards_ready(); only = P.get("only")
    if not card: return L.close_terminal()
    def on(what): return not only or what in only
    def name_of(source): return L.me(f"pactl list sources | grep -A3 'Name: {source}$' | sed -n 's/.*Description: //p' | head -1")[1].strip()
    label = name_of(card)
    A.set_default(home); both = {"built-in": (A.OTHER, lambda i: L.play(L.clip(i))), "chosen": (A.CHOSEN, A.card_play)}
    L.log("the microphone to choose:", label, card)
    def pick(why):
        got = choose("=" + label); L.check(f"Settings takes the choice of another microphone ({why})", bool(got), got); return bool(got)
    def heard(name, must="chosen", tries=1):
        """The next dictation must hear the chosen microphone; with must None the result is only written down."""
        r = A.which(both); L.check(name, r["heard"] == [must] if must else None, r); return r

    if on("chosen") and pick("first"):
        heard("a chosen microphone is the one recorded, not the system's default")
        m = A.make_mic("third")
        if m: A.set_default(m["source"]); time.sleep(1); heard("a chosen microphone stays the one recorded when the default changes"); A.set_default(home); A.drop_mic(m); time.sleep(1)
    if on("restart"):
        # The microphone stays connected throughout; PipeWire keeps its name and serial, only the PulseAudio service is new.
        for n in range(P.get("restarts", 3)):
            if not pick(f"before restart {n + 1}"): break
            before = L.me(f"pactl list sources | grep -A60 'Name: {card}' | grep -m1 object.serial")[1].strip()
            L.me("systemctl --user restart pipewire-pulse.service"); time.sleep([.5, 3, 8][n % 3]); A.server_back()
            after = L.me(f"pactl list sources | grep -A60 'Name: {card}' | grep -m1 object.serial")[1].strip(); L.log("the chosen microphone's serial", before, "->", after, "default", A.default_source())
            first = A.which(both); second = A.which(both); L.log("restart", n + 1, "first press", first, "second press", second)
            L.check(f"the sound service restarted while idle #{n + 1}: VOCO never records another microphone than the chosen one, still connected, without saying so",
                    not any(r["heard"] == ["built-in"] and not r["said"] for r in (first, second)), f"first press: {first}; second press: {second}")
            L.check(f"the sound service restarted while idle #{n + 1}: the chosen microphone is recorded within two presses", ["chosen"] in (first["heard"], second["heard"]), f"heard {first['heard']} then {second['heard']}")
    if on("mid") and pick("before an interruption"):
        r = A.mid("the sound service restarted while a chosen microphone records", lambda: L.me("systemctl --user restart pipewire-pulse.service"), expect="stops", after=False, speak=A.card_play)
        second = A.which(both)
        L.check("after that interruption VOCO records the chosen microphone, still connected, or says it uses another", second["heard"] == ["chosen"] or bool(second["said"]), second)
    if on("pulled") and pick("before it is pulled out"):
        A.unplug(0); L.wait("the card gone", lambda: not A.card_source(0), 12, .3); time.sleep(1.5)
        first = A.which({"built-in": both["built-in"]}); second = A.which({"built-in": both["built-in"]})
        L.check("the chosen microphone pulled out while idle: VOCO says so before or as it records the default", bool(first["said"]) or not first["heard"] and bool(second["said"]), f"first press: {first}; second press: {second}")
        L.check("the chosen microphone pulled out while idle: VOCO dictates from the default within two presses", ["built-in"] in (first["heard"], second["heard"]), f"heard {first['heard']} then {second['heard']}")
        A.plug(0); A.set_default(home); time.sleep(1.5)
        heard("the chosen microphone plugged in again: which one the next dictation hears", must=None)
    if on("pulled-mid") and pick("before it is pulled out mid-dictation"):
        A.safe(A.mid, "a chosen microphone pulled out mid-dictation", lambda: A.unplug(0), expect="stops", after=False, speak=A.card_play)
        L.wait("the card gone", lambda: not A.card_source(0), 12, .3); second = A.which({"built-in": both["built-in"]})
        L.check("the press after a chosen microphone was pulled out: VOCO dictates from the default and says it changed", second["heard"] == ["built-in"] and bool(second["said"]), second)
        A.plug(0); A.set_default(home)
    if on("twins"):
        # Two cards of one make: the same name in every list.
        twin = A.plug(1); L.me("pactl list sources | grep -E 'Name:|Description:'", quiet=False); A.set_default(home)
        if twin:
            three = {**both, "twin": (["251-118436-0000"], lambda i: A.card_play(i, 1))}; second = name_of(twin); heard_at = []
            L.log("the two names", repr(label), repr(second)); same = second == label
            for name, nth in ((label, 1), (second, 2 if same else 1)):
                got = choose("=" + name, nth); r = A.which(three) if got else {"heard": None, "source": None}; heard_at.append((got, r["heard"], r["source"]))
            L.check(f"two microphones of one make ({'the same name' if same else 'different names'} in the list): each choice records its own", sorted(h[1][0] for h in heard_at if h[1]) == ["chosen", "twin"], heard_at)
            A.unplug(1); L.wait("the twin gone", lambda: not A.card_source(1), 12, .3)
    if on("monitor"):
        # What the speakers play, which the list offers as "(output monitor)".
        A.guest_speech(); got = choose("(output monitor)")
        if got:
            sink = L.me("pactl get-default-sink")[1].strip(); A.rest(); before, n0 = L.terminal_text(), len(A.notes())
            L.toggle(); opened = A.wait_voco(True, 8); source = A.recorded_source()
            target = source[:-8] if source and source.endswith(".monitor") else sink
            time.sleep(.6); L.me(f"paplay -d {target} ~/speech/{L.CLIPS[L.LONGER[0]]['file']}", timeout=60); time.sleep(.9); L.toggle(); A.wait_voco(False, 9)
            text = L.settle(L.terminal_text, before, seconds=10)[len(before):]
            L.check("an output monitor chosen in Settings: what the speakers play is typed", opened is not None and L.good(L.reference(L.LONGER), text), f"{got}; recorded from {source}, played to {target}; got={text!r} said={A.said(n0)}")
        else: L.check("an output monitor can be chosen in Settings", False, got)
    # Quit and start again: the choice ends there, as the guide says.
    L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
    if on("chosen"): heard("after VOCO was started again", must="built-in")
    A.unplug(0); L.wait("the built-in microphone as the default", lambda: A.default_source() == home, 10, .4); A.works("after the choices")
    L.note("streams at the end", A.streams()); L.close_terminal()
