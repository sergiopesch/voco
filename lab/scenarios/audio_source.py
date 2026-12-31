"""The microphone itself changes under VOCO: muted, turned to 0 % and 150 %, suspended, its card's profile switched off
and over as a Bluetooth headset does, another microphone made the default, a USB microphone plugged in and pulled out
mid-dictation, and a login with no microphone at all, one being added later."""
import re, time
import vmlib as L
from scenarios import audio_common as A


def card():
    """The built-in sound card: (name, active profile, its other profiles that have an input)."""
    out = L.me("timeout 5 pactl list cards")[1]
    for block in out.split("Card #")[1:]:
        name = re.search(r"Name: (\S+)", block); active = re.search(r"Active Profile: (\S+)", block)
        if not name or "usb" in name[1].lower() or not active: continue
        profiles = re.findall(r"(?m)^\t\t(\S+): .*available: (?:yes|unknown)", block.split("Profiles:")[1].split("Active Profile")[0]) if "Profiles:" in block else []
        return name[1], active[1], [p for p in profiles if "input" in p and p != active[1]]
    return None, None, []


def usb_source(seconds=20):
    """The USB microphone's source, once the sound server lists it."""
    def find():
        for line in A.sources().splitlines():
            f = line.split("\t")
            if len(f) > 1 and "usb" in f[1].lower() and not f[1].endswith(".monitor"): return f[1]
    return L.wait("the USB microphone", find, seconds, .5)


