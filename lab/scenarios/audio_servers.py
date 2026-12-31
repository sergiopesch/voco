"""The sound servers are restarted, killed and frozen: PipeWire, its PulseAudio service and WirePlumber, while VOCO is
idle, in the middle of a dictation, and raced against the press that starts or stops one. Each time VOCO must say
something or type the words, close the microphone, stay the same process and dictate again at the next press."""
import time
import vmlib as L
from scenarios import audio_common as A

EVENTS = {
    "pipewire-pulse restarted": "systemctl --user restart pipewire-pulse.service",
    "pipewire-pulse killed": "pkill -9 -x pipewire-pulse",
    "wireplumber restarted": "systemctl --user restart wireplumber.service",
    "wireplumber killed": "pkill -9 -x wireplumber",
    "pipewire restarted": "systemctl --user restart pipewire.service",
    "pipewire killed": "pkill -9 -x pipewire",
}
FROZEN = {"pipewire-pulse frozen": ("pipewire-pulse", "stops"), "pipewire frozen": ("pipewire", "stops"), "wireplumber frozen": ("wireplumber", "either")}


def idle(label, cmd, gap, undo=None, patience=14, hold=0):
    """The event while VOCO is idle, then the shortcut `gap` seconds later: a dictation, or a reason. With hold,
    the event's state lasts at least that long after the press before it is undone."""
    A.rest(); pid, n0, before = L.voco_pid(), len(A.notes()), L.terminal_text()
    L.me(cmd); time.sleep(gap)
    t = time.monotonic(); L.toggle(); opened, told = None, []
    while time.monotonic() - t < patience:
        if opened is None and A.mic() is True: opened = round(time.monotonic() - t, 1)
        told = A.said(n0)
        if (opened is not None or told) and time.monotonic() - t >= hold: break
        time.sleep(.3)
    waited = round(time.monotonic() - t, 1)
    if undo: undo()
    A.server_back(); time.sleep(1); told, got = A.said(n0), ""
    if A.mic() is True and not told:
        L.say(L.SHORT); time.sleep(.7); L.toggle(); A.wait_mic(False, 9); got = L.settle(L.terminal_text, before, seconds=9)[len(before):]
    time.sleep(.5); told = A.said(n0); typed = L.good(L.reference(L.SHORT), got)
    L.log(label, {"gap": gap, "opened": opened, "answer after": waited, "got": got, "said": told})
    L.check(f"{label}, the shortcut {gap} s later: VOCO dictates or says why not", typed or bool(told), f"stream seen after {opened} s; waited {waited} s; got={got!r} said={told}")
    L.check(f"{label}, the shortcut {gap} s later: VOCO is the same process", L.voco_pid() == pid and bool(pid), f"{pid} -> {L.voco_pid()}")
    left = A.mic()
    if left and told: L.log(label, "a stream is open after VOCO gave a reason:", A.streams())
    A.rest()
    if not typed:
        L.log("VOCO's log:\n" + A.log_tail(10)); A.works(f"{label}, the shortcut {gap} s later")


def thaw(name):
    return lambda: (L.me(f"pkill -CONT -x {name}"), time.sleep(1.5))


def run(P):
    if not A.begin(): return L.close_terminal()
    only = P.get("only")
    # In the middle of a dictation.
    for label, cmd in EVENTS.items():
        if only and label not in only: continue
        A.safe(A.mid, f"{label} mid-dictation", lambda c=cmd: L.me(c), at=P.get("at", 5.0), expect="either" if "wireplumber" in label else "stops")
    for label, (name, expect) in FROZEN.items():
        if only and label not in only: continue
        A.safe(A.mid, f"{label} for 12 s mid-dictation", lambda n=name: L.me(f"pkill -STOP -x {n}"), at=P.get("at", 5.0), undo=thaw(name), expect=expect)
    # While idle, the shortcut right after and a little later.
    for label, cmd in EVENTS.items():
        if only and label not in only: continue
        for gap in P.get("gaps", [0.2, 3]): A.safe(idle, f"{label} while idle", cmd, gap)
    for label, (name, _) in FROZEN.items():
        if only and label not in only: continue
        A.safe(idle, f"{label} while idle", f"pkill -STOP -x {name}", 1, undo=thaw(name), patience=22, hold=10)
    # The service gone for good, then back.
    if not only or "gone" in only:
        A.safe(idle, "pipewire-pulse stopped, its socket too", "systemctl --user stop pipewire-pulse.socket pipewire-pulse.service", 1,
             undo=lambda: (L.me("systemctl --user start pipewire-pulse.socket pipewire-pulse.service"), time.sleep(2)))
    # Raced against the press.
    delays = P.get("delays", [0, .05, .1, .2, .3, .45, .7, 1.0])
    for label in P.get("races", ["pipewire-pulse killed", "pipewire killed"]):
        A.safe(A.race, f"{label} as a dictation starts", EVENTS[label], delays, "start")
        A.safe(A.race, f"{label} as a dictation stops", EVENTS[label], delays, "stop")
    L.note("streams at the end", A.streams()); L.close_terminal()