def no_microphone(P):
    """A login with no microphone at all; one is plugged in later."""
    name, active, _ = card()
    if not name: return L.note("no microphone at login", "no built-in card found")
    L.close_terminal()
    L.me(f"pactl set-card-profile {name} off; sleep 2; pactl list short sources; pactl get-default-source", quiet=False)
    L.restart(); pid = L.ready(90); time.sleep(8); A.watch()
    L.me("pactl list short sources; echo default: $(pactl get-default-source); pactl list short cards", quiet=False)
    L.check("no microphone at login: VOCO starts all the same", bool(pid), L.voco_log(8))
    if not L.open_terminal(): return
    n0, before = len(A.notes()), L.terminal_text()
    L.toggle(); opened = A.wait_mic(True, 8); time.sleep(2); told = A.said(n0)
    L.check("no microphone at login: the shortcut gets a reason a person can act on", opened is None and bool(told), f"stream={opened} said={told}")
    L.q.shot("no-microphone"); L.log("VOCO's log:\n" + A.log_tail(8)); A.rest()
    # A second press says so again rather than nothing.
    n1 = len(A.notes()); L.toggle(); time.sleep(4); L.check("no microphone at login: a second press says so again", bool(A.said(n1)), A.said(n1)); A.rest()
    L.check("no microphone at login: the refused presses type nothing", L.terminal_text() == before, repr(L.terminal_text()[len(before):]))
    A.plug_usb(); usb = usb_source(); L.me("pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
    if not usb: L.check("no microphone at login: the USB microphone appears", False, A.sources())
    else:
        time.sleep(2); A.works("no microphone at login, a USB one plugged in later", mic_no=2)
        A.unplug_usb(); time.sleep(3)
    L.me(f"pactl set-card-profile {name} {active}; sleep 2; pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
    A.server_back(); A.works("no microphone at login, the built-in one switched on later")


def run(P):
    if not A.begin(): return L.close_terminal()
    src = A.default_source(); name, active, others = card(); only = P.get("only")
    L.log("default source", src, "card", name, active, others)
    def on(what): return not only or what in only
    pa = lambda c: (lambda: L.me(c))

    if on("mute"):
        A.safe(A.mid, "the microphone muted mid-dictation", pa("pactl set-source-mute @DEFAULT_SOURCE@ 1"), expect="observe", undo=pa("pactl set-source-mute @DEFAULT_SOURCE@ 0"))
        # A whole dictation into a muted microphone: nothing can arrive, so VOCO should say something.
        L.me("pactl set-source-mute @DEFAULT_SOURCE@ 1"); n0, before = len(A.notes()), L.terminal_text()
        L.toggle(); opened = A.wait_mic(True, 8); L.say(L.LONGER); time.sleep(.7); L.toggle(); A.wait_mic(False, 9)
        got = L.settle(L.terminal_text, before, seconds=8)[len(before):]; time.sleep(1); told = A.said(n0)
        L.me("pactl set-source-mute @DEFAULT_SOURCE@ 0")
        L.check("a whole dictation into a muted microphone: nothing typed, and VOCO says it heard nothing", (not got.strip() and bool(told)) or None, f"opened={opened} got={got!r} said={told}")
        A.works("after the mute")
    if on("volume"):
        A.safe(A.mid, "the microphone turned to 0 % mid-dictation", pa("pactl set-source-volume @DEFAULT_SOURCE@ 0%"), expect="observe", undo=pa("pactl set-source-volume @DEFAULT_SOURCE@ 100%"), after=False)
        A.safe(A.mid, "the microphone turned to 150 % mid-dictation", pa("pactl set-source-volume @DEFAULT_SOURCE@ 150%"), expect="continues", undo=pa("pactl set-source-volume @DEFAULT_SOURCE@ 100%"))
        # Twenty changes of volume and mute within a dictation: each is an event on the source VOCO checks again.
        A.safe(A.mid, "twenty volume changes mid-dictation", pa("for i in 1 2 3 4 5 6 7 8 9 10; do pactl set-source-volume @DEFAULT_SOURCE@ 90%; pactl set-source-volume @DEFAULT_SOURCE@ 100%; done"), expect="continues", after=False)
    if on("suspend"):
        A.safe(A.mid, "the microphone suspended mid-dictation", pa(f"pactl suspend-source {src} 1"), expect="either", undo=pa(f"pactl suspend-source {src} 0"))
    if on("default"):
        A.plug_usb(); usb = usb_source()
        L.me("pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
        if not usb: L.check("the USB microphone appears", False, A.sources())
        else:
            was = A.default_source(); L.log("after plugging in, the default is", was)
            if was != src: L.me(f"pactl set-default-source {src}"); time.sleep(1)
            A.safe(A.mid, "another microphone made the default mid-dictation", pa(f"pactl set-default-source {usb}"), expect="continues", after=False)
            # The next dictation records the new default: words said into the USB microphone arrive, the built-in one's don't.
            A.works("the default changed to the USB microphone", mic_no=2, name="the next dictation hears the new default")
            before = L.terminal_text(); L.toggle(); A.wait_mic(True, 8); L.say(L.SHORT, mic=1); time.sleep(.7); L.toggle(); A.wait_mic(False, 9)
            got = L.settle(L.terminal_text, before, seconds=7)[len(before):]
            L.check("the default changed to the USB microphone: the old microphone is no longer heard", not L.good(L.reference(L.SHORT), got), repr(got))
            # Pulled out in the middle of a dictation that records from it.
            A.safe(A.mid, "the USB microphone pulled out mid-dictation", lambda: A.unplug_usb(), expect="stops", mic_no=2, after=False)
            time.sleep(2); L.me("pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
            A.works("the USB microphone pulled out: the built-in one takes over")
            # Plugged in and pulled out while a dictation records from the built-in one: nothing to do with it.
            A.safe(A.mid, "a USB microphone plugged in mid-dictation", lambda: A.plug_usb(), expect="either", after=False)
            usb_source(); L.me(f"pactl set-default-source {src}"); time.sleep(1.5)
            A.safe(A.mid, "an unused USB microphone pulled out mid-dictation", lambda: A.unplug_usb(), expect="continues")
            time.sleep(2)
    if on("profile") and name:
        A.safe(A.mid, "the card's profile switched off mid-dictation", pa(f"pactl set-card-profile {name} off"), expect="stops", undo=lambda: (time.sleep(2), L.me(f"pactl set-card-profile {name} {active}"), time.sleep(2)))
        if others:
            A.safe(A.mid, f"the card's profile switched to {others[0]} mid-dictation", pa(f"pactl set-card-profile {name} {others[0]}"), expect="either",
                  undo=lambda: (time.sleep(1), L.me(f"pactl set-card-profile {name} {active}"), time.sleep(2)))
        # Off and on again within a second while idle, then the shortcut at once.
        n0 = len(A.notes()); L.me(f"pactl set-card-profile {name} off; pactl set-card-profile {name} {active}"); A.works("the profile switched off and on while idle")
        L.note("said after the idle profile switch", A.said(n0))
    L.me("pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
    L.note("streams at the end", A.streams())
    if on("nomic"): A.safe(no_microphone, P)
    L.close_terminal()
